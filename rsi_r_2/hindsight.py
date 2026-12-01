"""Counterfactual trace-conflict extraction, VM curation, fast filter, and audit (Subpoint 4.1).

Provides:
  1. `extract_trace_conflicts` / `extract_bank_conflicts` (4.1.1): reconstructs
     root-to-solution genealogies from observational traces (`consistent` rows,
     zero hidden-label access) and extracts causally verified `(ancestor, detour)`
     pairs projected onto `CONTEXT_FEATURE_BOUNDS['hindsight']`.
  2. `curate_conflicts` (4.1.2): executes `Policy.hindsight` inside the metered `VM`
     under exact `nonneg_rank` semantics (`score < 0` vetoes, `score >= 0` ranks
     and selects top-`k` with deterministic intrinsic tie-breaking), guaranteeing
     100% behavioral invariance across `MetaCEGARObserver`-equivalent policies.
  3. `HindsightFilter` (4.1.2): vectorized two-tier `(tier, priority)` counterfactual
     evaluator backed by `DynamicProbeBank` (`VM`-verified `extra_ops`) and exact
     `QF_LIA` / `BundleQuotientArena` passthrough for pure `hole` and second-order
     (`library`, `hindsight`, `meta_queue`) mutations.
"""
from bisect import bisect_left
from dataclasses import dataclass
import math

from core import clamp_features, tuples, validate_feature_vector
from qf_lia import check_slot_equivalence
from probe_bank import DynamicProbeBank
from policy import Policy, Scheduler
from stitch import DualLibrary, EMPTY_LIBRARY, audit_dual_library
from tasks import observational_projection


def _priority_gap_int(ancestor_prio, detour_prio):
    """Compute non-negative integer priority inversion margin scaled to `0..10000`."""
    if type(ancestor_prio) is int and type(detour_prio) is int:
        raw_gap = ancestor_prio - detour_prio
    else:
        raw_gap = round(1000.0 * (float(ancestor_prio) - float(detour_prio)))
    return min(10000, max(0, int(raw_gap)))


def build_conflict_features(
    ancestor_feats,
    detour_feats,
    *,
    ancestor_enq_pop,
    ancestor_pop_step,
    solution_pop_step,
    ancestor_tier,
    detour_tier,
    ancestor_priority,
    detour_priority,
    steps_to_goal,
):
    """Project `(ancestor, detour)` search states onto `CONTEXT_FEATURE_BOUNDS['hindsight']`."""
    a_f = validate_feature_vector(tuple(ancestor_feats), context='search')
    d_f = validate_feature_vector(tuple(detour_feats), context='search')

    delay_steps = max(1, int(ancestor_pop_step) - int(ancestor_enq_pop))
    denom_steps = max(1, int(solution_pop_step))
    norm_delay = round(1000.0 * delay_steps / denom_steps)

    tier_inverted = 1 if int(detour_tier) < int(ancestor_tier) else 0
    prio_gap = _priority_gap_int(ancestor_priority, detour_priority)
    inv_margin = min(10000, prio_gap + (1000 if tier_inverted else 0))

    matched_adv = max(0, a_f[8] - d_f[8])
    undecided_excess = max(0, d_f[7] - a_f[7])
    residual_excess = max(0, d_f[9] - a_f[9])
    size_saving = d_f[2] - a_f[2]
    net_gain = (a_f[8] - d_f[8]) + (d_f[9] - a_f[9]) + 100 * size_saving
    ready_adv = max(0, a_f[11] - d_f[11])

    raw = (
        norm_delay,
        inv_margin,
        d_f[2],
        d_f[3],
        d_f[4],
        min(64, max(0, int(steps_to_goal))),
        d_f[6] + (1000 if tier_inverted else 0),
        undecided_excess,
        matched_adv,
        residual_excess,
        net_gain,
        ready_adv,
    )
    clamped = clamp_features(raw, context='hindsight')
    return validate_feature_vector(clamped, context='hindsight')


@dataclass(frozen=True)
class TraceConflict:
    """Verified counterfactual conflict `(ancestor, detour)` from an observational trace."""
    task_id: str
    ancestor_id: int
    detour_id: int
    ancestor_enq_pop: int
    detour_pop_step: int
    ancestor_pop_step: int
    solution_pop_step: int
    ancestor_tier: int
    detour_tier: int
    ancestor_priority: object
    detour_priority: object
    ancestor_features: tuple
    detour_features: tuple
    conflict_features: tuple

    @property
    def kind(self):
        if self.detour_tier < self.ancestor_tier:
            return 'tier_inversion'
        if self.detour_priority == self.ancestor_priority:
            return 'priority_tie'
        return 'priority_inversion'

    @property
    def ancestor_delay(self):
        return self.ancestor_pop_step - self.ancestor_enq_pop

    @property
    def signature(self):
        return (
            self.ancestor_features,
            self.detour_features,
            self.ancestor_tier,
            self.detour_tier,
        )

    def record(self):
        return dict(
            task_id=self.task_id,
            ancestor_id=self.ancestor_id,
            detour_id=self.detour_id,
            ancestor_enq_pop=self.ancestor_enq_pop,
            detour_pop_step=self.detour_pop_step,
            ancestor_pop_step=self.ancestor_pop_step,
            solution_pop_step=self.solution_pop_step,
            ancestor_tier=self.ancestor_tier,
            detour_tier=self.detour_tier,
            ancestor_priority=self.ancestor_priority,
            detour_priority=self.detour_priority,
            kind=self.kind,
            ancestor_features=list(self.ancestor_features),
            detour_features=list(self.detour_features),
            conflict_features=list(self.conflict_features),
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        a_feats = validate_feature_vector(tuple(rec['ancestor_features']), context='search')
        d_feats = validate_feature_vector(tuple(rec['detour_features']), context='search')
        c_feats = validate_feature_vector(tuple(rec['conflict_features']), context='hindsight')
        return cls(
            task_id=str(rec['task_id']),
            ancestor_id=int(rec['ancestor_id']),
            detour_id=int(rec['detour_id']),
            ancestor_enq_pop=int(rec['ancestor_enq_pop']),
            detour_pop_step=int(rec['detour_pop_step']),
            ancestor_pop_step=int(rec['ancestor_pop_step']),
            solution_pop_step=int(rec['solution_pop_step']),
            ancestor_tier=int(rec['ancestor_tier']),
            detour_tier=int(rec['detour_tier']),
            ancestor_priority=rec['ancestor_priority'],
            detour_priority=rec['detour_priority'],
            ancestor_features=a_feats,
            detour_features=d_feats,
            conflict_features=c_feats,
        )


def _normalize_trace_node(raw_key, entry):
    if not isinstance(entry, (list, tuple)) or len(entry) != 10:
        raise ValueError(f'Invalid trace node entry for key {raw_key!r}')
    nid = int(entry[0])
    if nid != int(raw_key):
        raise ValueError(f'Trace node key {raw_key!r} mismatches node_id {nid}')
    pid = None if entry[1] is None else int(entry[1])
    enq_pop = int(entry[2])
    pop_step = None if entry[3] is None else int(entry[3])
    prio = entry[4]
    if not math.isfinite(prio):
        raise ValueError(f'Non-finite trace priority on node {nid}')
    if entry[7] is None:
        raise ValueError(f'Trace node {nid} missing 12-feature vector')
    feats = validate_feature_vector(tuple(entry[7]), context='search')
    tier = int(entry[9])
    if tier not in (0, 1):
        raise ValueError(f'Invalid queue tier {tier} on trace node {nid}')
    return (nid, pid, enq_pop, pop_step, prio, feats, tier)


def extract_solution_genealogy(trace):
    """Reconstruct root-to-solution node chain `(g_0, ..., g_k)` and verify partition continuity."""
    if not isinstance(trace, dict):
        raise ValueError('Trace must be a dictionary')
    raw_nodes = trace.get('nodes')
    raw_popped = trace.get('popped_order')
    if not isinstance(raw_nodes, dict) or raw_popped is None:
        raise ValueError('Trace missing nodes or popped_order')

    sol_raw = trace.get('solution_node_id')
    if sol_raw is None:
        return (), {}, ()

    nodes = {int(k): _normalize_trace_node(k, v) for k, v in raw_nodes.items()}
    popped_order = tuple(int(nid) for nid in raw_popped)
    sol_id = int(sol_raw)
    if sol_id not in nodes:
        raise ValueError(f'solution_node_id {sol_id} missing from trace nodes')

    chain = []
    seen = set()
    cur = sol_id
    while cur is not None:
        if cur in seen:
            raise ValueError('Cycle detected in trace solution genealogy')
        seen.add(cur)
        if cur not in nodes:
            raise ValueError(f'Missing parent node {cur} in trace genealogy')
        node = nodes[cur]
        if node[3] is None:
            raise ValueError(f'Genealogy ancestor {cur} was never popped')
        if node[2] >= node[3]:
            raise ValueError(f'Genealogy ancestor {cur} has enq_pop={node[2]} >= pop_step={node[3]}')
        chain.append(node)
        cur = node[1]

    chain.reverse()
    if chain[0][2] != 0:
        raise ValueError(f'Root ancestor {chain[0][0]} must have enq_pop == 0, got {chain[0][2]}')
    for idx in range(1, len(chain)):
        if chain[idx][2] != chain[idx - 1][3]:
            raise ValueError(
                f'Discontinuous genealogy: node {chain[idx][0]} enqueued at {chain[idx][2]} '
                f'!= parent pop_step {chain[idx - 1][3]}'
            )

    return tuple(chain), nodes, popped_order


def extract_trace_conflicts(
    trace,
    *,
    task_id='unknown',
    max_per_trace=None,
    deduplicate=False,
):
    """Extract causally verified `(ancestor, detour)` conflicts from a single search `trace`."""
    chain, nodes, popped_order = extract_solution_genealogy(trace)
    if not chain:
        return ()

    sol_pop = chain[-1][3]
    genealogy_ids = {n[0] for n in chain}
    pop_ends = [n[3] for n in chain]
    chain_len = len(chain)

    raw_conflicts = []
    seen_sigs = set()

    for step_idx, nid in enumerate(popped_order, 1):
        if nid not in nodes:
            raise ValueError(f'popped_order references unknown node {nid}')
        d_node = nodes[nid]
        if d_node[3] != step_idx:
            raise ValueError(
                f'Node {nid} pop_step={d_node[3]} disagrees with popped_order step {step_idx}'
            )
        if step_idx > sol_pop:
            break
        if nid in genealogy_ids:
            continue

        anc_idx = bisect_left(pop_ends, step_idx)
        if anc_idx >= chain_len:
            raise ValueError(f'Detour {nid} at step {step_idx} exceeded solution pop {sol_pop}')
        g_node = chain[anc_idx]
        g_id, _g_pid, g_enq, g_pop, g_prio, g_feats, g_tier = g_node
        d_id, _d_pid, d_enq, d_pop, d_prio, d_feats, d_tier = d_node

        if not (g_enq < d_pop < g_pop):
            raise ValueError(
                f'Residency window violated: g_enq={g_enq}, d_pop={d_pop}, g_pop={g_pop}'
            )
        if d_enq >= d_pop:
            raise ValueError(f'Detour {d_id} popped at {d_pop} before/at enqueue {d_enq}')
        if (d_tier, d_prio) > (g_tier, g_prio):
            raise ValueError(
                f'Two-tier heap precedence violated: detour {d_id} {(d_tier, d_prio)} '
                f'popped ahead of live ancestor {g_id} {(g_tier, g_prio)}'
            )

        steps_to_goal = max(0, chain_len - 1 - anc_idx)
        c_feats = build_conflict_features(
            g_feats,
            d_feats,
            ancestor_enq_pop=g_enq,
            ancestor_pop_step=g_pop,
            solution_pop_step=sol_pop,
            ancestor_tier=g_tier,
            detour_tier=d_tier,
            ancestor_priority=g_prio,
            detour_priority=d_prio,
            steps_to_goal=steps_to_goal,
        )
        conflict = TraceConflict(
            task_id=str(task_id),
            ancestor_id=g_id,
            detour_id=d_id,
            ancestor_enq_pop=g_enq,
            detour_pop_step=d_pop,
            ancestor_pop_step=g_pop,
            solution_pop_step=sol_pop,
            ancestor_tier=g_tier,
            detour_tier=d_tier,
            ancestor_priority=g_prio,
            detour_priority=d_prio,
            ancestor_features=g_feats,
            detour_features=d_feats,
            conflict_features=c_feats,
        )
        if deduplicate:
            sig = conflict.signature
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
        raw_conflicts.append((anc_idx, conflict))

    if max_per_trace is None or len(raw_conflicts) <= int(max_per_trace):
        return tuple(c for _, c in raw_conflicts)

    cap = max(0, int(max_per_trace))
    if cap == 0:
        return ()

    by_anc = {}
    for anc_idx, conf in raw_conflicts:
        by_anc.setdefault(anc_idx, []).append(conf)
    for bucket in by_anc.values():
        bucket.sort(
            key=lambda c: (c.conflict_features[10], c.ancestor_delay, -c.detour_pop_step),
            reverse=True,
        )

    ordered_ancs = sorted(by_anc)
    cursors = {a: 0 for a in ordered_ancs}
    selected = []
    while len(selected) < cap:
        progressed = False
        for a in ordered_ancs:
            if len(selected) >= cap:
                break
            b_list = by_anc[a]
            if cursors[a] < len(b_list):
                selected.append(b_list[cursors[a]])
                cursors[a] += 1
                progressed = True
        if not progressed:
            break

    selected.sort(key=lambda c: c.detour_pop_step)
    return tuple(selected)


def extract_bank_conflicts(
    evaluation_summary,
    *,
    max_per_task=24,
    max_total=128,
    deduplicate=True,
):
    """Extract leak-free counterfactual conflicts across an `evaluate(..., record_traces=True)` summary."""
    obs_summary = observational_projection(evaluation_summary)
    traces = obs_summary.get('traces')
    if not isinstance(traces, dict):
        raise ValueError(
            'extract_bank_conflicts requires evaluation_summary with record_traces=True'
        )

    rows = obs_summary.get('rows', ())
    all_conflicts = []
    seen_global = set()
    consistent_traced = 0
    raw_extracted = 0
    tier_inversions = 0
    priority_ties = 0
    priority_inversions = 0

    for row in rows:
        tid = str(row['id'])
        if tid not in traces:
            raise ValueError(f'Missing trace for task {tid!r} in evaluation_summary')
        if not row.get('consistent'):
            continue
        consistent_traced += 1
        per_task = extract_trace_conflicts(
            traces[tid],
            task_id=tid,
            max_per_trace=max_per_task,
            deduplicate=deduplicate,
        )
        raw_extracted += len(per_task)
        for conf in per_task:
            if deduplicate:
                if conf.signature in seen_global:
                    continue
                seen_global.add(conf.signature)
            all_conflicts.append(conf)
            if conf.kind == 'tier_inversion':
                tier_inversions += 1
            elif conf.kind == 'priority_tie':
                priority_ties += 1
            else:
                priority_inversions += 1
            if max_total is not None and len(all_conflicts) >= int(max_total):
                break
        if max_total is not None and len(all_conflicts) >= int(max_total):
            break

    stats = dict(
        total_tasks=len(rows),
        consistent_traced=consistent_traced,
        raw_extracted=raw_extracted,
        retained=len(all_conflicts),
        tier_inversions=tier_inversions,
        priority_inversions=priority_inversions,
        priority_ties=priority_ties,
    )
    return tuple(all_conflicts), stats


# ---------------------------------------------------------------------------
# Subpoint 4.1.2: VM-Governed Conflict Curation & Fast Counterfactual Filter
# ---------------------------------------------------------------------------

def curate_conflicts(
    policy,
    conflicts,
    *,
    max_keep=32,
    dual_library=EMPTY_LIBRARY,
    scheduler=None,
):
    """Execute `policy.hindsight` inside the metered `VM` to curate `(ancestor, detour)` conflicts.

    Strictly aligned with `MetaCEGARObserver`'s `('hindsight', 'nonneg_rank', 'hindsight')`
    contract:
      - `score < 0`  -> VETOED (`eligible = False`, `selected = False`).
      - `score >= 0` -> ELIGIBLE (`eligible = True`), ranked by `score` descending with
        score-independent intrinsic tie-breaking `(conflict_gain, ancestor_delay, -index)`
        so ANY two universally `nonneg_rank`-equivalent `hindsight` ASTs (e.g. `0` and `1`)
        select the exact same conflict tuple in the exact same order.
    """
    norm_conflicts = tuple(TraceConflict.from_record(c) for c in conflicts)
    cap = max(0, int(max_keep))

    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    if scheduler is None:
        bound_policy = lib.bind_policy(policy, compress=False)
        sched = Scheduler(bound_policy, domain='meta')
    else:
        sched = scheduler

    calls_before = sched.hindsight_calls
    decisions = []
    eligible = []

    for idx, conf in enumerate(norm_conflicts):
        score = sched.score_conflict(conf)
        is_elig = bool(score >= 0)
        decisions.append(dict(
            index=idx,
            task_id=conf.task_id,
            ancestor_id=conf.ancestor_id,
            detour_id=conf.detour_id,
            kind=conf.kind,
            score=score,
            eligible=is_elig,
            selected=False,
        ))
        if is_elig:
            eligible.append((
                score,
                conf.conflict_features[10],  # intrinsic net counterfactual `gain`
                conf.ancestor_delay,
                -idx,
                idx,
                conf,
            ))

    eligible.sort(reverse=True)
    curated = []
    for _sc, _gain, _delay, _neg_idx, orig_idx, conf in eligible[:cap]:
        curated.append(conf)
        decisions[orig_idx]['selected'] = True

    report = dict(
        total_input=len(norm_conflicts),
        eligible_count=len(eligible),
        vetoed_count=len(norm_conflicts) - len(eligible),
        selected_count=len(curated),
        max_keep=cap,
        vm_hindsight_calls=sched.hindsight_calls - calls_before,
        decisions=decisions,
    )
    return tuple(curated), report


@dataclass(frozen=True)
class HindsightVerdict:
    """Exact two-tier counterfactual resolution outcome for one candidate policy."""
    passed: bool
    reason: str
    total_conflicts: int
    resolved_count: int
    tier_resolved: int
    priority_resolved: int
    tied_count: int
    unresolved_count: int
    premature_ancestor_deferrals: int
    required_resolved: int
    queue_or_prune_changed: bool

    @property
    def resolve_rate(self):
        return (self.resolved_count / self.total_conflicts) if self.total_conflicts > 0 else 1.0

    def record(self):
        return dict(
            passed=self.passed,
            reason=self.reason,
            total_conflicts=self.total_conflicts,
            resolved_count=self.resolved_count,
            tier_resolved=self.tier_resolved,
            priority_resolved=self.priority_resolved,
            tied_count=self.tied_count,
            unresolved_count=self.unresolved_count,
            premature_ancestor_deferrals=self.premature_ancestor_deferrals,
            required_resolved=self.required_resolved,
            queue_or_prune_changed=self.queue_or_prune_changed,
            resolve_rate=self.resolve_rate,
        )


class HindsightFilter:
    """Fast vectorized counterfactual filter for `policy_bundle` meta-search.

    Invariants:
      1. Evaluates `queue` (`rank@search`) and `prune` (`bool_pos@search`) across all
         curated `(ancestor, detour)` pairs using a deduplicated `DynamicProbeBank`
         (with subtree memoization and `VM`-verified `extra_ops`).
      2. A conflict `(g, d)` is resolved iff `(tier_g, prio_g) < (tier_d, prio_d)`
         under `best_first`'s two-tier queue semantics — a predicate that is 100%
         invariant across `MetaCEGARObserver` equivalence classes!
      3. When `incumbent` is provided and `allow_unchanged_queue_prune=True`,
         candidates whose `(queue, prune)` slots are universally equivalent to
         `incumbent` (i.e. pure `hole`, `library`, `hindsight`, or `meta_queue`
         mutations) pass through cleanly (`passthrough_non_queue_prune`) so
         second-order self-improvement is never blocked by object-level conflicts.
    """

    def __init__(
        self,
        conflicts,
        *,
        extra_ops=(),
        incumbent=None,
        arena=None,
        min_resolve_ratio=0.25,
        min_resolved=1,
        max_premature_deferrals=None,
        allow_unchanged_queue_prune=True,
    ):
        if not (0.0 <= float(min_resolve_ratio) <= 1.0):
            raise ValueError('min_resolve_ratio must lie in [0.0, 1.0]')
        self.conflicts = tuple(TraceConflict.from_record(c) for c in conflicts)
        self.extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        self.arena = arena
        self.min_resolve_ratio = float(min_resolve_ratio)
        self.min_resolved = max(0, int(min_resolved))
        self.max_premature_deferrals = (
            None if max_premature_deferrals is None else max(0, int(max_premature_deferrals))
        )
        self.allow_unchanged_queue_prune = bool(allow_unchanged_queue_prune)

        if incumbent is not None:
            self.incumbent = incumbent.with_extra_ops(self.extra_ops)
        else:
            self.incumbent = None

        if self.conflicts:
            req_from_ratio = (
                int(math.ceil(self.min_resolve_ratio * len(self.conflicts)))
                if self.min_resolve_ratio > 0.0 else 0
            )
            self.required_resolved = min(
                len(self.conflicts), max(self.min_resolved, req_from_ratio)
            )
            probe_index = {}
            unique_probes = []
            anc_indices = []
            det_indices = []
            anc_refuted = []
            det_refuted = []
            for c in self.conflicts:
                ai = probe_index.get(c.ancestor_features)
                if ai is None:
                    ai = len(unique_probes)
                    probe_index[c.ancestor_features] = ai
                    unique_probes.append(c.ancestor_features)
                di = probe_index.get(c.detour_features)
                if di is None:
                    di = len(unique_probes)
                    probe_index[c.detour_features] = di
                    unique_probes.append(c.detour_features)
                anc_indices.append(ai)
                det_indices.append(di)
                anc_refuted.append(c.ancestor_features[6])
                det_refuted.append(c.detour_features[6])

            self._bank = DynamicProbeBank(
                context='search',
                extra_ops=self.extra_ops,
                initial_probes=tuple(unique_probes),
            )
            self._anc_indices = tuple(anc_indices)
            self._det_indices = tuple(det_indices)
            self._anc_refuted = tuple(anc_refuted)
            self._det_refuted = tuple(det_refuted)
        else:
            self.required_resolved = 0
            self._bank = None
            self._anc_indices = ()
            self._det_indices = ()
            self._anc_refuted = ()
            self._det_refuted = ()

        if self.incumbent is not None and self.arena is not None and self.arena.extra_ops == self.extra_ops:
            self._inc_q_cid = self.arena.intern_slot(0, self.incumbent.queue)
            self._inc_p_cid = self.arena.intern_slot(2, self.incumbent.prune)
        else:
            self._inc_q_cid = None
            self._inc_p_cid = None
        self._q_eq_cache = {}
        self._p_eq_cache = {}

        # Telemetry
        self.evaluations = 0
        self.accepted_count = 0
        self.rejected_count = 0
        self.passthrough_count = 0

    def _is_same_queue_and_prune_as_incumbent(self, queue_ast, prune_ast):
        if self.incumbent is None:
            return False
        if self._inc_q_cid is not None:
            return (
                self.arena.intern_slot(0, queue_ast) == self._inc_q_cid
                and self.arena.intern_slot(2, prune_ast) == self._inc_p_cid
            )
        q_same = self._q_eq_cache.get(queue_ast)
        if q_same is None:
            q_same = check_slot_equivalence(
                'rank', queue_ast, self.incumbent.queue,
                extra_ops=self.extra_ops, context='search',
            ).equivalent
            self._q_eq_cache[queue_ast] = q_same
        if not q_same:
            return False

        p_same = self._p_eq_cache.get(prune_ast)
        if p_same is None:
            p_same = check_slot_equivalence(
                'bool_pos', prune_ast, self.incumbent.prune,
                extra_ops=self.extra_ops, context='search',
            ).equivalent
            self._p_eq_cache[prune_ast] = p_same
        return p_same

    def evaluate_slots(self, queue_ast, prune_ast, *, count_telemetry=True):
        """Evaluate `(queue_ast, prune_ast)` across all curated counterfactual conflicts."""
        queue_ast = tuples(queue_ast)
        prune_ast = tuples(prune_ast)
        total = len(self.conflicts)

        if total == 0:
            verdict = HindsightVerdict(
                passed=True,
                reason='empty_filter',
                total_conflicts=0,
                resolved_count=0,
                tier_resolved=0,
                priority_resolved=0,
                tied_count=0,
                unresolved_count=0,
                premature_ancestor_deferrals=0,
                required_resolved=0,
                queue_or_prune_changed=True,
            )
            if count_telemetry:
                self.evaluations += 1
                self.accepted_count += 1
            return verdict

        q_vec = self._bank.eval_vector(queue_ast)
        p_vec = self._bank.eval_vector(prune_ast)

        resolved = tier_res = prio_res = tied = unresolved = prem_def = 0
        for ai, di, a_ref, d_ref in zip(
            self._anc_indices, self._det_indices, self._anc_refuted, self._det_refuted
        ):
            prio_g = q_vec[ai]
            prio_d = q_vec[di]
            tier_g = (2 if a_ref > 0 else 1) if (p_vec[ai] > 0) else 0
            tier_d = (2 if d_ref > 0 else 1) if (p_vec[di] > 0) else 0

            if tier_g < tier_d:
                resolved += 1
                tier_res += 1
            elif tier_g == tier_d and prio_g < prio_d:
                resolved += 1
                prio_res += 1
            elif tier_g == tier_d and prio_g == prio_d:
                tied += 1
            else:
                unresolved += 1
                if tier_g > tier_d:
                    prem_def += 1

        same_qp = self._is_same_queue_and_prune_as_incumbent(queue_ast, prune_ast)
        qp_changed = not same_qp

        if same_qp and self.allow_unchanged_queue_prune:
            passed = True
            reason = 'passthrough_non_queue_prune'
        elif self.max_premature_deferrals is not None and prem_def > self.max_premature_deferrals:
            passed = False
            reason = 'premature_ancestor_deferral'
        elif resolved >= self.required_resolved:
            passed = True
            reason = 'resolved_threshold_met'
        else:
            passed = False
            reason = 'insufficient_resolution'

        if count_telemetry:
            self.evaluations += 1
            if passed:
                self.accepted_count += 1
                if reason == 'passthrough_non_queue_prune':
                    self.passthrough_count += 1
            else:
                self.rejected_count += 1

        return HindsightVerdict(
            passed=passed,
            reason=reason,
            total_conflicts=total,
            resolved_count=resolved,
            tier_resolved=tier_res,
            priority_resolved=prio_res,
            tied_count=tied,
            unresolved_count=unresolved,
            premature_ancestor_deferrals=prem_def,
            required_resolved=self.required_resolved,
            queue_or_prune_changed=qp_changed,
        )

    def evaluate_policy(self, policy, *, count_telemetry=True):
        """Evaluate a `Policy` object on this `HindsightFilter`."""
        return self.evaluate_slots(
            policy.queue, policy.prune, count_telemetry=count_telemetry
        )

    def __call__(self, term_or_policy, obs=None):
        """Plug-in `candidate_filter(term, obs)` predicate for `search.best_first`."""
        if isinstance(term_or_policy, Policy):
            return self.evaluate_policy(term_or_policy).passed
        if (isinstance(term_or_policy, tuple)
                and len(term_or_policy) >= 5
                and term_or_policy[:2] == ('call', 'policy_bundle')):
            return self.evaluate_slots(term_or_policy[2], term_or_policy[4]).passed
        raise ValueError(f'Expected Policy or policy_bundle AST in HindsightFilter: {term_or_policy!r}')

    def verify_against_vm(self, policy):
        """Cross-check vectorized `evaluate_policy(policy)` bit-for-bit against `Scheduler` in `VM`."""
        bound = policy.with_extra_ops(self.extra_ops)
        fast_v = self.evaluate_policy(bound, count_telemetry=False)
        sched = Scheduler(bound, domain='task')

        vm_res = vm_tier = vm_prio = vm_tied = vm_unres = vm_prem = 0
        for c in self.conflicts:
            pg = sched.priority_features(c.ancestor_features)
            pd = sched.priority_features(c.detour_features)
            wg = sched.should_prune_features(c.ancestor_features)
            wd = sched.should_prune_features(c.detour_features)
            tg = (2 if c.ancestor_features[6] > 0 else 1) if wg else 0
            td = (2 if c.detour_features[6] > 0 else 1) if wd else 0

            if tg < td:
                vm_res += 1
                vm_tier += 1
            elif tg == td and pg < pd:
                vm_res += 1
                vm_prio += 1
            elif tg == td and pg == pd:
                vm_tied += 1
            else:
                vm_unres += 1
                if tg > td:
                    vm_prem += 1

        if (fast_v.resolved_count, fast_v.tier_resolved, fast_v.priority_resolved,
                fast_v.tied_count, fast_v.unresolved_count, fast_v.premature_ancestor_deferrals) != (
                vm_res, vm_tier, vm_prio, vm_tied, vm_unres, vm_prem):
            raise AssertionError(
                f'HindsightFilter diverged from VM Scheduler: fast={fast_v.record()} vs '
                f'vm={(vm_res, vm_tier, vm_prio, vm_tied, vm_unres, vm_prem)}'
            )
        return len(self.conflicts)

    def record(self):
        return dict(
            total_conflicts=len(self.conflicts),
            required_resolved=self.required_resolved,
            min_resolve_ratio=self.min_resolve_ratio,
            min_resolved=self.min_resolved,
            max_premature_deferrals=self.max_premature_deferrals,
            allow_unchanged_queue_prune=self.allow_unchanged_queue_prune,
            evaluations=self.evaluations,
            accepted_count=self.accepted_count,
            rejected_count=self.rejected_count,
            passthrough_count=self.passthrough_count,
        )


# ---------------------------------------------------------------------------
# Subpoint 4.1.3: Tamper-Evident Hindsight Auditor (`audit_hindsight`)
# ---------------------------------------------------------------------------

def audit_hindsight(
    conflicts,
    *,
    evaluation_summary=None,
    curator_policy=None,
    dual_library=EMPTY_LIBRARY,
    library_record=None,
    curation_report=None,
    raw_pool=None,
    filter_verdicts=None,
    filter_config=None,
):
    """Independently audit counterfactual conflict extraction, VM curation, and filter verdicts.

    Guarantees:
      1. Zero-leakage projection (`observational_projection`) before inspecting any
         `evaluation_summary`, ensuring hidden test labels (`solved` / `overfit_count`)
         are physically unreachable during audit.
      2. Recomputes exact trace conflicts per `consistent` task and verifies every
         recorded `TraceConflict` matches an authentic `(ancestor_id, detour_id)`
         pair in the search trace with identical residency window, tier/priority
         precedence, and 12-int `hindsight` feature projection.
      3. Re-executes `curate_conflicts` in `VM` when `curator_policy` and `curation_report`
         are supplied, verifying every score, veto (`< 0`), and `nonneg_rank` selection.
      4. Re-executes `HindsightFilter` AND `verify_against_vm` on every `(policy_or_record,
         verdict_record)` entry in `filter_verdicts`.
    """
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

    norm_conflicts = tuple(TraceConflict.from_record(c) for c in conflicts)

    # 1. Structural & causal invariant check on every TraceConflict
    for c in norm_conflicts:
        if not (0 <= c.ancestor_enq_pop < c.detour_pop_step < c.ancestor_pop_step <= c.solution_pop_step):
            raise ValueError(
                f'Invalid conflict causal window on task {c.task_id!r}: '
                f'({c.ancestor_enq_pop}, {c.detour_pop_step}, {c.ancestor_pop_step}, {c.solution_pop_step})'
            )
        if c.ancestor_tier not in (0, 1) or c.detour_tier not in (0, 1):
            raise ValueError(f'Invalid queue tier in conflict on task {c.task_id!r}')
        if (c.detour_tier, c.detour_priority) > (c.ancestor_tier, c.ancestor_priority):
            raise ValueError(
                f'Conflict on task {c.task_id!r} violates two-tier heap precedence'
            )
        if c.ancestor_features[6] != 0:
            raise ValueError(
                f'Optimal solution ancestor {c.ancestor_id} on task {c.task_id!r} cannot have refuted > 0'
            )
        checks += 1

    # 2. Trace provenance verification against observational `evaluation_summary`
    if evaluation_summary is not None:
        obs_sum = observational_projection(evaluation_summary)
        traces = obs_sum.get('traces')
        if not isinstance(traces, dict):
            raise ValueError('audit_hindsight requires evaluation_summary with recorded traces')
        consistent_ids = {
            str(r['id']) for r in obs_sum.get('rows', ()) if r.get('consistent')
        }
        authentic_by_task = {}
        for c in norm_conflicts:
            if c.task_id not in consistent_ids:
                raise ValueError(
                    f'Conflict references inconsistent or unknown task {c.task_id!r}'
                )
            if c.task_id not in authentic_by_task:
                if c.task_id not in traces:
                    raise ValueError(f'Missing trace for task {c.task_id!r}')
                full_task_confs = extract_trace_conflicts(
                    traces[c.task_id],
                    task_id=c.task_id,
                    max_per_trace=None,
                    deduplicate=False,
                )
                authentic_by_task[c.task_id] = {
                    (tc.ancestor_id, tc.detour_id): tc for tc in full_task_confs
                }
            pair_map = authentic_by_task[c.task_id]
            exact_tc = pair_map.get((c.ancestor_id, c.detour_id))
            if exact_tc is None:
                raise ValueError(
                    f'Fabricated conflict pair ({c.ancestor_id}, {c.detour_id}) not in trace {c.task_id!r}'
                )
            if c.conflict_features != exact_tc.conflict_features:
                raise ValueError(
                    f'Tampered conflict_features on ({c.ancestor_id}, {c.detour_id}) in {c.task_id!r}'
                )
            if c.ancestor_features != exact_tc.ancestor_features or c.detour_features != exact_tc.detour_features:
                raise ValueError(
                    f'Tampered search features on ({c.ancestor_id}, {c.detour_id}) in {c.task_id!r}'
                )
            if (c.ancestor_enq_pop, c.detour_pop_step, c.ancestor_pop_step, c.solution_pop_step) != (
                exact_tc.ancestor_enq_pop, exact_tc.detour_pop_step,
                exact_tc.ancestor_pop_step, exact_tc.solution_pop_step,
            ):
                raise ValueError(f'Tampered pop step timing in conflict on {c.task_id!r}')
            checks += 1

    # 3. Independent VM curation audit
    if curation_report is not None:
        if curator_policy is None:
            raise ValueError('curator_policy is required when auditing curation_report')
        cur_pol = (
            curator_policy if isinstance(curator_policy, Policy)
            else Policy.from_record(curator_policy, fallback_extra_ops=lib.meta_extra_ops)
        )
        pool_to_check = norm_conflicts if raw_pool is None else tuple(
            TraceConflict.from_record(x) for x in raw_pool
        )
        max_keep = int(curation_report.get('max_keep', len(norm_conflicts)))
        re_curated, re_rep = curate_conflicts(
            cur_pol, pool_to_check, max_keep=max_keep, dual_library=lib
        )
        for field in (
            'total_input', 'eligible_count', 'vetoed_count',
            'selected_count', 'max_keep', 'vm_hindsight_calls',
        ):
            if field in curation_report and int(curation_report[field]) != int(re_rep[field]):
                raise ValueError(
                    f'Curation report mismatch on {field}: '
                    f'{curation_report[field]!r} != {re_rep[field]!r}'
                )
        rec_decs = curation_report.get('decisions')
        if rec_decs is not None:
            if len(rec_decs) != len(re_rep['decisions']):
                raise ValueError('Curation decisions length mismatch')
            for got_d, exp_d in zip(rec_decs, re_rep['decisions']):
                for k in ('score', 'eligible', 'selected', 'ancestor_id', 'detour_id'):
                    if k in got_d and got_d[k] != exp_d[k]:
                        raise ValueError(
                            f'Curation decision mismatch on {k}: {got_d[k]!r} != {exp_d[k]!r}'
                        )
                checks += 1
        if raw_pool is not None and norm_conflicts != re_curated:
            raise ValueError('Curated conflict sequence disagrees with VM curation replay')
        checks += 1

    # 4. Counterfactual `HindsightFilter` + `VM` cross-verification
    if filter_verdicts is not None:
        cfg = dict(filter_config or {})
        inc_raw = cfg.pop('incumbent', None)
        if inc_raw is not None and not isinstance(inc_raw, Policy):
            inc_pol = Policy.from_record(inc_raw, fallback_extra_ops=lib.meta_extra_ops)
        else:
            inc_pol = inc_raw

        h_filter = HindsightFilter(
            norm_conflicts,
            extra_ops=lib.meta_extra_ops,
            incumbent=inc_pol,
            **cfg,
        )
        for item_pol, rec_verdict in filter_verdicts:
            cand_pol = (
                item_pol if isinstance(item_pol, Policy)
                else Policy.from_record(item_pol, fallback_extra_ops=lib.meta_extra_ops)
            )
            checks += h_filter.verify_against_vm(cand_pol)
            expected_v = h_filter.evaluate_policy(cand_pol, count_telemetry=False).record()
            got_v = rec_verdict.record() if hasattr(rec_verdict, 'record') else dict(rec_verdict)
            for k in (
                'passed', 'reason', 'total_conflicts', 'resolved_count',
                'tier_resolved', 'priority_resolved', 'tied_count',
                'unresolved_count', 'premature_ancestor_deferrals',
                'required_resolved', 'queue_or_prune_changed',
            ):
                if k in got_v and got_v[k] != expected_v[k]:
                    raise ValueError(
                        f'HindsightVerdict mismatch on {k}: {got_v[k]!r} != {expected_v[k]!r}'
                    )
            checks += 1

    return checks
