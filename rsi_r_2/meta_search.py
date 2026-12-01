"""Evolutionary 1st- and 2nd-order policy synthesis over MetaCEGARObserver (Subpoint 4.2).

Combines:
  1. Universal `MetaCEGARObserver` equivalence quotienting (zero post-pop semantic
     duplicates across `rank`, `bool_pos`, and `nonneg_rank` slots).
  2. VM-curated counterfactual `HindsightFilter` (`Policy.hindsight` curation +
     two-tier `(tier, priority)` resolution with passthrough for non-`(queue, prune)`
     edits).
  3. Two-stage zero-leakage Paired Occam Gate (`development` -> `validation`) for
     first-order `(queue, hole, prune)` and `joint` mutations.
  4. Explicit, deterministic second-order evaluation (`evaluate_second_order_gain`)
     for `meta_only` mutations on `(library, hindsight, meta_queue)` measured via
     MDL library admission, counterfactual curation gain, and meta-search efficiency.
  5. Independent tamper-evident auditor (`audit_meta_search`) verifying every trace
     conflict, CEGAR delta, Occam comparison, and second-order assay from JSON records.
"""
from dataclasses import dataclass
from functools import lru_cache
from resource_meter import current, BudgetExhausted
import math
import time

from core import (
    C, HOLE, POLICY_LEAVES, SCORE, StructuralObserver, V,
    ast_nodes, ast_depth, tuples,
)
from meta_cegar import ANCESTOR_COMPONENTS, MetaCEGARObserver
from task_families import macro_mux
from search import best_first
from meta_frontier import operator_count
from meta_selection import evaluation_plan, select_winner, select_escape_candidate, next_escape_memory
from policy import (
    ANCESTOR, Policy, Scheduler, are_policies_equivalent,
    classify_policy_delta, mutation_roots, policy_program,
    universal_signature,
)
from stitch import (
    DualLibrary, EMPTY_LIBRARY, audit_dual_library,
    extract_policy_candidates, extract_task_candidates,
    measure_candidate, score_and_admit,
)
from tasks import (
    PairedObsComparison, audit_evaluation, audit_observational_summary,
    evaluate, observational_projection, paired_obs_comparison, bridge_comparison,
    escape_local_check, escape_3bank_comparison,
)
from productivity_assay import run_meta_productivity_assay_shared, real_v1_skip_reason, audit_real_v1_assay
from hindsight import (
    HindsightFilter, TraceConflict, audit_hindsight,
    build_conflict_features, curate_conflicts, extract_bank_conflicts,
)


def _naive_obs_comparison(candidate, reference, *, min_effort_gain_ratio=0.02):
    """Ablation-only Occam-blind comparator (`use_occam_gate=False`).

    Still strictly zero-leakage (`observational_projection`), but omits the paired
    `delta_common_dag_gates` and `delta_common_compressed_nodes` parsimony vetoes.
    """
    cand_obs = observational_projection(candidate)
    ref_obs = observational_projection(reference)
    cand_rows = cand_obs['rows']
    ref_rows = ref_obs['rows']
    if len(cand_rows) != len(ref_rows):
        raise ValueError('Naive comparison requires equal bank size')
    ref_by_id = {r['id']: r for r in ref_rows}

    gained, lost, common = [], [], []
    c_g = r_g = c_c = r_c = c_t = r_t = 0
    for rc in cand_rows:
        tid = rc['id']
        rr = ref_by_id[tid]
        cc = bool(rc['consistent'])
        rf = bool(rr['consistent'])
        if cc and rf:
            common.append(tid)
            c_g += int(rc['dag_gates'])
            r_g += int(rr['dag_gates'])
            c_c += int(rc['compressed_nodes'])
            r_c += int(rr['compressed_nodes'])
            c_t += int(rc['tree_nodes'])
            r_t += int(rr['tree_nodes'])
        elif cc and not rf:
            gained.append(tid)
        elif rf and not cc:
            lost.append(tid)

    cand_cons = len(common) + len(gained)
    ref_cons = len(common) + len(lost)
    cand_exp = int(cand_obs['total_expansions'])
    ref_exp = int(ref_obs['total_expansions'])
    req_sav = (
        max(1, int(math.ceil(min_effort_gain_ratio * ref_exp)))
        if min_effort_gain_ratio > 0.0 else 1
    )

    if cand_cons < ref_cons:
        accepted, reason = False, 'coverage_regression'
    elif cand_cons == 0:
        accepted, reason = False, 'zero_coverage'
    elif cand_cons > ref_cons:
        accepted, reason = True, 'naive_coverage_gain'
    elif (ref_exp - cand_exp) >= req_sav:
        accepted, reason = True, 'naive_effort_gain'
    else:
        accepted, reason = False, 'insufficient_gain'

    return PairedObsComparison(
        accepted=accepted,
        reason=reason,
        total_tasks=len(cand_rows),
        cand_consistent=cand_cons,
        ref_consistent=ref_cons,
        gained_ids=tuple(gained),
        lost_ids=tuple(lost),
        common_ids=tuple(common),
        common_cand_dag_gates=c_g,
        common_ref_dag_gates=r_g,
        delta_common_dag_gates=c_g - r_g,
        common_cand_compressed_nodes=c_c,
        common_ref_compressed_nodes=r_c,
        delta_common_compressed_nodes=c_c - r_c,
        common_cand_tree_nodes=c_t,
        common_ref_tree_nodes=r_t,
        cand_expansions=cand_exp,
        ref_expansions=ref_exp,
        delta_expansions=cand_exp - ref_exp,
        required_expansion_saving=req_sav,
    )


@lru_cache(maxsize=4)
def _calibration_library_fixtures():
    """Deterministic MDL calibration pair: one positive-MDL (`+2`), one negative-MDL (`-1`) helper."""
    pos_corpus = (
        macro_mux(V('x0'), V('x1'), V('x2')),
        macro_mux(V('x1'), V('x2'), V('x0')),
        macro_mux(V('x2'), V('x0'), V('x1')),
    )
    c_pos = measure_candidate(
        'abs_cal_pos', 'task', ('h0', 'h1', 'h2'),
        macro_mux(V('h0'), V('h1'), V('h2')),
        pos_corpus,
        expansions_without=200,
        expansions_with=90,
    )
    bloat_body = C('op_or', C('op_and', V('h0'), V('h1')), C('op_xor', V('h1'), V('h2')))
    bloat_corpus = (
        C('op_or', C('op_and', V('x0'), V('x1')), C('op_xor', V('x1'), V('x2'))),
        C('op_or', C('op_and', V('x2'), V('x0')), C('op_xor', V('x0'), V('x1'))),
    )
    c_neg = measure_candidate(
        'abs_cal_neg', 'task', ('h0', 'h1', 'h2'),
        bloat_body,
        bloat_corpus,
        expansions_without=200,
        expansions_with=240,
    )
    return (c_pos, c_neg)


@lru_cache(maxsize=4)
def _calibration_hindsight_fixtures():
    """Deterministic counterfactual calibration conflicts (2 positive-gain, 1 negative-gain bloat)."""
    pos_hi_feats = build_conflict_features(
        (800, 400, 3, 1, 1, 1, 0, 250, 750, 125, 400, 1000),
        (800, 400, 9, 3, 2, 2, 0, 750, 250, 625, -200, 0),
        ancestor_enq_pop=1, ancestor_pop_step=12, solution_pop_step=15,
        ancestor_tier=0, detour_tier=0, ancestor_priority=2.0, detour_priority=1.5, steps_to_goal=1,
    )
    pos_lo_feats = build_conflict_features(
        (1000, 500, 5, 1, 1, 1, 0, 375, 625, 250, 150, 1000),
        (1000, 500, 7, 2, 2, 1, 0, 500, 500, 375, 0, 500),
        ancestor_enq_pop=2, ancestor_pop_step=6, solution_pop_step=15,
        ancestor_tier=0, detour_tier=0, ancestor_priority=2.0, detour_priority=1.9, steps_to_goal=2,
    )
    neg_feats = build_conflict_features(
        (3000, 1000, 11, 3, 2, 1, 0, 625, 250, 625, -100, 0),
        (1000, 500, 3, 1, 1, 1, 0, 250, 625, 125, 300, 1000),
        ancestor_enq_pop=1, ancestor_pop_step=10, solution_pop_step=15,
        ancestor_tier=0, detour_tier=0, ancestor_priority=3.0, detour_priority=1.0, steps_to_goal=2,
    )
    c_hi = TraceConflict(
        'cal_hi', 2, 5, 1, 4, 12, 15, 0, 0, 2.0, 1.5,
        (800, 400, 3, 1, 1, 1, 0, 250, 750, 125, 400, 1000),
        (800, 400, 9, 3, 2, 2, 0, 750, 250, 625, -200, 0),
        pos_hi_feats,
    )
    c_lo = TraceConflict(
        'cal_lo', 3, 6, 2, 5, 6, 15, 0, 0, 2.0, 1.9,
        (1000, 500, 5, 1, 1, 1, 0, 375, 625, 250, 150, 1000),
        (1000, 500, 7, 2, 2, 1, 0, 500, 500, 375, 0, 500),
        pos_lo_feats,
    )
    c_neg = TraceConflict(
        'cal_neg', 4, 7, 1, 3, 10, 15, 0, 0, 3.0, 1.0,
        (3000, 1000, 11, 3, 2, 1, 0, 625, 250, 625, -100, 0),
        (1000, 500, 3, 1, 1, 1, 0, 250, 625, 125, 300, 1000),
        neg_feats,
    )
    return (c_neg, c_lo, c_hi)


def _meta_queue_assay_cost(policy, dual_library, observer=None, check=lambda: None):
    """Measure meta-search pop cost for `policy.meta_queue` on two 2-slot synthesis targets."""
    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    bound = lib.bind_policy(policy, compress=False)
    obs = (
        observer if observer is not None
        else MetaCEGARObserver(
            extra_ops=lib.meta_extra_ops,
            algebra=lib.meta_algebra,
            incumbent=ANCESTOR_COMPONENTS,
        )
    )
    prog = policy_program(lib.meta_extra_ops)
    grammar = lib.meta_grammar
    weights = lib.meta_weights
    alg = lib.meta_algebra

    targets = (
        (
            C('policy_bundle', (HOLE, SCORE, 1), 0, (HOLE, SCORE, 1), 0, 0, V('cost')),
            C('policy_bundle', V('residual'), 0, V('refuted'), 0, 0, V('cost')),
        ),
        (
            C('policy_bundle', V('cost'), 0, (HOLE, SCORE, 1), (HOLE, SCORE, 1), 0, V('cost')),
            C('policy_bundle', V('cost'), 0, V('refuted'), V('gain'), 0, V('cost')),
        ),
    )

    total_pops = 0
    solved_targets = 0
    penalty_cap = 350

    for root_pat, goal_bundle in targets:
        check()
        goal_key = obs.observe(goal_bundle).state_key
        sched = Scheduler(bound, domain='meta')
        _, st = best_first(
            prog,
            'candidate_policy',
            weights,
            depth=2,
            limit=penalty_cap,
            budget=120,
            grammar=grammar,
            extra_leaves=POLICY_LEAVES,
            scheduler=sched,
            observer=obs,
            algebra=alg,
            roots=(root_pat,),
            goal=lambda _t, o, _gk=goal_key: o.state_key == _gk,
            check=check,
        )
        if st['found'] is not None:
            solved_targets += 1
            total_pops += int(st['pops'])
        else:
            total_pops += penalty_cap

    return solved_targets, total_pops


@dataclass(frozen=True)
class SecondOrderAssay:
    """Deterministic evaluation of second-order `(library, hindsight, meta_queue)` changes."""
    accepted: bool
    reason: str
    changed_meta_slots: tuple
    improved_slots: tuple
    regressed_slots: tuple
    cand_library_net_mdl: int
    ref_library_net_mdl: int
    cand_library_bloat: int
    ref_library_bloat: int
    cand_hindsight_gain: int
    ref_hindsight_gain: int
    cand_hindsight_neg_kept: int
    ref_hindsight_neg_kept: int
    cand_meta_targets_solved: int
    ref_meta_targets_solved: int
    cand_meta_pops: int
    ref_meta_pops: int

    def record(self):
        return dict(
            accepted=self.accepted,
            reason=self.reason,
            changed_meta_slots=list(self.changed_meta_slots),
            improved_slots=list(self.improved_slots),
            regressed_slots=list(self.regressed_slots),
            cand_library_net_mdl=self.cand_library_net_mdl,
            ref_library_net_mdl=self.ref_library_net_mdl,
            cand_library_bloat=self.cand_library_bloat,
            ref_library_bloat=self.ref_library_bloat,
            cand_hindsight_gain=self.cand_hindsight_gain,
            ref_hindsight_gain=self.ref_hindsight_gain,
            cand_hindsight_neg_kept=self.cand_hindsight_neg_kept,
            ref_hindsight_neg_kept=self.ref_hindsight_neg_kept,
            cand_meta_targets_solved=self.cand_meta_targets_solved,
            ref_meta_targets_solved=self.ref_meta_targets_solved,
            cand_meta_pops=self.cand_meta_pops,
            ref_meta_pops=self.ref_meta_pops,
        )


def evaluate_second_order_gain(
    candidate,
    reference,
    *,
    changed_slots,
    dual_library=EMPTY_LIBRARY,
    library_candidates=(),
    raw_conflicts=(),
    use_occam_gate=True,
    meta_assay_observer=None,
    check=lambda: None,
):
    """Evaluate `candidate` vs `reference` across changed second-order slots `{3, 4, 5}`."""
    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    cand_pol = lib.bind_policy(candidate, compress=False)
    ref_pol = lib.bind_policy(reference, compress=False)
    meta_slots = tuple(s for s in changed_slots if s >= 3)

    improved = []
    regressed = []

    c_lib_mdl = r_lib_mdl = c_lib_bloat = r_lib_bloat = 0
    if 3 in meta_slots:
        pool_lib = tuple(library_candidates) + _calibration_library_fixtures()
        adm_c, _, _ = score_and_admit(cand_pol, pool_lib, max_admit=2, extra_policy_ops=lib.meta_extra_ops)
        adm_r, _, _ = score_and_admit(ref_pol, pool_lib, max_admit=2, extra_policy_ops=lib.meta_extra_ops)
        c_lib_mdl = sum(c.mdl_gain for c in adm_c)
        r_lib_mdl = sum(c.mdl_gain for c in adm_r)
        c_lib_bloat = sum(1 for c in adm_c if c.mdl_gain <= 0)
        r_lib_bloat = sum(1 for c in adm_r if c.mdl_gain <= 0)
        if (use_occam_gate and c_lib_bloat > r_lib_bloat) or c_lib_mdl < r_lib_mdl:
            regressed.append('library')
        elif c_lib_mdl > r_lib_mdl and (not use_occam_gate or c_lib_bloat == 0):
            improved.append('library')
        elif c_lib_bloat < r_lib_bloat and c_lib_mdl >= r_lib_mdl and c_lib_mdl > 0:
            improved.append('library')

    c_hs_gain = r_hs_gain = c_hs_neg = r_hs_neg = 0
    if 4 in meta_slots:
        cal_confs = _calibration_hindsight_fixtures()
        pool_hs = cal_confs + tuple(TraceConflict.from_record(x) for x in raw_conflicts[:12])
        pos_avail = sum(1 for x in pool_hs if x.conflict_features[10] > 0)
        keep_k = max(2, min(8, pos_avail + 1))
        cur_c, _ = curate_conflicts(cand_pol, pool_hs, max_keep=keep_k, dual_library=lib)
        cur_r, _ = curate_conflicts(ref_pol, pool_hs, max_keep=keep_k, dual_library=lib)
        c_hs_gain = sum(x.conflict_features[10] for x in cur_c)
        r_hs_gain = sum(x.conflict_features[10] for x in cur_r)
        c_hs_neg = sum(1 for x in cur_c if x.conflict_features[10] < 0)
        r_hs_neg = sum(1 for x in cur_r if x.conflict_features[10] < 0)
        if (len(cur_c) == 0 and len(cur_r) > 0) or (use_occam_gate and c_hs_neg > r_hs_neg) or c_hs_gain < r_hs_gain:
            regressed.append('hindsight')
        elif (c_hs_neg < r_hs_neg and len(cur_c) > 0) or (c_hs_neg <= r_hs_neg and c_hs_gain > r_hs_gain):
            improved.append('hindsight')

    c_mq_sol = r_mq_sol = c_mq_pops = r_mq_pops = 0
    if 5 in meta_slots:
        c_mq_sol, c_mq_pops = _meta_queue_assay_cost(
            cand_pol, lib, observer=meta_assay_observer, check=check
        )
        r_mq_sol, r_mq_pops = _meta_queue_assay_cost(
            ref_pol, lib, observer=meta_assay_observer, check=check
        )
        if c_mq_sol < r_mq_sol or (c_mq_sol == r_mq_sol and c_mq_pops > r_mq_pops):
            regressed.append('meta_queue')
        elif c_mq_sol > r_mq_sol or (c_mq_sol == r_mq_sol and c_mq_pops < r_mq_pops):
            improved.append('meta_queue')

    if regressed:
        accepted = False
        reason = f'second_order_regression:{",".join(regressed)}'
    elif improved:
        accepted = True
        reason = f'second_order_gain:{",".join(improved)}'
    else:
        accepted = False
        reason = 'second_order_neutral'

    return SecondOrderAssay(
        accepted=accepted,
        reason=reason,
        changed_meta_slots=tuple(meta_slots),
        improved_slots=tuple(improved),
        regressed_slots=tuple(regressed),
        cand_library_net_mdl=c_lib_mdl,
        ref_library_net_mdl=r_lib_mdl,
        cand_library_bloat=c_lib_bloat,
        ref_library_bloat=r_lib_bloat,
        cand_hindsight_gain=c_hs_gain,
        ref_hindsight_gain=r_hs_gain,
        cand_hindsight_neg_kept=c_hs_neg,
        ref_hindsight_neg_kept=r_hs_neg,
        cand_meta_targets_solved=c_mq_sol,
        ref_meta_targets_solved=r_mq_sol,
        cand_meta_pops=c_mq_pops,
        ref_meta_pops=r_mq_pops,
    )


@dataclass(frozen=True)
class MetaSearchResult:
    """Complete, JSON-auditable outcome of one `evolve_policy` meta-search step."""
    incumbent: Policy
    promoted: Policy
    accepted: bool
    promotion_kind: str
    promotion_reason: str
    delta: object
    incumbent_dev: dict
    incumbent_val: dict
    promoted_dev: dict
    promoted_val: dict
    raw_conflicts: tuple
    curated_conflicts: tuple
    conflict_stats: dict
    curation_report: dict
    hindsight_filter_stats: dict
    search_stats: dict
    cegar_stats: object
    evaluated_candidates: tuple
    cpu_ns: int
    dual_library: object = EMPTY_LIBRARY
    archive: tuple = ()

    def record(self):
        lib = EMPTY_LIBRARY if self.dual_library is None else self.dual_library
        return dict(
            incumbent=self.incumbent.record(),
            promoted=self.promoted.record(),
            accepted=self.accepted,
            promotion_kind=self.promotion_kind,
            promotion_reason=self.promotion_reason,
            delta=self.delta.record(),
            incumbent_dev_obs=observational_projection(self.incumbent_dev),
            incumbent_val_obs=observational_projection(self.incumbent_val),
            promoted_dev_obs=observational_projection(self.promoted_dev),
            promoted_val_obs=observational_projection(self.promoted_val),
            raw_conflicts=[c.record() for c in self.raw_conflicts],
            curated_conflicts=[c.record() for c in self.curated_conflicts],
            conflict_stats=dict(self.conflict_stats),
            curation_report=dict(self.curation_report),
            hindsight_filter_stats=dict(self.hindsight_filter_stats),
            search_stats={k:v for k,v in self.search_stats.items() if k!='escape_telemetry'},
            **({'escape_telemetry':self.search_stats['escape_telemetry']} if 'escape_telemetry' in self.search_stats else {}),
            cegar_stats=self.cegar_stats,
            evaluated_candidates=list(self.evaluated_candidates),
            dual_library=lib.record(),
            archive=[p.record() for p in self.archive],
            cpu_ns=self.cpu_ns,
        )


def _plan_descriptor(index, body, delta, diverse):
    if not diverse:
        return (index, delta.changed_slots, operator_count(body)>0, delta.kind)
    edits=[body[i+2] for i in delta.changed_slots]
    roots=tuple(sorted({str(x[1]) for x in edits if isinstance(x,tuple) and x[0] in ('call','partial')}))
    return (index, delta.changed_slots, any(operator_count(x)>0 for x in edits), delta.kind, roots)


def _plan_record(item):
    i,sl,c,k=item[:4]
    return dict(index=i,slots=list(sl),compound=c,kind=k,
                **({'operators':list(item[4])} if len(item)>4 else {}))


def escape_eligible(pol, incumbent, delta, verdict):
    return (delta.kind=='object_only' and pol.meta_components==incumbent.meta_components
            and not verdict.passed and verdict.reason=='insufficient_resolution'
            and verdict.premature_ancestor_deferrals==0)


def evolve_policy(
    incumbent,
    development_bank,
    validation_bank,
    *,
    archive=(),
    dual_library=EMPTY_LIBRARY,
    incumbent_dev_summary=None,
    incumbent_val_summary=None,
    contract=None,
    task_max_depth=3,
    task_budget=500,
    anytime_refine_budget=80,
    mutation_depth=1,
    include_coadaptation=True,
    meta_limit=24,
    meta_frontier="original",
    meta_selection="first_acceptable",
    prefer_meta=False,
    meta_budget=400,
    max_evals=8,
    max_conflicts=16,
    min_resolve_ratio=0.30,
    min_effort_gain_ratio=0.02,
    use_cegar=True,
    use_hindsight=True,
    use_occam_gate=True,
    allow_meta_queue=True,
    allow_second_order=True,
    extra_roots=(),
    roots_override=None,
    verify_vm=True,
    check=lambda: None,
    gate_mode="legacy",
    bridge_bank=(),
    bridge_budget=900,
    transactional=False,
    escape_mode="off",
    escape_tried_sigs=(),
    active_limit=None,
    freeze_meta=False,
    second_order_mode="legacy",
    meta_mutation_depth=1,
    assay_banks=None,
):
    """Synthesize and validate a 1st- or 2nd-order policy upgrade with zero hidden-row leakage."""
    if second_order_mode not in ('legacy','real_v1') or meta_mutation_depth not in (1,2):
        raise ValueError('invalid second-order mode or meta mutation depth')
    real_mode = second_order_mode == 'real_v1'
    if real_mode and (freeze_meta or not transactional or meta_selection != 'batch' or assay_banks is None or not allow_second_order):
        raise ValueError('real_v1 requires unfrozen transactional batch and provisioned inner banks')
    if real_mode:
        inner_ids=[str(t['id']) for b in assay_banks for t in b]
        outer_ids={str(t['id']) for b in (development_bank,validation_bank,bridge_bank) for t in b}
        if len(inner_ids)!=6 or len(set(inner_ids))!=6 or outer_ids.intersection(inner_ids):
            raise ValueError('overlapping real_v1 inner banks')
    if not real_mode and meta_mutation_depth != 1:
        raise ValueError('depth 2 meta roots require real_v1')
    # New preflight route; the historical evaluator is called unchanged.
    if active_limit is None:
        eval_bank = evaluate
    else:
        def eval_bank(*args, **kwargs):
            return evaluate(*args, active_limit=active_limit, **kwargs)
    if freeze_meta and allow_second_order:
        raise ValueError("frozen meta requires disabled second-order assays")
    start_ns = time.process_time_ns()
    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    bound_incumbent = lib.bind_policy(incumbent, compress=False)

    raw_archive = tuple(archive) if archive else (bound_incumbent,)
    bound_archive = []
    for pol in (bound_incumbent,) + raw_archive:
        bp = lib.bind_policy(pol, compress=False)
        if not any(are_policies_equivalent(bp, existing) for existing in bound_archive):
            bound_archive.append(bp)

    # 1. Evaluate incumbent on `development` (with traces for Hindsight) and `validation`
    if incumbent_dev_summary is not None and isinstance(incumbent_dev_summary.get('traces'), dict):
        inc_dev = incumbent_dev_summary
    else:
        inc_dev = eval_bank(
            bound_incumbent,
            development_bank,
            dual_library=lib,
            contract=contract,
            max_depth=task_max_depth,
            budget=task_budget,
            anytime_refine_budget=anytime_refine_budget,
            record_traces=True,
            verify_vm=verify_vm,
            check=check,
        )

    if incumbent_val_summary is not None:
        inc_val = incumbent_val_summary
    else:
        inc_val = eval_bank(
            bound_incumbent,
            validation_bank,
            dual_library=lib,
            contract=contract,
            max_depth=task_max_depth,
            budget=task_budget,
            anytime_refine_budget=anytime_refine_budget,
            record_traces=False,
            verify_vm=verify_vm,
            check=check,
        )

    # 2. Extract observational trace conflicts & curate via `bound_incumbent.hindsight` in `VM`
    raw_conflicts, conflict_stats = extract_bank_conflicts(
        inc_dev, max_per_task=16, max_total=max(32, max_conflicts * 2), deduplicate=True
    )
    curated_conflicts, curation_report = curate_conflicts(
        bound_incumbent,
        raw_conflicts,
        max_keep=max_conflicts,
        dual_library=lib,
    )

    # 3. Configure `MetaCEGARObserver` (or structural ablation fallback) + `HindsightFilter`
    meta_alg = lib.meta_algebra
    if use_cegar:
        observer = MetaCEGARObserver(
            extra_ops=lib.meta_extra_ops,
            algebra=meta_alg,
            incumbent=bound_incumbent.components,
            use_quotient=True,
        )
        arena = observer.arena
        archive_sigs = {universal_signature(p, arena=arena) for p in bound_archive}
    else:
        observer = StructuralObserver(algebra=meta_alg, use_symmetric_quotient=True)
        arena = None
        archive_sigs = {p.body for p in bound_archive}

    if use_hindsight and curated_conflicts:
        h_filter = HindsightFilter(
            curated_conflicts,
            extra_ops=lib.meta_extra_ops,
            incumbent=bound_incumbent,
            arena=arena,
            min_resolve_ratio=min_resolve_ratio,
            max_premature_deferrals=0,
            allow_unchanged_queue_prune=allow_second_order,
        )
    else:
        h_filter = HindsightFilter(
            (),
            extra_ops=lib.meta_extra_ops,
            incumbent=bound_incumbent,
            arena=arena,
            min_resolve_ratio=0.0,
            min_resolved=0,
            allow_unchanged_queue_prune=allow_second_order,
        )

    escape = escape_mode == 'heuristic_v1'
    if escape_mode not in ('off','heuristic_v1') or (escape and not (transactional and bridge_bank and gate_mode=='pareto_u' and meta_selection=='batch' and current() is not None and current().weights is not None)):
        raise ValueError('invalid escape mode')
    escape_pool=[];escape_seen=set();escape_sigs={};pool_detected=0
    seen_cand_sigs = set(archive_sigs)
    verdict_cache = {}
    candidate_events = []
    filter_decisions = []

    def candidate_event(term, stage, cost):
        candidate_events.append(dict(body=term, nodes=ast_nodes(term),
                                     depth=ast_depth(term), stage=stage, cost=cost))

    def filter_result(pol, reason, passed):
        filter_decisions.append(dict(body=pol.body, nodes=ast_nodes(pol.body),
                                     depth=ast_depth(pol.body), reason=reason, passed=passed))
        return passed

    def meta_candidate_filter(term, _obs):
        nonlocal pool_detected
        check()
        pol = Policy.from_body(term, extra_ops=lib.meta_extra_ops)
        if freeze_meta and pol.meta_components != bound_incumbent.meta_components:
            return filter_result(pol, "frozen_meta", False)
        if not allow_meta_queue and pol.meta_queue != bound_incumbent.meta_queue:
            return filter_result(pol, 'meta_queue_disabled', False)
        sig = universal_signature(pol, arena=arena) if use_cegar else pol.body
        if sig in seen_cand_sigs:
            return filter_result(pol, 'archive_or_seen_equivalent', False)
        delta = classify_policy_delta(pol, bound_incumbent, arena=arena)
        if delta.kind == 'identical':
            seen_cand_sigs.add(sig)
            return filter_result(pol, 'identical', False)
        if real_mode and not delta.meta_changed and pol.meta_components!=bound_incumbent.meta_components:
            return filter_result(pol,'real_v1:uncertified_meta_representation_change',False)
        if not allow_second_order and delta.kind == 'meta_only':
            return filter_result(pol, 'second_order_disabled', False)
        if use_hindsight and curated_conflicts:
            verdict = h_filter.evaluate_policy(pol, count_telemetry=True)
            if not verdict.passed:
                if escape and escape_eligible(pol,bound_incumbent,delta,verdict):
                    pool_detected+=1
                    # Canonical AST string, not arena-local CEGAR class ID.
                    persistent=repr(pol.body)
                    if sig not in escape_seen and len(escape_pool)<512:
                        escape_seen.add(sig)
                        escape_sigs[persistent]=sig
                        escape_pool.append(dict(sig=persistent,body=pol.body,nodes=ast_nodes(pol.body),
                            changed_slots=list(delta.changed_slots),resolved_count=verdict.resolved_count,
                            discovery_index=len(filter_decisions),verdict=verdict.record()))
                        verdict_cache[pol.body]=verdict
                return filter_result(pol, 'hindsight_rejected', False)
            verdict_cache[pol.body] = verdict
        else:
            verdict_cache[pol.body] = h_filter.evaluate_policy(pol, count_telemetry=True)
        seen_cand_sigs.add(sig)
        return filter_result(pol, 'passed', True)

    exec_policy = (
        bound_incumbent if allow_meta_queue
        else Policy(
            bound_incumbent.queue,
            bound_incumbent.hole,
            bound_incumbent.prune,
            bound_incumbent.library,
            bound_incumbent.hindsight,
            V('cost'),
            extra_ops=lib.meta_extra_ops,
        )
    )
    # Experimental isolation: object prune still evolves, meta prune is neutral.
    # Certified refutation remains active in best_first.
    if meta_frontier in ('slots_split', 'slots_e1'):
        exec_policy = Policy(exec_policy.queue, exec_policy.hole, 0,
                             exec_policy.library, exec_policy.hindsight,
                             exec_policy.meta_queue, extra_ops=lib.meta_extra_ops)
    if roots_override is not None:
        roots = tuple(dict.fromkeys(roots_override))
    else:
        roots = tuple(dict.fromkeys(
            tuple(extra_roots)
            + mutation_roots(bound_archive, depth=mutation_depth, include_coadaptation=include_coadaptation)
        ))

    if real_mode and meta_mutation_depth == 2 and roots_override is None:
        def has_hole(term):
            return isinstance(term,tuple) and bool(term) and (term[0]==HOLE or any(has_hole(x) for x in term[1:]))
        deep_meta = tuple(r for r in mutation_roots(bound_archive,depth=2,include_coadaptation=include_coadaptation)
                          if r[:2]==('call','policy_bundle') and any(has_hole(c) for c in r[5:]))
        roots = tuple(dict.fromkeys(roots + deep_meta))

    terms, search_stats = best_first(
        policy_program(lib.meta_extra_ops),
        'candidate_policy',
        lib.meta_weights,
        depth=max(mutation_depth, meta_mutation_depth) + 1,
        limit=max(1, int(meta_limit)),
        budget=max(1, int(meta_budget)),
        grammar=lib.meta_grammar,
        extra_leaves=POLICY_LEAVES,
        scheduler=Scheduler(exec_policy, domain='meta'),
        observer=observer,
        algebra=meta_alg,
        roots=roots,
        candidate_filter=meta_candidate_filter,
        candidate_event=candidate_event,
        frontier_diagnostics=True,
        frontier_strategy=meta_frontier,
        frontier_incumbent=bound_incumbent.body,
        check=check,
    )

    # Pre-extract optional task/policy abstraction candidates once if any `library`-mutating candidate appears
    dev_consistent_corpus = tuple(
        r['term'] for r in inc_dev['rows'] if r.get('consistent') and r.get('term') is not None
    )
    cached_lib_candidates = None
    shared_mq_assay_obs = MetaCEGARObserver(
        extra_ops=lib.meta_extra_ops,
        algebra=meta_alg,
        incumbent=ANCESTOR_COMPONENTS,
    )

    def get_library_candidates():
        nonlocal cached_lib_candidates
        if cached_lib_candidates is None:
            t_cands = extract_task_candidates(
                dev_consistent_corpus, lib, policy=bound_incumbent, max_candidates=3, check=check
            ) if dev_consistent_corpus else []
            m_cands = extract_policy_candidates(
                bound_archive, lib, executor=bound_incumbent, assay_targets=(), max_candidates=2, check=check
            ) if len(bound_archive) >= 2 else []
            cached_lib_candidates = tuple(t_cands) + tuple(m_cands)
        return cached_lib_candidates

    cmp_fn = (
        (lambda c, r: paired_obs_comparison(c, r, min_effort_gain_ratio=min_effort_gain_ratio, gate_mode=gate_mode))
        if use_occam_gate
        else (lambda c, r: _naive_obs_comparison(c, r, min_effort_gain_ratio=min_effort_gain_ratio))
    )

    if gate_mode != "legacy" and not use_occam_gate:
        raise ValueError("pareto_u requires Occam gate")
    bridge_ref = None
    evaluated_logs = []
    winner_pol = bound_incumbent
    winner_dev = inc_dev
    winner_val = inc_val
    winner_delta = classify_policy_delta(bound_incumbent, bound_incumbent, arena=arena)
    winner_kind = 'none'
    winner_reason = 'no_improving_candidate'
    accepted = False

    eval_cap = max(1, int(max_evals))
    obj_evals_used = 0
    skipped_budget = set()

    batch = meta_selection == 'batch'
    if meta_selection not in ('batch', 'first_acceptable'):
        raise ValueError('Unknown selection strategy')
    if escape:
        escape_pool=[c for c in escape_pool if escape_sigs[c['sig']] not in seen_cand_sigs]
    escape_candidate=select_escape_candidate(escape_pool,escape_tried_sigs) if escape else None
    escape_body=escape_candidate['body'] if escape_candidate else None
    escape_index=len(terms) if escape_candidate else None
    escape_start=None;escape_cost=0;escape_ref_cost=0;escape_finished=False
    escape_reason=None;escape_deltas={};displaced=None
    plan_data = []
    diverse_plan = meta_frontier in ('slots_ops', 'slots_e1')
    if batch:
        for idx, (_, body) in enumerate(terms):
            d = classify_policy_delta(Policy.from_body(body, extra_ops=lib.meta_extra_ops), bound_incumbent, arena=arena)
            if d.kind != 'identical' and (allow_second_order or d.kind != 'meta_only'):
                plan_data.append(_plan_descriptor(idx, body, d, diverse_plan))
        planned = evaluation_plan(plan_data, eval_cap, prefer_meta, diverse=diverse_plan)
        if escape_candidate:
            ordinary=planned
            planned=evaluation_plan(plan_data,eval_cap,prefer_meta,diverse=diverse_plan,escape_candidate=escape_index)
            if len(ordinary)==eval_cap: displaced=repr(terms[ordinary[-1]][1])
        selected_indices = set(planned)
        skipped_budget = {body for i,(_,body) in enumerate(terms) if i not in selected_indices}
        eval_terms = [(0,escape_body) if i==escape_index else terms[i] for i in planned]
    else:
        eval_terms = terms
    def real_assay(cand, delta):
        skip = real_v1_skip_reason(inc_dev, delta.changed_slots)
        if skip is not None:
            return dict(schema='G2_meta_real_v1_skipped', reason=skip, accepted=False,
                        assay_complete=False, informative=False, parent_U=0)
        return run_meta_productivity_assay_shared(bound_incumbent,bound_incumbent,cand,lib,
                                                  *assay_banks,learner=evolve_policy)

    candidate_results = {}
    completed_dev = {}
    exhausted = False
    try:
        for _cost, body in eval_terms:
            check()
            cand_pol = Policy.from_body(body, extra_ops=lib.meta_extra_ops)
            delta = classify_policy_delta(cand_pol, bound_incumbent, arena=arena)
            h_verdict = verdict_cache.get(body) or h_filter.evaluate_policy(cand_pol, count_telemetry=False)

            if escape_candidate and body==escape_body:
                escape_start=current().spent
                def esc_eval(bank,budget,traces=False):
                    return eval_bank(cand_pol,bank,dual_library=lib,contract=contract,max_depth=task_max_depth,
                        budget=budget,anytime_refine_budget=anytime_refine_budget,record_traces=traces,verify_vm=verify_vm,check=check)
                cand_dev=esc_eval(development_bank,task_budget,True)
                cand_val=None;cb=None
                if escape_local_check(cand_dev,inc_dev)['passed']:
                    cand_val=esc_eval(validation_bank,task_budget)
                    if escape_local_check(cand_val,inc_val)['passed']:
                        if bridge_ref is None:
                            ref_start=current().spent
                            try:
                                bridge_ref=eval_bank(bound_incumbent,bridge_bank,dual_library=lib,contract=contract,
                                    max_depth=task_max_depth,budget=bridge_budget,anytime_refine_budget=anytime_refine_budget,
                                    record_traces=False,verify_vm=verify_vm,check=check)
                            finally:
                                escape_ref_cost=current().spent-ref_start
                        cb=esc_eval(bridge_bank,bridge_budget)
                ec=escape_3bank_comparison(cand_dev,inc_dev,cand_val,inc_val,cb,bridge_ref)
                escape_finished=True;escape_reason=ec['reason'];escape_deltas=ec['u_deltas']
                escape_cost=current().spent-escape_start-escape_ref_cost
                evaluated_logs.append(dict(policy=cand_pol.record(),delta=delta.record(),hindsight_verdict=h_verdict.record(),
                    second_order_assay=None,dev_comparison=None,val_comparison=None,escape_comparison=ec,
                    cand_dev_obs={k:v for k,v in observational_projection(cand_dev).items() if k!='traces'},
                    cand_val_obs=observational_projection(cand_val) if cand_val is not None else None,
                    **({'bridge_comparison':ec['bridge']} if 'bridge' in ec else {}),
                    acceptance_route='escape',accepted=ec['passed'],reason=ec['reason']))
                if ec['passed']:
                    candidate_results[body]=cand_val;completed_dev[body]=cand_dev
                continue
            if delta.kind == 'meta_only':
                if not allow_second_order:
                    continue
                if real_mode:
                    ra=real_assay(cand_pol,delta)
                    evaluated_logs.append(dict(policy=cand_pol.record(),delta=delta.record(),
                        hindsight_verdict=h_verdict.record(),second_order_assay=None,
                        real_v1_assay=ra,dev_comparison=None,val_comparison=None,
                        accepted=ra['accepted'],reason=ra['reason']))
                    continue
                so_assay = evaluate_second_order_gain(
                    cand_pol,
                    bound_incumbent,
                    changed_slots=delta.changed_slots,
                    dual_library=lib,
                    library_candidates=get_library_candidates() if 3 in delta.changed_slots else (),
                    raw_conflicts=raw_conflicts,
                    use_occam_gate=use_occam_gate,
                    meta_assay_observer=shared_mq_assay_obs,
                    check=check,
                )
                entry = dict(
                    policy=cand_pol.record(),
                    delta=delta.record(),
                    hindsight_verdict=h_verdict.record(),
                    second_order_assay=so_assay.record(),
                    dev_comparison=None,
                    val_comparison=None,
                    accepted=so_assay.accepted,
                    reason=so_assay.reason,
                )
                evaluated_logs.append(entry)
                if so_assay.accepted and not batch:
                    winner_pol = cand_pol
                    winner_dev = inc_dev
                    winner_val = inc_val
                    winner_delta = delta
                    winner_kind = 'meta_only'
                    winner_reason = so_assay.reason
                    accepted = True
                    break
                continue

            if not batch and obj_evals_used >= eval_cap:
                skipped_budget.add(body)
                continue
            obj_evals_used += 1

            # Stage 1: Evaluate on `development_bank`
            cand_dev = eval_bank(
                cand_pol,
                development_bank,
                dual_library=lib,
                contract=contract,
                max_depth=task_max_depth,
                budget=task_budget,
                anytime_refine_budget=anytime_refine_budget,
                record_traces=bool(transactional and batch),
                verify_vm=verify_vm,
                check=check,
            )
            comp_dev = cmp_fn(cand_dev, inc_dev)

            if not comp_dev.accepted:
                evaluated_logs.append(dict(
                    policy=cand_pol.record(),
                    delta=delta.record(),
                    hindsight_verdict=h_verdict.record(),
                    second_order_assay=None,
                    dev_comparison=comp_dev.record(),
                    val_comparison=None,
                    cand_dev_obs={k:v for k,v in observational_projection(cand_dev).items() if k != "traces"},
                    cand_val_obs=None,
                    accepted=False,
                    reason=f'dev_rejected:{comp_dev.reason}',
                ))
                continue

            # Stage 2: Evaluate on `validation_bank`
            cand_val = eval_bank(
                cand_pol,
                validation_bank,
                dual_library=lib,
                contract=contract,
                max_depth=task_max_depth,
                budget=task_budget,
                anytime_refine_budget=anytime_refine_budget,
                record_traces=False,
                verify_vm=verify_vm,
                check=check,
            )
            comp_val = cmp_fn(cand_val, inc_val)

            bridge = None
            if comp_val.accepted and bridge_bank:
                def bridge_eval(pol):
                    return eval_bank(pol, bridge_bank, dual_library=lib, contract=contract,
                        max_depth=task_max_depth, budget=bridge_budget,
                        anytime_refine_budget=anytime_refine_budget, record_traces=False,
                        verify_vm=verify_vm, check=check)
                if bridge_ref is None:
                    bridge_ref = bridge_eval(bound_incumbent)
                bridge = bridge_comparison(bridge_eval(cand_pol), bridge_ref)
            bridge_ok = bridge is None or bridge['passed']
            so_assay = None
            ra = None
            joint_ok = True
            if comp_val.accepted and bridge_ok and delta.kind == 'joint' and real_mode:
                ra=real_assay(cand_pol,delta)
                joint_ok=ra['accepted']
            elif comp_val.accepted and bridge_ok and delta.kind == 'joint':
                so_assay = evaluate_second_order_gain(
                    cand_pol,
                    bound_incumbent,
                    changed_slots=delta.changed_slots,
                    dual_library=lib,
                    library_candidates=get_library_candidates() if 3 in delta.changed_slots else (),
                    raw_conflicts=raw_conflicts,
                    use_occam_gate=use_occam_gate,
                    meta_assay_observer=shared_mq_assay_obs,
                    check=check,
                )
                if so_assay.regressed_slots:
                    joint_ok = False

            cand_accepted = bool(comp_val.accepted and bridge_ok and joint_ok)
            if not comp_val.accepted:
                reason_str = f'val_rejected:{comp_val.reason}'
            elif not bridge_ok:
                reason_str = "bridge_rejected:non_regression"
            elif not joint_ok:
                reason_str = f'joint_meta_rejected:{ra["reason"] if ra is not None else so_assay.reason}'
            else:
                reason_str = f'val_accepted:{comp_val.reason}'

            evaluated_logs.append(dict(
                policy=cand_pol.record(),
                delta=delta.record(),
                hindsight_verdict=h_verdict.record(),
                second_order_assay=None if so_assay is None else so_assay.record(),
                **({'real_v1_assay':ra} if ra is not None else {}),
                dev_comparison=comp_dev.record(),
                val_comparison=comp_val.record(),
                cand_dev_obs={k:v for k,v in observational_projection(cand_dev).items() if k != "traces"},
                cand_val_obs=observational_projection(cand_val),
                **({"bridge_comparison":bridge} if bridge is not None else {}),
                accepted=cand_accepted,
                reason=reason_str,
            ))

            if batch and cand_accepted:
                candidate_results[body] = cand_val
                if transactional:
                    completed_dev[body] = cand_dev
            if cand_accepted and not batch:
                # Re-evaluate promoted winner on `development_bank` with `record_traces=True`
                # so downstream generations / audits have complete traces!
                winner_dev = eval_bank(
                    cand_pol,
                    development_bank,
                    dual_library=lib,
                    contract=contract,
                    max_depth=task_max_depth,
                    budget=task_budget,
                    anytime_refine_budget=anytime_refine_budget,
                    record_traces=True,
                    verify_vm=verify_vm,
                    check=check,
                )
                winner_val = cand_val
                winner_pol = cand_pol
                winner_delta = delta
                winner_kind = delta.kind
                winner_reason = reason_str
                accepted = True
                break
    except BudgetExhausted:
        if not (transactional and batch):
            raise
        exhausted = True
        if escape_start is not None and not escape_finished:
            escape_cost=current().spent-escape_start-escape_ref_cost
    if transactional and current() is not None:
        current().completed_candidates = len(evaluated_logs)
        current().eligible_candidates = sum(bool(x['accepted']) for x in evaluated_logs)
        current().phase = 'meta_commit'
        current().release_commit()

    if batch:
        winner_idx = select_winner(evaluated_logs, prefer_meta, object_ranking_mode="three_bank_u" if escape else "val_legacy", second_order_mode=second_order_mode)
        for i, entry in enumerate(evaluated_logs):
            entry['selected'] = i == winner_idx
        if winner_idx is not None:
            entry = evaluated_logs[winner_idx]
            winner_pol = Policy.from_record(entry['policy'], fallback_extra_ops=lib.meta_extra_ops)
            winner_delta = classify_policy_delta(winner_pol, bound_incumbent, arena=arena)
            winner_kind = winner_delta.kind
            winner_reason = entry['reason']
            accepted = True
            if winner_kind != 'meta_only':
                winner_val = candidate_results[winner_pol.body]
                if transactional and exhausted:
                    winner_dev = completed_dev[winner_pol.body]
                else:
                    if transactional and current() is not None and current().limit is not None:
                        current().reserve_commit(min(250_000_000, current().limit // 10))
                    try:
                        winner_dev = eval_bank(winner_pol, development_bank, dual_library=lib, contract=contract,
                            max_depth=task_max_depth, budget=task_budget, anytime_refine_budget=anytime_refine_budget,
                            record_traces=True, verify_vm=verify_vm, check=check)
                    except BudgetExhausted:
                        if not transactional:
                            raise
                        winner_dev = completed_dev[winner_pol.body]
                        exhausted = True
                    finally:
                        if transactional and current() is not None:
                            current().release_commit()
        search_stats['batch_selection'] = dict(schema='rsi_r_2.2.batch.v1', cap=eval_cap,
            prefer_meta=bool(prefer_meta), plan=[_plan_record(item) for item in plan_data],
            **({'operator_diversity':True} if diverse_plan else {}),
            planned=planned, selected_log_index=winner_idx,
            **({'budget_exhausted':True,'completed_indices':planned[:len(evaluated_logs)]} if exhausted else {}))
    if exhausted and not accepted:
        winner_reason = "no_improving_candidate:u_budget"
    evaluated_by_body = {tuples(e['policy']['body']): e for e in evaluated_logs}
    dispositions = []
    for _cost, body in terms:
        entry = evaluated_by_body.get(body)
        reason = (entry['reason'] if entry is not None else
                  ('batch_eval_budget' if batch else 'object_eval_budget') if body in skipped_budget else
                  'u_budget' if exhausted else 'not_reached_after_promotion' if accepted else 'not_evaluated')
        dispositions.append(dict(body=body, nodes=ast_nodes(body), depth=ast_depth(body),
                                 evaluated=entry is not None,
                                 accepted=bool(entry and entry['accepted']), reason=reason,
                                 **({'selected':bool(entry and entry['selected'])} if batch else {})))
    if escape:
        won=bool(escape_candidate and accepted and winner_pol.body==escape_body)
        changed=winner_pol.key!=bound_incumbent.key
        after=next_escape_memory(escape_tried_sigs,escape_candidate,escape_finished,changed)
        search_stats['escape_telemetry']=dict(pool_detected_count=pool_detected,pool_unique_count=len(escape_pool),
            pool_untried_count=sum(c['sig'] not in escape_tried_sigs for c in escape_pool),pool=escape_pool,
            selected_candidate=escape_candidate,plan_position=planned.index(escape_index) if escape_candidate else None,
            displaced_ordinary_sig=displaced,evaluation_status=('not_scheduled' if not escape_candidate else
                'completed_accepted' if escape_finished and any(e['accepted'] and e.get('acceptance_route')=='escape' for e in evaluated_logs) else
                'completed_rejected' if escape_finished else 'truncated_u_budget'),
            stage_reason=escape_reason if escape_finished else ('budget_before_start' if escape_candidate and escape_start is None else 'budget_during_evaluation' if escape_candidate else None),
            u_spent_escape=escape_cost,shared_bridge_ref_U=escape_ref_cost,u_deltas=escape_deltas,won_selection=won,
            tried_sigs_before=list(escape_tried_sigs),tried_sigs_after=list(after))
    search_stats['candidate_diagnostics'] = dict(schema='rsi_r_2.1.candidates.v1',
        closed_events=candidate_events, filter_decisions=filter_decisions,
        dispositions=dispositions)

    return MetaSearchResult(
        incumbent=bound_incumbent,
        promoted=winner_pol,
        accepted=accepted,
        promotion_kind=winner_kind,
        promotion_reason=winner_reason,
        delta=winner_delta,
        incumbent_dev=inc_dev,
        incumbent_val=inc_val,
        promoted_dev=winner_dev,
        promoted_val=winner_val,
        raw_conflicts=raw_conflicts,
        curated_conflicts=curated_conflicts,
        conflict_stats=conflict_stats,
        curation_report=curation_report,
        hindsight_filter_stats=h_filter.record(),
        search_stats=search_stats,
        cegar_stats=observer.record() if use_cegar else None,
        evaluated_candidates=tuple(evaluated_logs),
        cpu_ns=time.process_time_ns() - start_ns,
        dual_library=lib,
        archive=tuple(bound_archive),
    )


def audit_meta_search(
    meta_record,
    development_bank,
    validation_bank,
    *,
    dual_library=None,
    library_record=None,
    use_occam_gate=True,
    min_effort_gain_ratio=0.02,
    gate_mode="legacy",
    bridge_bank=(),
    second_order_mode='legacy',
    freeze_meta=False,
    assay_banks=None,
):
    """Independently verify a `MetaSearchResult.record()` (or JSON dict) end-to-end."""
    rec = meta_record.record() if hasattr(meta_record, 'record') else dict(meta_record)
    checks = 0
    supplied_lib = None
    if library_record is not None:
        checks += audit_dual_library(library_record)
        supplied_lib = DualLibrary.from_record(library_record)
    elif dual_library is not None:
        supplied_lib = dual_library
        if supplied_lib.task_primitives or supplied_lib.meta_primitives:
            checks += audit_dual_library(supplied_lib.record())
    if rec.get('dual_library') is not None:
        checks += audit_dual_library(rec['dual_library'])
        search_lib = DualLibrary.from_record(rec['dual_library'])
        if supplied_lib is not None:
            n_t = len(search_lib.task_primitives)
            n_m = len(search_lib.meta_primitives)
            if (supplied_lib.task_primitives[:n_t] != search_lib.task_primitives
                    or supplied_lib.meta_primitives[:n_m] != search_lib.meta_primitives):
                raise ValueError('MetaSearch dual_library is not a valid prefix of supplied DualLibrary')
    else:
        search_lib = EMPTY_LIBRARY if supplied_lib is None else supplied_lib

    inc_pol = Policy.from_record(rec['incumbent'], fallback_extra_ops=search_lib.meta_extra_ops)
    prom_pol = Policy.from_record(rec['promoted'], fallback_extra_ops=search_lib.meta_extra_ops)
    accepted = bool(rec['accepted'])
    from meta_cegar import BundleQuotientArena
    audit_arena = BundleQuotientArena(extra_ops=search_lib.meta_extra_ops)
    actual_delta = classify_policy_delta(prom_pol, inc_pol, arena=audit_arena)
    rec_delta = rec.get('delta', {})
    if list(actual_delta.changed_slots) != list(rec_delta.get('changed_slots', [])):
        raise ValueError(
            f'MetaSearch delta changed_slots mismatch: {rec_delta.get("changed_slots")} '
            f'!= {list(actual_delta.changed_slots)}'
        )
    if actual_delta.kind != rec_delta.get('kind'):
        raise ValueError(
            f'MetaSearch delta kind mismatch: {rec_delta.get("kind")!r} != {actual_delta.kind!r}'
        )
    if accepted and actual_delta.kind == 'identical':
        raise ValueError('MetaSearch claims accepted=True on an identical universal clone')
    if not accepted and actual_delta.kind != 'identical':
        raise ValueError('MetaSearch claims accepted=False while returning a mutated promoted policy')
    checks += 1

    inc_dev_obs = rec['incumbent_dev_obs']
    inc_val_obs = rec['incumbent_val_obs']
    checks += audit_observational_summary(inc_dev_obs, development_bank, dual_library=search_lib)
    checks += audit_observational_summary(inc_val_obs, validation_bank, dual_library=search_lib)
    if 'promoted_dev_obs' in rec and rec['promoted_dev_obs'] is not None:
        checks += audit_observational_summary(rec['promoted_dev_obs'], development_bank, dual_library=search_lib)
    if 'promoted_val_obs' in rec and rec['promoted_val_obs'] is not None:
        checks += audit_observational_summary(rec['promoted_val_obs'], validation_bank, dual_library=search_lib)

    curated = rec['curated_conflicts']
    raw_pool = rec['raw_conflicts']
    cur_rep = rec['curation_report']
    hf_stats = rec['hindsight_filter_stats']
    verdict_pairs = [
        (entry['policy'], entry['hindsight_verdict'])
        for entry in rec.get('evaluated_candidates', ())
        if entry.get('hindsight_verdict') is not None
    ]
    pool_for_audit=rec.get('escape_telemetry',{}).get('pool',())
    if pool_for_audit:
        verdict_pairs.extend((Policy.from_body(tuples(c['body']),extra_ops=search_lib.meta_extra_ops),c['verdict']) for c in pool_for_audit)
    hf_total = int(hf_stats.get('total_conflicts', len(curated)))
    if hf_total not in (0, len(curated)):
        raise ValueError(
            f'MetaSearch hindsight_filter_stats.total_conflicts={hf_total} != 0 or {len(curated)}'
        )
    active_filter = bool(curated and hf_total > 0)
    checks += audit_hindsight(
        curated, evaluation_summary=inc_dev_obs, curator_policy=inc_pol,
        dual_library=search_lib, curation_report=cur_rep, raw_pool=raw_pool,
        filter_verdicts=verdict_pairs if active_filter else None,
        filter_config=dict(
            incumbent=inc_pol,
            min_resolve_ratio=float(hf_stats.get('min_resolve_ratio', 0.30)),
            min_resolved=int(hf_stats.get('min_resolved', 1)),
            max_premature_deferrals=hf_stats.get('max_premature_deferrals', 0),
            allow_unchanged_queue_prune=bool(hf_stats.get('allow_unchanged_queue_prune', True)),
        ),
    )
    if not active_filter and verdict_pairs:
        checks += audit_hindsight(
            (), dual_library=search_lib, filter_verdicts=verdict_pairs,
            filter_config=dict(
                incumbent=inc_pol, min_resolve_ratio=0.0, min_resolved=0,
                allow_unchanged_queue_prune=bool(hf_stats.get('allow_unchanged_queue_prune', True)),
            ),
        )

    raw_arch_recs = rec.get('archive')
    if raw_arch_recs:
        dedup_arch = []
        for p_rec in raw_arch_recs:
            bp = search_lib.bind_policy(Policy.from_record(p_rec, fallback_extra_ops=search_lib.meta_extra_ops), compress=False)
            if not any(are_policies_equivalent(bp, ex, arena=audit_arena) for ex in dedup_arch):
                dedup_arch.append(bp)
        bound_archive = tuple(dedup_arch)
    else:
        bound_archive = (inc_pol,)

    cmp_fn = (
        (lambda c, r: paired_obs_comparison(c, r, min_effort_gain_ratio=min_effort_gain_ratio, gate_mode=gate_mode))
        if use_occam_gate
        else (lambda c, r: _naive_obs_comparison(c, r, min_effort_gain_ratio=min_effort_gain_ratio))
    )
    dev_consistent_corpus = tuple(tuples(r['term']) for r in inc_dev_obs['rows'] if r.get('consistent') and r.get('term') is not None)
    lib_cands_cache = None
    mq_obs = MetaCEGARObserver(extra_ops=search_lib.meta_extra_ops, algebra=search_lib.meta_algebra, incumbent=ANCESTOR_COMPONENTS)

    def get_audit_library_candidates():
        nonlocal lib_cands_cache
        if lib_cands_cache is None:
            t_cands = extract_task_candidates(dev_consistent_corpus, search_lib, policy=inc_pol, max_candidates=3) if dev_consistent_corpus else []
            m_cands = extract_policy_candidates(bound_archive, search_lib, executor=inc_pol, assay_targets=(), max_candidates=2) if len(bound_archive) >= 2 else []
            lib_cands_cache = tuple(t_cands) + tuple(m_cands)
        return lib_cands_cache

    batch_info = rec.get('search_stats', {}).get('batch_selection')
    escape_tel=rec.get('escape_telemetry')
    real_mode=second_order_mode=='real_v1'
    if real_mode and assay_banks is None:raise ValueError('real_v1 audit requires provisioned banks')
    if freeze_meta and (prom_pol.meta_components!=inc_pol.meta_components or prom_pol.extra_ops!=inc_pol.extra_ops):
        raise ValueError('frozen_meta promoted a changed mechanism')
    def audit_real(entry,cand,delta):
        if not real_mode or entry.get('second_order_assay') is not None or 'real_v1_assay' not in entry:
            raise ValueError('real_v1 assay missing or fixtures present')
        a=entry['real_v1_assay']
        n=audit_real_v1_assay(a,assay_banks,inc_pol,inc_pol,cand,search_lib,
            skip_reason=real_v1_skip_reason(inc_dev_obs,delta.changed_slots))
        return a['accepted'],n
    seen_eval_cids = set()
    any_entry_accepted = False
    for entry in rec.get('evaluated_candidates', ()):
        cand_pol = Policy.from_record(entry['policy'], fallback_extra_ops=search_lib.meta_extra_ops)
        c_delta = classify_policy_delta(cand_pol, inc_pol, arena=audit_arena)
        if c_delta.kind == 'identical':
            raise ValueError('Evaluated candidate in MetaSearch is an identical clone of incumbent')
        if c_delta.candidate_cids in seen_eval_cids and rec.get('cegar_stats') is not None:
            raise ValueError('Duplicate universal CEGAR policy evaluated in MetaSearch')
        seen_eval_cids.add(c_delta.candidate_cids)
        if c_delta.kind != entry['delta']['kind']:
            raise ValueError('Candidate delta kind mismatch in evaluated_candidates')
        if freeze_meta and (cand_pol.meta_components!=inc_pol.meta_components or c_delta.meta_changed):
            raise ValueError('frozen_meta evaluated a changed mechanism')
        if real_mode and entry.get('second_order_assay') is not None:raise ValueError('fixtures used in real_v1')
        if not real_mode and 'real_v1_assay' in entry:raise ValueError('unexpected real_v1 assay in legacy')
        if real_mode and cand_pol.meta_components!=inc_pol.meta_components and not c_delta.meta_changed:raise ValueError('uncertified meta representation change')
        if entry.get('acceptance_route')=='escape':
            v=entry['hindsight_verdict']
            if escape_tel is None or c_delta.kind!='object_only' or cand_pol.meta_components!=inc_pol.meta_components or v['passed'] or v['reason']!='insufficient_resolution' or v['premature_ancestor_deferrals']!=0:
                raise ValueError('ineligible escape evaluation')
            d=entry['cand_dev_obs'];val=entry['cand_val_obs'];b=entry.get('bridge_comparison')
            checks+=audit_observational_summary(d,development_bank,dual_library=search_lib)
            if val is not None:checks+=audit_observational_summary(val,validation_bank,dual_library=search_lib)
            if b is not None:
                for field in ('candidate_obs','reference_obs'):
                    checks+=audit_observational_summary(b[field],bridge_bank,dual_library=search_lib)
            exp=escape_3bank_comparison(d,inc_dev_obs,val,inc_val_obs,b['candidate_obs'] if b else None,b['reference_obs'] if b else None)
            if exp!=entry['escape_comparison'] or entry['accepted']!=exp['passed'] or entry['reason']!=exp['reason']:
                raise ValueError('escape comparison mismatch')
            if (val is not None)!=exp['dev']['passed'] or bool(b)!=bool(exp.get('val',{}).get('passed')):
                raise ValueError('escape short circuit mismatch')
        elif c_delta.kind == 'meta_only' and real_mode:
            ok,n=audit_real(entry,cand_pol,c_delta);checks+=n
            if entry['accepted']!=ok or entry['reason']!=entry['real_v1_assay']['reason']:
                raise ValueError('real_v1 meta promotion mismatch')
        elif c_delta.kind == 'meta_only':
            re_so = evaluate_second_order_gain(
                cand_pol, inc_pol, changed_slots=c_delta.changed_slots, dual_library=search_lib,
                library_candidates=get_audit_library_candidates() if 3 in c_delta.changed_slots else (),
                raw_conflicts=raw_pool, use_occam_gate=use_occam_gate, meta_assay_observer=mq_obs,
            )
            got_so = entry.get('second_order_assay') or {}
            if bool(entry['accepted']) != re_so.accepted or bool(got_so.get('accepted')) != re_so.accepted:
                raise ValueError(f'Tampered second-order assay verdict: got {entry["accepted"]} != exact {re_so.accepted}')
            if batch_info is not None and got_so != re_so.record():
                raise ValueError('Batch second-order assay metrics mismatch')
            checks += 1
        else:
            c_dev_obs = entry.get('cand_dev_obs')
            if c_dev_obs is None:
                raise ValueError('Missing cand_dev_obs on evaluated object candidate')
            checks += audit_observational_summary(c_dev_obs, development_bank, dual_library=search_lib)
            re_dev = cmp_fn(c_dev_obs, inc_dev_obs)
            got_dev = entry.get('dev_comparison') or {}
            if bool(got_dev.get('accepted')) != re_dev.accepted or got_dev.get('reason') != re_dev.reason:
                raise ValueError('Tampered development Occam comparison in MetaSearch')
            if batch_info is not None and got_dev != re_dev.record():
                raise ValueError('Batch development metrics mismatch')
            checks += 1
            if re_dev.accepted:
                c_val_obs = entry.get('cand_val_obs')
                if c_val_obs is None:
                    raise ValueError('Missing cand_val_obs on dev-accepted candidate')
                checks += audit_observational_summary(c_val_obs, validation_bank, dual_library=search_lib)
                re_val = cmp_fn(c_val_obs, inc_val_obs)
                got_val = entry.get('val_comparison') or {}
                if bool(got_val.get('accepted')) != re_val.accepted or got_val.get('reason') != re_val.reason:
                    raise ValueError('Tampered validation Occam comparison in MetaSearch')
                if batch_info is not None and got_val != re_val.record():
                    raise ValueError('Batch validation metrics mismatch')
                expected_acc = re_val.accepted
                bridge = entry.get('bridge_comparison')
                if bool(bridge) != bool(expected_acc and bridge_bank):
                    raise ValueError('bridge evaluation presence mismatch')
                if bridge is not None:
                    for field in ('candidate_obs','reference_obs'):
                        checks += audit_observational_summary(bridge[field], bridge_bank, dual_library=search_lib)
                    if bridge_comparison(bridge['candidate_obs'],bridge['reference_obs']) != bridge:
                        raise ValueError('bridge comparison mismatch')
                    expected_acc = expected_acc and bridge['passed']
                if expected_acc and c_delta.kind == 'joint' and real_mode:
                    expected_acc,n=audit_real(entry,cand_pol,c_delta);checks+=n
                elif expected_acc and c_delta.kind == 'joint':
                    re_so = evaluate_second_order_gain(
                        cand_pol, inc_pol, changed_slots=c_delta.changed_slots, dual_library=search_lib,
                        library_candidates=get_audit_library_candidates() if 3 in c_delta.changed_slots else (),
                        raw_conflicts=raw_pool, use_occam_gate=use_occam_gate, meta_assay_observer=mq_obs,
                    )
                    if batch_info is not None and entry.get('second_order_assay') != re_so.record():
                        raise ValueError('Batch joint assay metrics mismatch')
                    if re_so.regressed_slots:
                        expected_acc = False
                if bool(entry['accepted']) != expected_acc:
                    raise ValueError(f'Tampered candidate acceptance in MetaSearch: {entry["accepted"]} != {expected_acc}')
                checks += 1
            elif bool(entry['accepted']):
                raise ValueError('Candidate rejected on development cannot be accepted overall')
        if (entry.get('selected', False) if batch_info is not None else entry['accepted']):
            if not entry['accepted']:
                raise ValueError('Selected candidate did not pass gate')
            any_entry_accepted = True
            if not are_policies_equivalent(cand_pol, prom_pol, arena=audit_arena):
                raise ValueError('Accepted candidate in log does not match promoted policy')
    diag = rec.get('search_stats', {}).get('candidate_diagnostics')
    if diag is not None:
        stats = rec['search_stats']
        events = diag['closed_events']
        decisions = diag['filter_decisions']
        dispositions = diag['dispositions']
        if diag['schema'] != 'rsi_r_2.1.candidates.v1':
            raise ValueError('Unknown candidate diagnostics schema')
        for e in events + decisions + dispositions:
            body = tuples(e['body'])
            if e['nodes'] != ast_nodes(body) or e['depth'] != ast_depth(body):
                raise ValueError('Candidate diagnostic AST mismatch')
            checks += 1
        for stage, n in [('scanned', stats['scanned']), ('filter_rejected', stats['filtered']),
                         ('returned', stats['completed'])]:
            if sum(e['stage'] == stage for e in events) != n:
                raise ValueError('Candidate diagnostic search counter mismatch')
        scanned_bodies = [tuples(e['body']) for e in events if e['stage'] == 'scanned']
        if scanned_bodies != [tuples(e['body']) for e in decisions]:
            raise ValueError('Candidate diagnostic filter order mismatch')
        if freeze_meta and any(e['passed'] and Policy.from_body(e['body'],extra_ops=search_lib.meta_extra_ops).meta_components!=inc_pol.meta_components for e in decisions):
            raise ValueError('frozen_meta filter passed a changed mechanism')
        if sum(not e['passed'] for e in decisions) != stats['filtered']:
            raise ValueError('Candidate diagnostic filter count mismatch')
        if [tuples(e['body']) for e in dispositions] != [tuples(e['body']) for e in events if e['stage'] == 'returned']:
            raise ValueError('Candidate diagnostic returned order mismatch')
        log = {tuples(e['policy']['body']): e for e in rec['evaluated_candidates'] if e.get('acceptance_route')!='escape'}
        for d in dispositions:
            entry = log.get(tuples(d['body']))
            if d['evaluated'] != (entry is not None) or d['accepted'] != bool(entry and entry['accepted']):
                raise ValueError('Candidate diagnostic disposition mismatch')
            if entry is not None and d['reason'] != entry['reason']:
                raise ValueError('Candidate diagnostic verdict mismatch')
        if set(log) != {tuples(e['body']) for e in dispositions if e['evaluated']}:
            raise ValueError('Candidate diagnostic evaluation coverage mismatch')
        checks += 6
    if batch_info is not None:
        logs = rec['evaluated_candidates']; disp = rec['search_stats']['candidate_diagnostics']['dispositions']
        actual_plan = []
        diverse_plan = bool(batch_info.get('operator_diversity',False))
        plan_items=[]
        for i,d in enumerate(disp):
            body=tuples(d['body']); delta=classify_policy_delta(Policy.from_body(body, extra_ops=search_lib.meta_extra_ops), inc_pol, arena=audit_arena)
            item=_plan_descriptor(i,body,delta,diverse_plan)
            plan_items.append(item); actual_plan.append(_plan_record(item))
        if batch_info['schema'] != 'rsi_r_2.2.batch.v1' or batch_info['plan'] != actual_plan:
            raise ValueError('Batch candidate plan mismatch')
        expected=evaluation_plan(plan_items,batch_info['cap'],batch_info['prefer_meta'],diverse=diverse_plan)
        bodies=[tuples(d['body']) for d in disp]
        if escape_tel is not None:
            pool=escape_tel['pool'];tried=escape_tel['tried_sigs_before']
            if len(pool)!=escape_tel['pool_unique_count'] or len(set(c['sig'] for c in pool))!=len(pool) or len(pool)>512 or len(tried)!=len(set(tried)) or sum(c['sig'] not in tried for c in pool)!=escape_tel['pool_untried_count']:
                raise ValueError('escape pool count mismatch')
            pool_cids=set(); ordinary_cids={universal_signature(Policy.from_body(b,extra_ops=search_lib.meta_extra_ops),arena=audit_arena) for b in bodies}; archive_cids={universal_signature(p,arena=audit_arena) for p in bound_archive}
            for c in pool:
                body=tuples(c['body']);pol=Policy.from_body(body,extra_ops=search_lib.meta_extra_ops)
                delta=classify_policy_delta(pol,inc_pol,arena=audit_arena)
                sig=universal_signature(pol,arena=audit_arena)
                if sig in pool_cids or sig in ordinary_cids or sig in archive_cids:raise ValueError('escape pool equivalent duplicate')
                pool_cids.add(sig)
                v=c['verdict'];fd=decisions[c['discovery_index']]
                if (delta.kind!='object_only' or pol.meta_components!=inc_pol.meta_components or c['sig']!=repr(body) or c['nodes']!=ast_nodes(body) or list(delta.changed_slots)!=c['changed_slots'] or v['passed'] or v['reason']!='insufficient_resolution' or v['premature_ancestor_deferrals'] or v['resolved_count']!=c['resolved_count'] or fd['reason']!='hindsight_rejected' or tuples(fd['body'])!=body):
                    raise ValueError('escape pool eligibility mismatch')
            escape_selected=select_escape_candidate(pool,tried)
            if escape_selected!=escape_tel['selected_candidate']:raise ValueError('escape pool selection mismatch')
            if escape_selected:
                expected=evaluation_plan(plan_items,batch_info['cap'],batch_info['prefer_meta'],diverse=diverse_plan,escape_candidate=len(disp))
                bodies.append(tuples(escape_selected['body']))
                if escape_tel['plan_position']!=expected.index(len(disp)):raise ValueError('escape slot mismatch')
            if len(logs)>batch_info['cap']:raise ValueError('escape eval cap exceeded')
            esc_logs=[e for e in logs if e.get('acceptance_route')=='escape']
            if len(esc_logs)>1:raise ValueError('duplicate escape evaluation')
            if esc_logs and (escape_selected is None or tuples(esc_logs[0]['policy']['body'])!=tuples(escape_selected['body'])):raise ValueError('escape evaluation identity mismatch')
            if not escape_selected and escape_tel['evaluation_status']!='not_scheduled':raise ValueError('escape schedule status mismatch')
            if esc_logs:
                e=esc_logs[0]; expected_status='completed_accepted' if e['accepted'] else 'completed_rejected'
                if escape_tel['evaluation_status']!=expected_status or escape_tel['stage_reason']!=e['reason'] or escape_tel['u_deltas']!=e['escape_comparison']['u_deltas']:raise ValueError('escape outcome telemetry mismatch')
                measured=e['cand_dev_obs']['resource_cost']['U']+(e['cand_val_obs']['resource_cost']['U'] if e['cand_val_obs'] else 0)+(e['bridge_comparison']['cand_U'] if e.get('bridge_comparison') else 0)
                if measured!=escape_tel['u_spent_escape']:raise ValueError('escape U mismatch')
            elif escape_selected and (not batch_info.get('budget_exhausted') or escape_tel['evaluation_status']!='truncated_u_budget'):raise ValueError('escape truncation mismatch')
            won=bool(esc_logs and esc_logs[0]['selected'])
            after=[] if prom_pol.key!=inc_pol.key else list(tried)+([escape_selected['sig']] if esc_logs and not won else [])
            if after!=escape_tel['tried_sigs_after'] or won!=escape_tel['won_selection']:raise ValueError('escape memory mismatch')
        completed = expected[:len(logs)] if batch_info.get('budget_exhausted') else expected
        if batch_info.get('budget_exhausted') and batch_info.get('completed_indices') != completed:
            raise ValueError('truncated batch indices mismatch')
        if batch_info['planned'] != expected or [bodies[i] for i in completed] != [tuples(e['policy']['body']) for e in logs]:
            raise ValueError('Batch evaluation order mismatch')
        win=select_winner(logs,batch_info['prefer_meta'],object_ranking_mode='three_bank_u' if escape_tel is not None else 'val_legacy',second_order_mode=second_order_mode)
        if batch_info['selected_log_index'] != win or [i for i,e in enumerate(logs) if e['selected']] != ([] if win is None else [win]):
            raise ValueError('Batch winner mismatch')
        selected={tuples(e['policy']['body']) for e in logs if e['selected'] and e.get('acceptance_route')!='escape'}
        if selected != {tuples(d['body']) for d in disp if d['selected']}:
            raise ValueError('Batch disposition winner mismatch')
        checks += len(actual_plan)+4
    if accepted != any_entry_accepted:
        raise ValueError(f'Top-level accepted={accepted} disagrees with candidate log {any_entry_accepted}')
    return checks
