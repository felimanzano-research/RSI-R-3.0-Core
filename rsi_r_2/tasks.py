"""Zero-leakage Boolean circuit synthesis, orthogonal evaluation, Occam gate, and audit (Subpoint 3.3).

Integrates:
  - Physical hidden-label stripping via `task_families.solver_view(task)` BEFORE
    invoking `SemanticObserver` or `search.best_first`.
  - Two-tier completeness-preserving pruning (`search.best_first`): learned
    `Policy.prune` expressions safely defer unrefuted states to `deferred_queue`
    while `SemanticObserver` refutations, `AlgebraicLawSet` laws, and admissible
    `PartialDAGSizeModel` bounds perform exact hard pruning.
  - Anytime lexicographic `(dag_gates, compressed_nodes)` Branch-and-Bound under
    `mcsp` and `hybrid` contracts, simultaneously minimizing physical CSE gate
    count and AST size in the active `DualLibrary` vocabulary.
  - Strictly observational Paired Occam Parsimony Gate (`paired_obs_comparison`
    and `improves`): evaluates candidate vs. incumbent policies using ZERO hidden
    test labels, vetoing any myopic heuristic that inflates `dag_gates` on
    mutually consistent tasks (or `compressed_nodes` at equal `dag_gates`).
"""
from resource_meter import mark, difference, current
from dataclasses import dataclass
import heapq
import math
import time

from core import (
    BASE_TASK_GRAMMAR, BASE_TASK_PROGRAM, C, HOLE, N, V,
    ast_nodes, define, holes, is_ground_term, replace, clear_caches,
    tuples, validate_feature_vector,
)
from circuit import (
    CircuitDAG, PartialDAGSizeModel, audit_bank_summary,
    evaluate_circuit_on_task, provable_min_circuit_bounds,
    summarize_task_rows,
)
from task_families import (
    solver_view, uses_mcsp, validate_contract_name,
)
from reachability import SemanticObserver
from search import best_first
from policy import Scheduler
from stitch import DualLibrary, EMPTY_LIBRARY, audit_dual_library
from contextual_memory import select_active_library

DAG_GATE_STRIDE = 4096

# Fields derived from ex-post hidden test rows — stripped by `observational_projection`
_HIDDEN_TRUTH_SUMMARY_KEYS = frozenset((
    'solved',
    'unsolved',
    'overfit_count',
    'solved_rate',
    'solved_dag_gates',
    'solved_dag_nodes',
    'solved_shared_gates',
    'solved_tree_gates',
    'solved_tree_nodes',
    'solved_compressed_nodes',
    'mean_dag_gates_solved',
    'mean_dag_nodes_solved',
    'mean_tree_nodes_solved',
    'solved_expansions',
))


def _library_size_bounds_helper(dual_library):
    """Precompute `PartialDAGSizeModel`, `min_arity`, and `max_op_dag_gates` for `dual_library`."""
    extra_defs = dual_library.task_extra_defs
    dag_model = PartialDAGSizeModel(extra_defs=extra_defs)
    if not dual_library.task_primitives:
        return dag_model, 2, 1

    min_arity = min([2] + [p.arity for p in dual_library.task_primitives])
    max_op_gates = 1
    for p in dual_library.task_primitives:
        call_ast = C(p.name, *(V(f'x{k}') for k in range(p.arity)))
        g = CircuitDAG.from_ast(call_ast, extra_defs=extra_defs).dag_gates
        if g > max_op_gates:
            max_op_gates = g
    return dag_model, min_arity, max_op_gates


def solve_task(
    sv,
    *,
    policy=None,
    scheduler=None,
    dual_library=EMPTY_LIBRARY,
    contract=None,
    max_depth=3,
    budget=1000,
    max_queue=6000,
    anytime_refine_budget=250,
    expose_semantics=True,
    use_quotient=True,
    use_algebra=True,
    prune_certified_refuted=True,
    record_trace=False,
    check=lambda: None,
    _precomputed_bounds=None,
):
    """Synthesize a Boolean circuit strictly from `sv = solver_view(task)` (zero hidden-row access).

    Returns `(best_term_or_None, stats_dict)`.
    """
    if 'expected' in sv:
        raise ValueError('Leakage guard: solve_task must receive solver_view(task), never raw task')

    active_contract = validate_contract_name(
        sv.get('contract', 'hybrid') if contract is None else contract
    )
    mcsp_mode = uses_mcsp(active_contract)
    width = int(sv['width'])
    max_depth = int(max_depth)
    budget = int(budget)

    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    if scheduler is None and policy is not None:
        scheduler = Scheduler(lib.bind_policy(policy, compress=False), domain='task')

    algebra = lib.task_algebra if use_algebra else None
    observer = SemanticObserver.from_solver_view(
        sv,
        operator_codes=lib.operator_codes,
        expose_semantics=expose_semantics,
        use_quotient=use_quotient,
        algebra=algebra,
    )
    goal_observer = (
        observer if expose_semantics else SemanticObserver.from_solver_view(
            sv,
            operator_codes=lib.operator_codes,
            expose_semantics=True,
            use_quotient=False,
            algebra=None,
        )
    )

    program = dict(BASE_TASK_PROGRAM)
    for d_name, d_params, d_body in lib.task_extra_defs:
        define(program, d_name, d_params, ((N,) * len(d_params), N), d_body)
    target_name = '__synth_circuit__'
    define(program, target_name, tuple(f'x{i}' for i in range(width)), ((N,) * width, N), 0)

    grammar = BASE_TASK_GRAMMAR + lib.task_extra_grammar
    weights = lib.task_weights

    if not mcsp_mode:
        def first_hit_goal(term, obs):
            check()
            g_obs = obs if expose_semantics else goal_observer.observe(term)
            return goal_observer.matches_goal(g_obs)

        _, stats = best_first(
            program,
            target_name,
            weights,
            depth=max_depth,
            limit=max(64, budget),
            budget=budget,
            grammar=grammar,
            scheduler=scheduler,
            observer=observer,
            algebra=algebra,
            goal=first_hit_goal,
            check=check,
            max_queue=max_queue,
            prune_certified_refuted=prune_certified_refuted,
            record_trace=record_trace,
        )
        stats['contract'] = active_contract
        return stats['found'], stats

    if _precomputed_bounds is not None:
        dag_model, min_arity, max_op_gates = _precomputed_bounds
    else:
        dag_model, min_arity, max_op_gates = _library_size_bounds_helper(lib)

    lb = provable_min_circuit_bounds(sv['visible_expected'], sv['observed_mask'], width)
    min_g = lb.min_dag_gates
    min_calls = ((min_g + max_op_gates - 1) // max_op_gates) if min_g > 0 else 0
    min_comp_nodes = max(1 + min_calls * min_arity, max(1, lb.essential_vars) + min_calls)
    min_possible_score = DAG_GATE_STRIDE * min_g + min_comp_nodes

    extra_defs = lib.task_extra_defs
    best_state = [None, None, None, None]

    def composite_lb(term):
        g_lb = dag_model.gate_lower_bound(term)
        n_lb = ast_nodes(term)
        return DAG_GATE_STRIDE * g_lb + n_lb

    def current_max_score():
        return None if best_state[1] is None else (best_state[1] - 1)

    def anytime_mcsp_goal(term, obs):
        check()
        g_obs = obs if expose_semantics else goal_observer.observe(term)
        if not goal_observer.matches_goal(g_obs):
            return False
        dag = CircuitDAG.from_ast(term, extra_defs=extra_defs)
        score = DAG_GATE_STRIDE * dag.dag_gates + dag.compressed_nodes
        if best_state[1] is None or score < best_state[1]:
            best_state[0] = term
            best_state[1] = score
            best_state[2] = dag.dag_gates
            best_state[3] = dag.compressed_nodes
            return True if score <= min_possible_score else 'improved'
        return False

    _, stats = best_first(
        program,
        target_name,
        weights,
        depth=max_depth,
        limit=max(256, budget * 2),
        budget=budget,
        grammar=grammar,
        scheduler=scheduler,
        observer=observer,
        algebra=algebra,
        goal=anytime_mcsp_goal,
        check=check,
        max_queue=max_queue,
        size_fn=composite_lb,
        max_size_fn=current_max_score,
        anytime_refine_budget=anytime_refine_budget,
        prune_certified_refuted=prune_certified_refuted,
        record_trace=record_trace,
    )
    stats['found'] = best_state[0]
    stats['best_dag_gates_obs'] = best_state[2]
    stats['best_compressed_nodes_obs'] = best_state[3]
    stats['provable_min_dag_gates'] = min_g
    stats['contract'] = active_contract
    return best_state[0], stats


def evaluate(
    policy,
    bank,
    *,
    dual_library=EMPTY_LIBRARY,
    contract=None,
    max_depth=3,
    budget=1000,
    max_queue=6000,
    anytime_refine_budget=250,
    expose_semantics=True,
    use_quotient=True,
    use_algebra=True,
    prune_certified_refuted=True,
    record_traces=False,
    verify_vm=True,
    check=lambda: None,
    active_limit=None,
    activation_evidence=None,
    activation_probe_names=None,
):
    """Evaluate `policy` + `dual_library` on `bank` with strict zero-leakage and orthogonal metrics."""
    if current() is not None:
        clear_caches()
    cost_mark = mark()
    start_ns = time.process_time_ns()
    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    bound_policy = lib.bind_policy(policy, compress=False) if policy is not None else None
    scheduler = Scheduler(bound_policy, domain='task') if bound_policy is not None else None
    # None preserves historical call order, costs and output schema.
    if active_limit is not None and (type(active_limit) is not int or not 0 <= active_limit <= 2):
        raise ValueError("active_limit must be None or an integer in 0..2")
    if active_limit is None and (activation_evidence is not None or activation_probe_names is not None):
        raise ValueError('activation evidence requires contextual mode')
    precomputed = _library_size_bounds_helper(lib) if active_limit is None else None
    active_records = {} if active_limit is not None else None

    rows = []
    traces = {} if record_traces else None
    inferred_contract = contract

    for task in bank:
        check()
        sv = solver_view(task)
        if inferred_contract is None:
            inferred_contract = sv['contract']

        task_lib = lib
        bounds = precomputed
        if active_limit is not None:
            activation_start = mark()
            task_lib, decisions = select_active_library(lib, bound_policy, sv, limit=active_limit, scheduler=scheduler, evidence=activation_evidence, probe_names=activation_probe_names)
            bounds = _library_size_bounds_helper(task_lib)
            active_records[task["id"]] = dict(task_lib.record(), decisions=decisions, activation_cost=difference(activation_start))
        term, st = solve_task(
            sv,
            scheduler=scheduler,
            dual_library=task_lib,
            contract=inferred_contract,
            max_depth=max_depth,
            budget=budget,
            max_queue=max_queue,
            anytime_refine_budget=anytime_refine_budget,
            expose_semantics=expose_semantics,
            use_quotient=use_quotient,
            use_algebra=use_algebra,
            prune_certified_refuted=prune_certified_refuted,
            record_trace=record_traces,
            check=check,
            _precomputed_bounds=bounds,
        )
        if record_traces and 'trace' in st:
            traces[task['id']] = st.pop('trace')

        eval_row = evaluate_circuit_on_task(
            term, task, extra_defs=task_lib.task_extra_defs, verify_vm=verify_vm
        )
        eval_row['stats'] = st
        rows.append(eval_row)

    active_contract = validate_contract_name(inferred_contract or 'hybrid')
    elapsed_ns = time.process_time_ns() - start_ns
    policy_calls = scheduler.calls if scheduler is not None else 0

    summary = summarize_task_rows(
        rows,
        contract=active_contract,
        cpu_ns=elapsed_ns,
        policy_calls=policy_calls,
    )
    summary.update(
        policy_id=bound_policy.key if bound_policy is not None else None,
        library_task_primitives=[p.name for p in lib.task_primitives],
        library_meta_primitives=[p.name for p in lib.meta_primitives],
        total_algebra_pruned=sum(r['stats']['algebra_pruned'] for r in rows),
        total_refuted_pruned=sum(r['stats']['refuted_pruned'] for r in rows),
        total_policy_pruned=sum(r['stats']['policy_pruned'] for r in rows),
        total_policy_deferred=sum(r['stats']['policy_deferred'] for r in rows),
        total_deferred_reactivated=sum(r['stats']['deferred_reactivated'] for r in rows),
        total_size_pruned=sum(r['stats']['size_pruned'] for r in rows),
        total_equivalent_states=sum(r['stats']['equivalent_states'] for r in rows),
        expose_semantics=expose_semantics,
        use_quotient=use_quotient,
        use_algebra=use_algebra,
    )
    if record_traces:
        summary['traces'] = traces
    if active_records is not None:
        summary["contextual_memory"] = dict(schema="task_activation_v1", active_limit=active_limit, episodes=active_records)
        if activation_evidence is not None:
            summary["contextual_memory"]["evidence"] = activation_evidence
        if activation_probe_names is not None:
            summary["contextual_memory"]["probe_names"] = list(activation_probe_names)
    measured = difference(cost_mark)
    if measured is not None:
        summary['resource_cost'] = measured
    return summary


# ---------------------------------------------------------------------------
# Subpoint 3.3.2: Leak-Free Paired Occam Parsimony Gate (`improves`)
# ---------------------------------------------------------------------------

def observational_projection(summary):
    """Strip all ex-post ground-truth (`solved` / `overfit_count`) fields from `summary`.

    Used by `paired_obs_comparison` and `improves` so policy selection is
    physically incapable of peeking at hidden test rows on `validation` or `development`.
    """
    clean = {
        k: v for k, v in summary.items()
        if k not in _HIDDEN_TRUTH_SUMMARY_KEYS and k != 'rows'
    }
    clean['rows'] = [
        {rk: rv for rk, rv in row.items() if rk != 'solved'}
        for row in summary.get('rows', ())
    ]
    return clean


@dataclass(frozen=True)
class PairedObsComparison:
    """Detailed audit record of a zero-leakage Paired Occam comparison on a shared bank."""
    accepted: bool
    reason: str
    total_tasks: int
    cand_consistent: int
    ref_consistent: int
    gained_ids: tuple
    lost_ids: tuple
    common_ids: tuple
    common_cand_dag_gates: int
    common_ref_dag_gates: int
    delta_common_dag_gates: int
    common_cand_compressed_nodes: int
    common_ref_compressed_nodes: int
    delta_common_compressed_nodes: int
    common_cand_tree_nodes: int
    common_ref_tree_nodes: int
    cand_expansions: int
    ref_expansions: int
    delta_expansions: int
    required_expansion_saving: int

    def record(self):
        return dict(
            accepted=self.accepted,
            reason=self.reason,
            total_tasks=self.total_tasks,
            cand_consistent=self.cand_consistent,
            ref_consistent=self.ref_consistent,
            gained_ids=list(self.gained_ids),
            lost_ids=list(self.lost_ids),
            common_ids=list(self.common_ids),
            common_cand_dag_gates=self.common_cand_dag_gates,
            common_ref_dag_gates=self.common_ref_dag_gates,
            delta_common_dag_gates=self.delta_common_dag_gates,
            common_cand_compressed_nodes=self.common_cand_compressed_nodes,
            common_ref_compressed_nodes=self.common_ref_compressed_nodes,
            delta_common_compressed_nodes=self.delta_common_compressed_nodes,
            common_cand_tree_nodes=self.common_cand_tree_nodes,
            common_ref_tree_nodes=self.common_ref_tree_nodes,
            cand_expansions=self.cand_expansions,
            ref_expansions=self.ref_expansions,
            delta_expansions=self.delta_expansions,
            required_expansion_saving=self.required_expansion_saving,
        )


def bank_u(summary):
    """Require a measured integer U, never silently substitute expansions."""
    u = summary.get('resource_cost', {}).get('U')
    if type(u) is not int or u < 0:
        raise ValueError('measured nonnegative bank U required')
    return u


def bridge_comparison(candidate, reference, *, library=False):
    """Compare only observational metrics; no hidden-row reward."""
    c, r = observational_projection(candidate), observational_projection(reference)
    if sorted(x['id'] for x in c['rows']) != sorted(x['id'] for x in r['rows']):
        raise ValueError('bridge bank IDs differ')
    cu, ru = bank_u(c), bank_u(r)
    cc, rc = c['consistent'], r['consistent']
    ce, re = c['total_expansions'], r['total_expansions']
    passed = cc >= rc and (100*cu <= 105*ru if library else (cc > rc or (cu <= ru and ce <= re)))
    return dict(passed=bool(passed), cand_consistent=cc, ref_consistent=rc,
                cand_U=cu, ref_U=ru, cand_expansions=ce, ref_expansions=re,
                candidate_obs=c, reference_obs=r)


def paired_obs_comparison(candidate, reference, *, min_effort_gain_ratio=0.02, gate_mode="legacy"):
    """Compare `candidate` vs. `reference` evaluation summaries with ZERO hidden-label access.

    Decision Hierarchy (Paired Occam Parsimony Gate):
      1. Coverage non-regression: `cand_consistent < ref_consistent` -> REJECT (`coverage_regression`).
      2. Non-triviality: `cand_consistent == 0` -> REJECT (`zero_coverage`).
      3. Paired physical Occam guard on `common_ids` (tasks consistent in both):
         `delta_common_dag_gates > 0` -> REJECT (`occam_gate_bloat`).
         Prevents depth-seeking / hole-seeking shortcuts from winning expansions or
         inflating partial-table fits by synthesizing larger, overfitted circuits.
      4. Strict observational coverage gain (`cand_consistent > ref_consistent` with
         `delta_common_dag_gates <= 0`) -> ACCEPT (`coverage_gain`).
      5. At equal observational coverage (`cand_consistent == ref_consistent`):
         a) `delta_common_dag_gates < 0` -> ACCEPT (`dag_parsimony_gain`).
         b) `delta_common_compressed_nodes > 0` -> REJECT (`occam_node_bloat`).
         c) `delta_common_compressed_nodes < 0` -> ACCEPT (`ast_compression_gain`).
         d) `(ref_expansions - cand_expansions) >= required_expansion_saving`
            -> ACCEPT (`effort_gain`), else REJECT (`insufficient_gain`).
    """
    if min_effort_gain_ratio < 0.0:
        raise ValueError('min_effort_gain_ratio must be >= 0.0')

    cand_obs = observational_projection(candidate)
    ref_obs = observational_projection(reference)

    cand_rows = cand_obs['rows']
    ref_rows = ref_obs['rows']
    if len(cand_rows) != len(ref_rows):
        raise ValueError(
            f'Paired comparison requires equal bank size, got {len(cand_rows)} vs {len(ref_rows)}'
        )

    ref_by_id = {r['id']: r for r in ref_rows}
    if len(ref_by_id) != len(ref_rows) or any(r['id'] not in ref_by_id for r in cand_rows):
        raise ValueError('Paired comparison requires matching, unique task IDs across candidate and reference')

    gained_ids = []
    lost_ids = []
    common_ids = []
    c_gates = r_gates = 0
    c_comp = r_comp = 0
    c_tree = r_tree = 0

    for rc in cand_rows:
        tid = rc['id']
        rr = ref_by_id[tid]
        cc = bool(rc['consistent'])
        rc_flag = bool(rr['consistent'])
        if cc and rc_flag:
            common_ids.append(tid)
            c_gates += int(rc['dag_gates'])
            r_gates += int(rr['dag_gates'])
            c_comp += int(rc['compressed_nodes'])
            r_comp += int(rr['compressed_nodes'])
            c_tree += int(rc['tree_nodes'])
            r_tree += int(rr['tree_nodes'])
        elif cc and not rc_flag:
            gained_ids.append(tid)
        elif rc_flag and not cc:
            lost_ids.append(tid)

    cand_consistent = len(common_ids) + len(gained_ids)
    ref_consistent = len(common_ids) + len(lost_ids)
    if cand_consistent != int(cand_obs['consistent']) or ref_consistent != int(ref_obs['consistent']):
        raise ValueError('Summary consistent count disagrees with row-level consistent flags')

    delta_gates = c_gates - r_gates
    delta_comp = c_comp - r_comp
    cand_exp = int(cand_obs['total_expansions'])
    ref_exp = int(ref_obs['total_expansions'])
    delta_exp = cand_exp - ref_exp
    req_saving = (
        max(1, int(math.ceil(min_effort_gain_ratio * ref_exp)))
        if min_effort_gain_ratio > 0.0 else 1
    )

    if cand_consistent < ref_consistent:
        accepted, reason = False, 'coverage_regression'
    elif cand_consistent == 0:
        accepted, reason = False, 'zero_coverage'
    elif common_ids and delta_gates > 0:
        accepted, reason = False, 'occam_gate_bloat'
    elif cand_consistent > ref_consistent:
        accepted, reason = True, 'coverage_gain'
    elif delta_gates < 0:
        accepted, reason = True, 'dag_parsimony_gain'
    elif delta_comp > 0:
        accepted, reason = False, 'occam_node_bloat'
    elif delta_comp < 0:
        accepted, reason = True, 'ast_compression_gain'
    elif (ref_exp - cand_exp) >= req_saving:
        accepted, reason = True, 'effort_gain'
    else:
        accepted, reason = False, 'insufficient_gain'

    if gate_mode not in ('legacy', 'pareto_u'):
        raise ValueError('unknown gate mode')
    if gate_mode == 'pareto_u':
        cu, ru = bank_u(candidate), bank_u(reference)
        if accepted and reason in ('dag_parsimony_gain', 'ast_compression_gain') and (delta_exp > 0 or cu > ru):
            accepted, reason = False, 'compression_cost_regression'
        elif accepted and reason == 'effort_gain' and (delta_exp > 0 or cu > ru):
            accepted, reason = False, 'effort_cost_regression'

    return PairedObsComparison(
        accepted=accepted,
        reason=reason,
        total_tasks=len(cand_rows),
        cand_consistent=cand_consistent,
        ref_consistent=ref_consistent,
        gained_ids=tuple(gained_ids),
        lost_ids=tuple(lost_ids),
        common_ids=tuple(common_ids),
        common_cand_dag_gates=c_gates,
        common_ref_dag_gates=r_gates,
        delta_common_dag_gates=delta_gates,
        common_cand_compressed_nodes=c_comp,
        common_ref_compressed_nodes=r_comp,
        delta_common_compressed_nodes=delta_comp,
        common_cand_tree_nodes=c_tree,
        common_ref_tree_nodes=r_tree,
        cand_expansions=cand_exp,
        ref_expansions=ref_exp,
        delta_expansions=delta_exp,
        required_expansion_saving=req_saving,
    )


def improves(candidate, reference, *, min_effort_gain_ratio=0.02):
    """Return `True` iff `candidate` passes the leak-free Paired Occam Parsimony Gate over `reference`."""
    return paired_obs_comparison(
        candidate, reference, min_effort_gain_ratio=min_effort_gain_ratio
    ).accepted


# ---------------------------------------------------------------------------
# Subpoint 3.3.3.a: Independent Search-Trace & Bank-Evaluation Auditors
# ---------------------------------------------------------------------------

def _term_at_path(term, path):
    cur = term
    for idx in path:
        if not isinstance(cur, tuple) or type(idx) is not int or not (0 <= idx < len(cur)):
            return None
        cur = cur[idx]
    return cur


def _verify_single_hole_step(parent_term, child_term):
    """Verify `child_term` is derived from `parent_term` by expanding exactly one `HOLE`."""
    parent_holes = holes(parent_term)
    if not parent_holes:
        raise ValueError('Trace parent node is already ground and cannot spawn children')

    changed_holes = []
    for hpath, hty, hdep in parent_holes:
        sub = _term_at_path(child_term, hpath)
        if sub is None:
            raise ValueError('Trace child term lost structural prefix of parent hole')
        if sub != (HOLE, hty, hdep):
            changed_holes.append((hpath, hty, hdep, sub))

    if len(changed_holes) != 1:
        raise ValueError(
            f'Trace step must expand exactly 1 hole, found {len(changed_holes)} modified holes'
        )

    sel_path, _sel_ty, sel_dep, sub_item = changed_holes[0]
    if replace(parent_term, sel_path, sub_item) != child_term:
        raise ValueError('Trace child term mutated non-hole structure outside selected hole')

    sub_holes = holes(sub_item)
    if sub_holes:
        if sel_dep < 1:
            raise ValueError('Depth-0 hole expanded into a partial term with new holes')
        for _sp, _st, srem in sub_holes:
            if srem != sel_dep - 1:
                raise ValueError(
                    f'Expanded child hole remaining depth {srem} != parent hole depth - 1 ({sel_dep - 1})'
                )


def audit_search_trace(trace, *, expected_found_term=None):
    """Independently verify search-tree causality, single-hole derivations, and two-tier heap order.

    Verifies in O(|V| log |V|):
      1. Node schema, 12-int `search`-context feature bounds, finite priorities, and `tier in (0, 1)`.
      2. Exact causal parent-child timing (`child.enq_pop == parent.pop_step`) and
         single-hole syntactic derivation `replace(parent.term, hole_path, item) == child.term`.
      3. Bijection between `popped_order` (`1 .. P`) and `node.pop_step` (`enq_pop < pop_step`).
      4. Universal two-tier min-heap precedence across ALL live frontier nodes at every pop step `t`:
         `(popped.tier, popped.priority) == min_{u live at step t} (u.tier, u.priority)`.
      5. Exact agreement between `solution_node_id`, ground-term closure, root-to-solution
         genealogy continuity, and `expected_found_term` (when provided).
    """
    if not isinstance(trace, dict):
        raise ValueError('Search trace must be a dictionary')
    raw_nodes = trace.get('nodes')
    raw_popped = trace.get('popped_order')
    if not isinstance(raw_nodes, dict) or raw_popped is None:
        raise ValueError('Search trace missing nodes or popped_order')

    popped_order = tuple(int(nid) for nid in raw_popped)
    if len(set(popped_order)) != len(popped_order):
        raise ValueError('Duplicate node_id in trace popped_order')

    norm_nodes = {}
    by_enq = {}
    checks = 0

    for raw_k, entry in raw_nodes.items():
        if not isinstance(entry, (list, tuple)) or len(entry) != 10:
            raise ValueError(f'Invalid trace node entry for key {raw_k!r}')
        nid = int(entry[0])
        if nid != int(raw_k):
            raise ValueError(f'Trace key {raw_k!r} mismatches entry node_id {nid}')
        pid = None if entry[1] is None else int(entry[1])
        enq_pop = int(entry[2])
        pop_step = None if entry[3] is None else int(entry[3])
        prio = entry[4]
        cost = float(entry[5])
        bound = float(entry[6])
        feats = validate_feature_vector(tuple(entry[7]), context='search')
        term = tuples(entry[8])
        tier = int(entry[9])

        if tier not in (0, 1):
            raise ValueError(f'Invalid queue tier {tier} on trace node {nid}')
        if not (math.isfinite(prio) and math.isfinite(cost) and math.isfinite(bound)):
            raise ValueError(f'Non-finite priority/cost/bound on trace node {nid}')
        if cost < -1e-12 or bound < -1e-12:
            raise ValueError(f'Negative cost or bound on trace node {nid}')
        if enq_pop < 0:
            raise ValueError(f'Negative enqueue pop step on trace node {nid}')
        if pop_step is not None and enq_pop >= pop_step:
            raise ValueError(f'Trace node {nid} popped at {pop_step} before/at enqueue {enq_pop}')

        norm_nodes[nid] = (nid, pid, enq_pop, pop_step, prio, cost, bound, feats, term, tier)
        by_enq.setdefault(enq_pop, []).append(nid)
        checks += 1

    # Verify parent-child causality and single-hole syntactic derivation
    for nid, (_id, pid, enq_pop, _pstep, _pr, _c, _b, _f, term, _tr) in norm_nodes.items():
        if pid is None:
            if enq_pop != 0:
                raise ValueError(f'Root trace node {nid} must have enq_pop == 0, got {enq_pop}')
        else:
            if pid not in norm_nodes:
                raise ValueError(f'Trace node {nid} references missing parent {pid}')
            parent = norm_nodes[pid]
            if parent[3] is None or enq_pop != parent[3]:
                raise ValueError(
                    f'Trace node {nid} enqueued at {enq_pop}, but parent {pid} popped at {parent[3]}'
                )
            _verify_single_hole_step(parent[8], term)
        checks += 1

    # Verify exact pop sequence bijection & universal two-tier heap precedence in O(|V| log |V|)
    popped_set = set(popped_order)
    for nid, node in norm_nodes.items():
        if nid not in popped_set and node[3] is not None:
            raise ValueError(f'Trace node {nid} has pop_step={node[3]} but is absent from popped_order')

    max_pop = len(popped_order)
    if any(enq > max_pop for enq in by_enq):
        raise ValueError('Trace node enqueued after final pop step')

    active_heap = []
    popped_so_far = set()
    for step_idx, nid in enumerate(popped_order, 1):
        for new_id in by_enq.get(step_idx - 1, ()):
            n_new = norm_nodes[new_id]
            heapq.heappush(active_heap, (n_new[9], n_new[4], new_id))

        if nid not in norm_nodes:
            raise ValueError(f'popped_order references unknown node {nid}')
        d_node = norm_nodes[nid]
        if d_node[3] != step_idx:
            raise ValueError(
                f'Trace node {nid} recorded pop_step={d_node[3]} != popped_order step {step_idx}'
            )
        if d_node[2] >= step_idx or nid in popped_so_far:
            raise ValueError(f'Trace node {nid} was not live in frontier at pop step {step_idx}')

        while active_heap and active_heap[0][2] in popped_so_far:
            heapq.heappop(active_heap)
        if not active_heap:
            raise ValueError(f'Empty active frontier at pop step {step_idx}')

        min_tier, min_prio, min_id = active_heap[0]
        if (d_node[9], d_node[4]) != (min_tier, min_prio):
            raise ValueError(
                f'Two-tier heap precedence violated at pop {step_idx}: popped node {nid} '
                f'(tier={d_node[9]}, prio={d_node[4]}) while live node {min_id} had '
                f'(tier={min_tier}, prio={min_prio})'
            )
        popped_so_far.add(nid)
        checks += 1

    # Verify solution_node_id & unbroken genealogy chain
    sol_raw = trace.get('solution_node_id')
    sol_id = None if sol_raw is None else int(sol_raw)
    exp_term = None if expected_found_term is None else tuples(expected_found_term)

    if expected_found_term is not None and sol_id is None:
        raise ValueError('Expected found solution term, but trace solution_node_id is None')
    if sol_id is not None:
        if sol_id not in norm_nodes:
            raise ValueError(f'solution_node_id {sol_id} missing from trace nodes')
        sol_node = norm_nodes[sol_id]
        if sol_node[3] is None:
            raise ValueError(f'Solution node {sol_id} was never popped')
        if not is_ground_term(sol_node[8]):
            raise ValueError(f'Solution node {sol_id} is not a closed ground AST')
        if exp_term is not None and sol_node[8] != exp_term:
            raise ValueError('Trace solution node term disagrees with reported row term')

        # Walk root-to-solution chain ensuring acyclic continuity back to a root at pop 0
        seen_anc = set()
        cur_id = sol_id
        while cur_id is not None:
            if cur_id in seen_anc:
                raise ValueError('Cycle detected in solution genealogy chain')
            seen_anc.add(cur_id)
            cur_node = norm_nodes[cur_id]
            cur_id = cur_node[1]
            checks += 1

    return checks


def audit_evaluation(
    summary,
    tasks_or_map,
    *,
    dual_library=None,
    library_record=None,
    reference_summary=None,
    comparison_record=None,
    min_effort_gain_ratio=0.02,
):
    """Comprehensive tamper-evident audit of an `evaluate()` summary, library, traces, and Occam gate."""
    if isinstance(tasks_or_map, dict):
        tasks_by_id = dict(tasks_or_map)
    else:
        tasks_list = list(tasks_or_map)
        tasks_by_id = {t['id']: t for t in tasks_list}
        if len(tasks_by_id) != len(tasks_list):
            raise ValueError('Duplicate task IDs in task bank passed to audit_evaluation')

    rows = summary.get('rows')
    if not isinstance(rows, (list, tuple)):
        raise ValueError('Evaluation summary missing rows list')
    if len(rows) != len(tasks_by_id):
        raise ValueError(
            f'Evaluation row count {len(rows)} != task bank size {len(tasks_by_id)}'
        )
    row_ids = [r['id'] for r in rows]
    if len(set(row_ids)) != len(rows) or set(row_ids) != set(tasks_by_id):
        raise ValueError('Evaluation row IDs do not match task bank IDs 1-to-1')

    checks = 0

    # 1. Verify DualLibrary and universal OperatorAlgebra certificates
    if library_record is not None:
        checks += audit_dual_library(library_record)
        lib = DualLibrary.from_record(library_record)
    elif dual_library is not None:
        lib = dual_library
        if lib.task_primitives or lib.meta_primitives:
            checks += audit_dual_library(lib.record())
    else:
        lib = EMPTY_LIBRARY

    if 'library_task_primitives' in summary:
        expected_tp = [p.name for p in lib.task_primitives]
        if list(summary['library_task_primitives']) != expected_tp:
            raise ValueError(
                f"Summary library_task_primitives {summary['library_task_primitives']} != {expected_tp}"
            )
    if 'library_meta_primitives' in summary:
        expected_mp = [p.name for p in lib.meta_primitives]
        if list(summary['library_meta_primitives']) != expected_mp:
            raise ValueError(
                f"Summary library_meta_primitives {summary['library_meta_primitives']} != {expected_mp}"
            )

    # 2. Verify every circuit row (VM execution, DAG/tree sizes, mask hygiene) & orthogonal totals
    checks += audit_bank_summary(summary, tasks_by_id, extra_defs=lib.task_extra_defs)

    # 3. Verify search effort and two-tier pruning/deferral counter totals
    stat_totals = (
        ('total_expansions', 'expanded'),
        ('total_pops', 'pops'),
        ('total_algebra_pruned', 'algebra_pruned'),
        ('total_refuted_pruned', 'refuted_pruned'),
        ('total_policy_pruned', 'policy_pruned'),
        ('total_policy_deferred', 'policy_deferred'),
        ('total_deferred_reactivated', 'deferred_reactivated'),
        ('total_size_pruned', 'size_pruned'),
        ('total_equivalent_states', 'equivalent_states'),
    )
    for sum_key, st_key in stat_totals:
        if sum_key in summary:
            actual = sum(int(r.get('stats', {}).get(st_key, 0)) for r in rows)
            if int(summary[sum_key]) != actual:
                raise ValueError(
                    f'Summary counter {sum_key}={summary[sum_key]} != row sum {actual}'
                )
            checks += 1

    if 'solved_expansions' in summary:
        actual_sol_exp = sum(
            int(r.get('stats', {}).get('expanded', 0)) for r in rows if r['solved']
        )
        if int(summary['solved_expansions']) != actual_sol_exp:
            raise ValueError(
                f"Summary solved_expansions={summary['solved_expansions']} != {actual_sol_exp}"
            )
        checks += 1

    expose_sem = summary.get('expose_semantics', True)
    for r in rows:
        st = r.get('stats', {})
        if not expose_sem and int(st.get('policy_pruned', 0)) != 0:
            raise ValueError('Hard policy_pruned fired while expose_semantics was False')
        if r['term'] is None and st.get('found') is not None:
            raise ValueError('Row term is None while stats.found is non-None')
        if r['term'] is not None and 'found' in st and tuples(st['found']) != tuples(r['term']):
            raise ValueError('Row term disagrees with stats.found')
        checks += 1

    # 4. Verify search traces if recorded
    traces = summary.get('traces')
    if traces is not None:
        if not isinstance(traces, dict) or set(traces) != set(tasks_by_id):
            raise ValueError('Summary traces keys do not match task bank IDs 1-to-1')
        for r in rows:
            tid = r['id']
            checks += audit_search_trace(traces[tid], expected_found_term=r['term'])
            if int(r['stats']['pops']) != len(traces[tid]['popped_order']):
                raise ValueError(f'Row {tid} stats.pops disagrees with trace popped_order length')
            if int(r['stats']['generated']) != len(traces[tid]['nodes']):
                raise ValueError(f'Row {tid} stats.generated disagrees with trace nodes count')
    else:
        for r in rows:
            st = r.get('stats', {})
            if 'trace' in st and st['trace'] is not None:
                checks += audit_search_trace(st['trace'], expected_found_term=r['term'])

    # 5. Recompute & verify leak-free Paired Occam comparison if reference provided
    if comparison_record is not None and reference_summary is None:
        raise ValueError('reference_summary is required when auditing comparison_record')
    if reference_summary is not None:
        recomp = paired_obs_comparison(
            summary,
            reference_summary,
            min_effort_gain_ratio=min_effort_gain_ratio,
        )
        checks += len(rows)
        if comparison_record is not None:
            comp_dict = (
                comparison_record.record()
                if hasattr(comparison_record, 'record') else dict(comparison_record)
            )
            expected_dict = recomp.record()
            for field, exp_val in expected_dict.items():
                if field in comp_dict:
                    got_val = (
                        list(comp_dict[field])
                        if isinstance(exp_val, list) and isinstance(comp_dict[field], tuple)
                        else comp_dict[field]
                    )
                    if got_val != exp_val:
                        raise ValueError(
                            f'Paired Occam comparison mismatch on {field}: {got_val!r} != {exp_val!r}'
                        )
            checks += 1

    return checks


def audit_observational_summary(
    obs_summary,
    tasks_or_map,
    *,
    dual_library=None,
    library_record=None,
):
    """Zero-leakage audit of an `observational_projection(summary)` block against `solver_view(bank)`."""
    if not isinstance(obs_summary, dict):
        raise ValueError('Observational summary must be a dictionary')
    for bad_key in _HIDDEN_TRUTH_SUMMARY_KEYS:
        if bad_key in obs_summary:
            raise ValueError(f'Hidden ground-truth key {bad_key!r} leaked into observational summary')
    raw_tasks = list(tasks_or_map.values()) if isinstance(tasks_or_map, dict) else list(tasks_or_map)
    sv_by_id = {}
    for t in raw_tasks:
        sv = solver_view(t) if 'expected' in t else dict(t)
        tid = str(sv['id'])
        if tid in sv_by_id:
            raise ValueError(f'Duplicate task ID {tid!r} in bank passed to audit_observational_summary')
        sv_by_id[tid] = sv
    rows = obs_summary.get('rows')
    if not isinstance(rows, (list, tuple)):
        raise ValueError('Observational summary missing rows sequence')
    if len(rows) != len(sv_by_id):
        raise ValueError(f'Observational row count {len(rows)} != bank size {len(sv_by_id)}')
    row_ids = [str(r['id']) for r in rows]
    if len(set(row_ids)) != len(rows) or set(row_ids) != set(sv_by_id):
        raise ValueError('Observational row IDs do not match task bank IDs 1-to-1')
    checks = 0
    if library_record is not None:
        checks += audit_dual_library(library_record)
        lib = DualLibrary.from_record(library_record)
    elif dual_library is not None:
        lib = dual_library
        if lib.task_primitives or lib.meta_primitives:
            checks += audit_dual_library(lib.record())
    else:
        lib = EMPTY_LIBRARY
    extra_defs = lib.task_extra_defs
    cons_cnt = cons_dag_gates = cons_dag_nodes = cons_comp_nodes = 0
    for r in rows:
        if not isinstance(r, dict):
            raise ValueError('Observational row must be a dictionary')
        if 'solved' in r:
            raise ValueError(f"Hidden row solved flag leaked into observational row {r.get('id')!r}")
        tid = str(r['id'])
        sv = sv_by_id[tid]
        width = int(sv['width'])
        full_mask = (1 << (1 << width)) - 1
        obs_mask = full_mask if sv.get('observed_mask') is None else (int(sv['observed_mask']) & full_mask)
        vis = sv['visible_expected']
        term = r.get('term')
        is_cons = bool(r.get('consistent'))
        if term is None:
            if is_cons:
                raise ValueError(f'Observational row {tid!r} claims consistent=True with None term')
            for sz_field in ('dag_gates', 'dag_nodes', 'tree_gates', 'tree_nodes', 'compressed_nodes'):
                if r.get(sz_field) is not None:
                    raise ValueError(f'Unsolved None-term row {tid!r} reported non-null {sz_field}')
            checks += 1
            continue
        dag = CircuitDAG.from_ast(tuples(term), extra_defs=extra_defs)
        dag_table = dag.eval_truth_table(width)
        exp_cons = all(dag_table[idx] == int(vis[idx]) for idx in range(1 << width) if (obs_mask >> idx) & 1)
        if is_cons != exp_cons:
            raise ValueError(f'Observational row {tid!r} consistent={is_cons} != exact {exp_cons}')
        expected_metrics = dict(
            dag_gates=dag.dag_gates, dag_nodes=dag.dag_nodes, shared_gates=dag.shared_gates,
            depth=dag.depth, tree_gates=dag.tree_gates, tree_nodes=dag.tree_nodes,
            compressed_gates=dag.compressed_gates, compressed_nodes=dag.compressed_nodes,
        )
        for m_name, exp_val in expected_metrics.items():
            if m_name in r and int(r[m_name]) != exp_val:
                raise ValueError(f'Observational row {tid!r} {m_name}={r[m_name]} != exact {exp_val}')
        if is_cons:
            cons_cnt += 1
            cons_dag_gates += dag.dag_gates
            cons_dag_nodes += dag.dag_nodes
            cons_comp_nodes += dag.compressed_nodes
        checks += (1 << width)
    for t_key, exp_v in (
        ('total', len(rows)), ('consistent', cons_cnt),
        ('consistent_dag_gates', cons_dag_gates),
        ('consistent_dag_nodes', cons_dag_nodes),
        ('consistent_compressed_nodes', cons_comp_nodes),
    ):
        if t_key in obs_summary and int(obs_summary[t_key]) != exp_v:
            raise ValueError(f'Observational summary {t_key}={obs_summary[t_key]} != exact {exp_v}')
        checks += 1
    for sum_key, st_key in (('total_expansions', 'expanded'), ('total_pops', 'pops')):
        if sum_key in obs_summary and all('stats' in r for r in rows):
            actual = sum(int(r.get('stats', {}).get(st_key, 0)) for r in rows)
            if int(obs_summary[sum_key]) != actual:
                raise ValueError(f'Observational summary {sum_key}={obs_summary[sum_key]} != row sum {actual}')
            checks += 1
    traces = obs_summary.get('traces')
    if traces is not None:
        if not isinstance(traces, dict) or {str(k) for k in traces} != set(sv_by_id):
            raise ValueError('Observational summary traces keys do not match task bank IDs')
        trace_by_str = {str(k): v for k, v in traces.items()}
        for r in rows:
            tid = str(r['id'])
            checks += audit_search_trace(trace_by_str[tid], expected_found_term=r.get('term'))
    return checks


# F_escape: observational-only, independent of legacy admission.
def escape_local_metrics(comp, cand_U, ref_U):
    reason = ('coverage_regression' if comp['cand_consistent'] < comp['ref_consistent'] else
              'zero_coverage' if comp['cand_consistent'] == 0 else
              'lost_ids' if comp['lost_ids'] else
              'occam_gate_bloat' if comp['delta_common_dag_gates'] > 0 else
              'occam_node_bloat' if comp['delta_common_compressed_nodes'] > 0 else 'passed')
    return dict(passed=reason=='passed', reason=reason, lost_ids=list(comp['lost_ids']),
                delta_common_dag_gates=comp['delta_common_dag_gates'],
                delta_common_compressed_nodes=comp['delta_common_compressed_nodes'], cand_U=cand_U, ref_U=ref_U)


def escape_local_check(cand_obs, ref_obs):
    comp = paired_obs_comparison(cand_obs, ref_obs).record()
    return escape_local_metrics(comp, bank_u(cand_obs), bank_u(ref_obs))


def escape_3bank_comparison(dev_cand, dev_ref, val_cand=None, val_ref=None, bridge_cand=None, bridge_ref=None):
    out = dict(passed=False, reason=None, u_deltas={})
    for name,c,r in [('dev',dev_cand,dev_ref),('val',val_cand,val_ref)]:
        if c is None or r is None: raise ValueError('missing required escape bank')
        comp=escape_local_check(c,r);out[name]=comp
        out['u_deltas'][name]=comp['cand_U']-comp['ref_U']
        if not comp['passed']:
            out['reason']='escape_'+name+'_rejected:'+comp['reason'];return out
    b=bridge_comparison(bridge_cand,bridge_ref);out['bridge']=b
    delta=b['cand_U']-b['ref_U'];out['u_deltas']['bridge']=delta
    out['u_deltas']['total']=sum(out['u_deltas'].values())
    reason=('coverage_regression' if b['cand_consistent']<b['ref_consistent'] else
            'no_u_saving' if delta>=0 else 'expansion_regression' if b['cand_expansions']>b['ref_expansions'] else None)
    if reason:out['reason']='escape_bridge_rejected:'+reason
    elif out['u_deltas']['total']>=0:out['reason']='escape_rejected:no_aggregate_u_saving'
    else:out.update(passed=True,reason='escape_accepted:bridge_and_total_u_gain')
    return out


def audit_contextual_evaluation(summary, bank, policy, *, dual_library):
    """Independent episode-level replay of activation plus existing circuit audit.

    This is a preflight auditor for the new optional evaluate mode. It is not yet
    connected to audit_meta_search or audit_campaign. Retained definitions are
    certified separately; visible grammar use is checked in all recorded nodes.
    """
    from contextual_memory import calls
    from core import BASE_OPERATOR_CODES
    import json
    memory = summary.get('contextual_memory')
    if not isinstance(memory, dict) or memory.get('schema') != 'task_activation_v1':
        raise ValueError('missing contextual memory schema')
    bank = tuple(bank)
    episodes = memory['episodes']
    if set(episodes) != {t['id'] for t in bank}:
        raise ValueError('contextual episode IDs mismatch')
    bound = dual_library.bind_policy(policy, compress=False) if policy is not None else None
    if summary['policy_id'] != (bound.key if bound is not None else None):
        raise ValueError('contextual policy ID mismatch')
    checks = audit_evaluation(summary, bank, dual_library=dual_library)
    rows = {r['id']: r for r in summary['rows']}
    for t in bank:
        tid = t['id']
        view, decisions = select_active_library(dual_library, bound, solver_view(t), limit=memory['active_limit'], evidence=memory.get('evidence'), probe_names=memory.get('probe_names'))
        expected = dict(view.record(), decisions=decisions)
        reported = {k:v for k,v in episodes[tid].items() if k != 'activation_cost'}
        if json.dumps(expected, sort_keys=True) != json.dumps(reported, sort_keys=True):
            raise ValueError('contextual selection mismatch')
        visible = set(BASE_OPERATOR_CODES) | set(view.visible_names)
        terms = [rows[tid]['term']]
        if summary.get('traces') is not None:
            terms += [v[8] for v in summary['traces'][tid]['nodes'].values()]
        for term in terms:
            if not calls(term) <= visible:
                raise ValueError('non-visible macro used in search AST')
        cost = episodes[tid].get('activation_cost')
        if cost is not None:
            from resource_meter import KINDS, WEIGHT_KINDS, VERSION
            if cost['version'] != VERSION or any(type(cost[k]) is not int or cost[k] < 0 for k in KINDS):
                raise ValueError('invalid activation resource counters')
            if cost['U'] is not None:
                # Sprint 2 is defined in frozen F0 tariff; arbitrary weights are
                # not accepted as Sprint 2 experimental evidence.
                if cost['U'] != sum(cost[k]*w for k,w in zip(WEIGHT_KINDS,(576,373,635))):
                    raise ValueError('activation tariff mismatch')
        checks += len(terms) + 1
    return checks
