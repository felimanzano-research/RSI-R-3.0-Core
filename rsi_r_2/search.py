"""Completeness-preserving two-tier best-first typed-hole synthesizer (Point 3.1)."""
from resource_meter import charge
import hashlib
import heapq
import itertools
import math
import time
from collections import Counter

from meta_frontier import StratifiedFrontier, SlotFrontier, DiverseFrontier

from core import (
    DEFAULT_WEIGHT, HOLE, StructuralObserver, V,
    candidate_features, hole_paths, replace, resolved, tuples, ast_nodes, ast_depth,
)


def _checked_hole(term, obs, selected):
    if selected is None:
        return obs.pending[0] if obs.pending else None
    if selected in obs.pending:
        return selected
    return obs.pending[0] if obs.pending else None


def best_first(
    program,
    target_name,
    weights=None,
    *,
    depth=3,
    limit=256,
    budget=500,
    raw_limit=None,
    grammar=(),
    extra_leaves=(),
    scheduler=None,
    observer=None,
    algebra=None,
    roots=None,
    goal=None,
    candidate_filter=None,
    check=None,
    max_queue=8000,
    size_fn=None,
    max_size_fn=None,
    anytime_refine_budget=None,
    prune_certified_refuted=True,
    record_trace=False,
    candidate_event=None,
    frontier_diagnostics=False,
    frontier_strategy="original",
    frontier_incumbent=None,
):
    """Completeness-preserving two-tier best-first typed-hole synthesizer."""
    start_ns = time.process_time_ns()
    defn = program[target_name]
    params, (arg_types, output) = defn[1], defn[2]
    depth = int(depth)
    limit = int(limit)
    budget = int(budget)

    weight_map = dict(weights or {})
    obs_engine = observer if observer is not None else StructuralObserver(
        algebra=algebra, use_symmetric_quotient=(algebra is not None)
    )
    certifies_ref = bool(prune_certified_refuted and getattr(obs_engine, 'certifies_refutation', False))

    prods = tuple(grammar)
    param_leaves = tuple((V(p), ty) for p, ty in zip(params, arg_types))
    default_nat_leaves = ((0, 'Nat'), (1, 'Nat')) if output == 'Nat' or 'Nat' in arg_types else ()
    all_leaves = tuple(dict.fromkeys(param_leaves + default_nat_leaves + tuple(extra_leaves)))

    leaves_by_type = {}
    for leaf_val, leaf_ty in all_leaves:
        leaves_by_type.setdefault(leaf_ty, []).append(leaf_val)

    def sym_weight(sym):
        return max(1, int(weight_map.get(sym, DEFAULT_WEIGHT)))

    choice_memo = {}

    z_memo = {}

    def grammar_z(ty):
        if ty not in z_memo:
            lw = sum(sym_weight(lv) for lv in leaves_by_type.get(ty, ()))
            pw = sum(sym_weight(name) for name, _a, _r in resolved(prods, ty))
            z_memo[ty] = lw + pw
        return z_memo[ty]

    def choices(ty, dep):
        dep = int(dep)
        key = (ty, dep)
        if key in choice_memo:
            return choice_memo[key]
        raw = []
        for lv in leaves_by_type.get(ty, ()):
            raw.append((lv, sym_weight(lv), ()))
        if dep >= 1:
            for name, args, _ret in resolved(prods, ty):
                tag = 'partial' if name.startswith('partial:') else 'call'
                sym = name.split(':', 1)[1] if tag == 'partial' else name
                hole_args = tuple((HOLE, a, dep - 1) for a in args)
                item = (tag, sym, *hole_args)
                raw.append((item, sym_weight(name), tuple(args)))
        total_w = grammar_z(ty)
        if total_w <= 0 or not raw:
            res = ()
        else:
            norm_denom = math.log(max(2, total_w))
            res = tuple(
                (item, -math.log(w / total_w) / norm_denom, c_args)
                for item, w, c_args in raw
            )
        choice_memo[key] = res
        return res

    # Exact dynamic-programming PCFG lower bound `lower(ty, max_dep)`
    lb_memo = {}

    def lower(ty, dep):
        dep = int(dep)
        if dep < 0:
            return math.inf
        key = (ty, dep)
        if key in lb_memo:
            return lb_memo[key]
        best = math.inf
        for _item, delta, c_args in choices(ty, dep):
            c = delta + sum(lower(a, dep - 1) for a in c_args)
            if c < best:
                best = c
        lb_memo[key] = best
        return best

    if frontier_strategy not in ("original", "stratified", "stratified_balanced", "stratified_slots", "slots_split", "slots_ops", "slots_quota", "slots_e1"):
        raise ValueError("Unknown frontier strategy")
    stratified = StratifiedFrontier(limit, balanced=frontier_strategy == "stratified_balanced") if frontier_strategy != "original" else None
    if frontier_strategy in ("stratified_slots", "slots_split", "slots_ops", "slots_quota", "slots_e1"):
        if frontier_incumbent is None:
            raise ValueError("slot frontier requires incumbent")
        stratified = (DiverseFrontier(limit, frontier_incumbent, quotas=frontier_strategy in ("slots_quota", "slots_e1"), operators=frontier_strategy in ("slots_ops", "slots_e1"))
                      if frontier_strategy in ("slots_ops", "slots_quota", "slots_e1") else SlotFrontier(limit, frontier_incumbent))
    primary_queue = []
    deferred_queue = []

    def queue_len(tier):
        return stratified.size(tier) if stratified is not None else len(primary_queue if tier == 0 else deferred_queue)

    def queue_entries(tier):
        return stratified.entries(tier) if stratified is not None else (primary_queue if tier == 0 else deferred_queue)
    state_best = {}
    popped_best = {}
    seen = set()
    terms = []
    digest = hashlib.sha256()
    serial = itertools.count()

    generated = 0
    initial_count = 0
    pops = 0
    expanded = 0
    scanned = 0
    filtered = 0
    equivalent = 0
    algebra_pruned = 0
    refuted_pruned = 0
    policy_pruned = 0
    policy_deferred = 0
    deferred_reactivated = 0
    size_pruned = 0
    priority_calls = 0
    hole_calls = 0
    prune_calls = 0
    scheduler_cpu_ns = 0

    found = None
    solution_node_id = None
    best_at_expanded = None
    last_improve_expanded = None
    improvements = 0
    peak = 0

    trace_nodes = {} if record_trace else None
    popped_order = [] if record_trace else None

    # Read-only instrumentation. No new observer/scheduler calls.
    frontier_counts = Counter()
    frontier_samples = {}
    enqueued_at = {}
    residence = {}

    def shape(term):
        def operators(t):
            charge("obs_ops")
            if not isinstance(t, tuple) or not t or t[0] in ('v', 'q', HOLE):
                return 0
            if t[0] in ('call', 'partial'):
                return int(t[1] != 'policy_bundle') + sum(operators(c) for c in t[2:])
            return sum(operators(c) for c in t[1:])
        return operators(term), len(hole_paths(term))

    def frontier_event(term, stage, *, priority=None, semantic_key=None, node_id=None):
        if not frontier_diagnostics:
            return
        ops, holes = shape(term)
        k = (stage, ops, holes)
        frontier_counts[k] += 1
        if k not in frontier_samples:
            frontier_samples[k] = dict(stage=stage, operator_count=ops, remaining_holes=holes,
                ast_nodes=ast_nodes(term), ast_depth=ast_depth(term), body=term,
                priority=priority, semantic_key_repr=None if semantic_key is None else repr(semantic_key),
                node_id=node_id)

    def emit_closed(term, stage, cost=None):
        if candidate_event is not None and not hole_paths(term):
            candidate_event(term, stage, cost)

    def enqueue_inner(term, cost, bound, parent_obs, free_prefixes, parent_id):
        nonlocal generated, algebra_pruned, refuted_pruned, policy_pruned
        nonlocal policy_deferred, size_pruned, equivalent, priority_calls, prune_calls, scheduler_cpu_ns

        charge("obs_ops")
        if queue_len(0) + queue_len(1) >= max_queue:
            return 'queue_limit'

        lb_size = size_fn(term) if size_fn is not None else None
        if max_size_fn is not None and lb_size is not None:
            ub = max_size_fn()
            if ub is not None and lb_size > ub:
                size_pruned += 1
                return 'size_pruned'

        obs = obs_engine.observe(term, parent_obs)
        sz_cmp = lb_size if lb_size is not None else 0
        eff_sz = lb_size if lb_size is not None else obs.size
        key = obs.state_key

        if certifies_ref and obs.refuted > 0 and scheduler is None:
            refuted_pruned += 1
            return 'refuted'

        feats = None
        if scheduler is not None:
            started = time.process_time_ns()
            feats = candidate_features(obs, cost, bound)
            wants_prune = scheduler.should_prune_features(feats)
            prune_calls += 1
            if certifies_ref and obs.refuted > 0:
                scheduler_cpu_ns += time.process_time_ns() - started
                if wants_prune:
                    policy_pruned += 1
                else:
                    refuted_pruned += 1
                return 'refuted'

            tier = 1 if wants_prune else 0
            if key is not None:
                prev_pop = popped_best.get(key)
                if prev_pop is not None and prev_pop <= sz_cmp:
                    scheduler_cpu_ns += time.process_time_ns() - started
                    equivalent += 1
                    return 'equivalent'
                dom_val = (tier, sz_cmp)
                prev_dom = state_best.get(key)
                if prev_dom is not None and prev_dom <= dom_val:
                    scheduler_cpu_ns += time.process_time_ns() - started
                    equivalent += 1
                    return 'equivalent'

            priority = scheduler.priority_features(feats)
            priority_calls += 1
            scheduler_cpu_ns += time.process_time_ns() - started
        else:
            tier = 0
            if key is not None:
                prev_pop = popped_best.get(key)
                if prev_pop is not None and prev_pop <= sz_cmp:
                    equivalent += 1
                    return 'equivalent'
                dom_val = (0, sz_cmp)
                prev_dom = state_best.get(key)
                if prev_dom is not None and prev_dom <= dom_val:
                    equivalent += 1
                    return 'equivalent'
            priority = cost + bound
            if record_trace:
                feats = candidate_features(obs, cost, bound)

        target_q = primary_queue if tier == 0 else deferred_queue
        node_id = next(serial)
        entry = (priority, eff_sz, cost, node_id, term, bound, obs, free_prefixes, lb_size, tier)
        if stratified is not None:
            stratified.push(tier, entry)
        else:
            heapq.heappush(target_q, entry)
        generated += 1
        if tier == 1:
            policy_deferred += 1
        if key is not None:
            state_best[key] = (tier, sz_cmp)
        if frontier_diagnostics:
            enqueued_at[node_id] = pops
            frontier_event(term, "heap:added", priority=priority, semantic_key=key, node_id=node_id)
        if record_trace:
            trace_nodes[node_id] = [
                node_id,
                parent_id,
                pops,
                None,
                priority,
                cost,
                bound,
                feats,
                term,
                tier,
            ]
        return 'added'

    def enqueue(term, cost, bound, parent_obs, free_prefixes, parent_id):
        result = enqueue_inner(term, cost, bound, parent_obs, free_prefixes, parent_id)
        frontier_event(term, 'enqueue:' + result)
        emit_closed(term, 'enqueue:' + result, cost)
        return result


    status = 'exhausted'
    if roots is None:
        root_bound = lower(output, depth)
        if math.isfinite(root_bound):
            if enqueue((HOLE, output, depth), 0.0, root_bound, None, None, None) == 'added':
                initial_count += 1
    else:
        signatures = {}
        for name, args, ret in prods:
            tag = 'partial' if name.startswith('partial:') else 'call'
            symbol = name.split(':', 1)[1] if tag == 'partial' else name
            signatures.setdefault((tag, symbol, ret, len(args)), []).append(args)

        def root_bound_for(node, expected):
            charge('obs_ops')
            if not isinstance(node, tuple) or not node or node[0] in ('v', 'q'):
                return 0.0
            if node[0] == HOLE:
                return lower(node[1], node[2])
            tag = node[0]
            if tag in ('call', 'partial'):
                cands = signatures.get((tag, node[1], expected, len(node) - 2), ())
                if not cands:
                    return 0.0
                return min(
                    sum(root_bound_for(ch, aty) for ch, aty in zip(node[2:], arg_tys))
                    for arg_tys in cands
                )
            return 0.0

        for raw_root in roots:
            r_term = tuples(raw_root)
            f_prefs = hole_paths(r_term)
            if algebra is not None and algebra.is_reducible_tree(r_term, f_prefs if f_prefs else None):
                algebra_pruned += 1
                frontier_event(r_term, 'root:algebra_pruned')
                emit_closed(r_term, 'algebra_pruned')
                continue
            rb = root_bound_for(r_term, output)
            if not math.isfinite(rb):
                frontier_event(r_term, "root:unreachable")
            if math.isfinite(rb):
                res_enq = enqueue(r_term, 0.0, rb, None, f_prefs if f_prefs else None, None)
                if res_enq == 'added':
                    initial_count += 1
                elif res_enq == 'queue_limit':
                    status = 'queue_limit'
                    break

    peak = queue_len(0) + queue_len(1)

    while (queue_len(0) or queue_len(1)) and status == 'exhausted':
        if len(terms) >= limit:
            status = 'limit'
            break
        if expanded >= budget:
            status = 'budget'
            break
        if (anytime_refine_budget is not None
                and last_improve_expanded is not None
                and (expanded - last_improve_expanded) >= int(anytime_refine_budget)):
            status = 'anytime_budget'
            break

        entry = stratified.pop() if stratified is not None else None
        if stratified is not None and entry is None:
            status = "stratum_limit"
            break
        charge('obs_ops')
        pops += 1
        if check is not None:
            check()

        if stratified is not None:
            pop_priority, _eff_sz, cost, node_id, term, bound, obs, free_prefixes, lb_size, _tier = entry
            deferred_reactivated += int(_tier == 1)
        elif primary_queue:
            pop_priority, _eff_sz, cost, node_id, term, bound, obs, free_prefixes, lb_size, _tier = heapq.heappop(primary_queue)
        else:
            pop_priority, _eff_sz, cost, node_id, term, bound, obs, free_prefixes, lb_size, _tier = heapq.heappop(deferred_queue)
            deferred_reactivated += 1

        if frontier_diagnostics:
            frontier_event(term, "heap:popped", priority=pop_priority, semantic_key=obs.state_key, node_id=node_id)
            rk = shape(term)
            lag = pops - enqueued_at.pop(node_id)
            entry = residence.setdefault(rk, [0, 0, 0])
            entry[0] += 1; entry[1] += lag; entry[2] = max(entry[2], lag)
        if record_trace:
            trace_nodes[node_id][3] = pops
            popped_order.append(node_id)

        if max_size_fn is not None and lb_size is not None:
            ub = max_size_fn()
            if ub is not None and lb_size > ub:
                size_pruned += 1
                continue

        sz_cmp = lb_size if lb_size is not None else 0
        key = obs.state_key

        if scheduler is None:
            selected = obs.pending[0] if obs.pending else None
        else:
            started = time.process_time_ns()
            if obs.pending:
                h_bounds = tuple(lower(ty, dep) for _, ty, dep in obs.pending)
                selected = scheduler.select_hole(obs, h_bounds)
                hole_calls += len(obs.pending)
            else:
                selected = None
            scheduler_cpu_ns += time.process_time_ns() - started
            selected = _checked_hole(term, obs, selected)

        if selected is None:
            if term not in seen:
                seen.add(term)
                scanned += 1
                emit_closed(term, 'scanned', cost)
                if candidate_filter is not None and not candidate_filter(term, obs):
                    filtered += 1
                    emit_closed(term, 'filter_rejected', cost)
                    if raw_limit is not None and scanned >= raw_limit:
                        status = 'raw_limit'
                        break
                    continue
                if key is not None:
                    prev_pop = popped_best.get(key)
                    if prev_pop is not None and prev_pop <= sz_cmp:
                        equivalent += 1
                        emit_closed(term, 'pop_equivalent', cost)
                        continue
                    popped_best[key] = sz_cmp

                terms.append((cost, term))
                if stratified is not None:
                    if isinstance(stratified, SlotFrontier):
                        stratified.note_return(term)
                    else:
                        stratified.returned[stratified.stratum(term)] += 1
                emit_closed(term, 'returned', cost)
                digest.update((repr(term) + chr(10)).encode('utf-8'))
                if goal is not None:
                    verdict = goal(term, obs)
                    if verdict == 'improved':
                        found = term
                        solution_node_id = node_id
                        best_at_expanded = expanded
                        last_improve_expanded = expanded
                        improvements += 1
                    elif verdict:
                        found = term
                        solution_node_id = node_id
                        best_at_expanded = expanded
                        last_improve_expanded = expanded
                        improvements += 1
                        status = 'found'
                        break
                if raw_limit is not None and scanned >= raw_limit:
                    status = 'raw_limit'
                    break
            continue

        if key is not None:
            prev_pop = popped_best.get(key)
            if prev_pop is not None and prev_pop <= sz_cmp:
                equivalent += 1
                continue
            popped_best[key] = sz_cmp

        frontier_event(term, "expanded")
        charge("meta_exp" if getattr(scheduler, "domain", "task") == "meta" else "obj_exp")
        expanded += 1
        if stratified is not None:
            stratified.expanded[stratified.stratum(term)] += 1
        path, ty, dep = selected
        old_bound = lower(ty, dep)
        for item, delta, args in choices(ty, dep):
            if check is not None:
                check()
            new_term = replace(term, path, item)
            if algebra is not None and algebra.is_reducible_along_path(new_term, path, free_prefixes):
                algebra_pruned += 1
                frontier_event(new_term, 'child:algebra_pruned')
                emit_closed(new_term, 'algebra_pruned')
                continue
            remaining = max(0.0, bound - old_bound + sum(lower(a, dep - 1) for a in args))
            if enqueue(new_term, cost + delta, remaining, obs, free_prefixes, node_id) == 'queue_limit':
                status = 'queue_limit'
                break
        peak = max(peak, queue_len(0) + queue_len(1))
        if status == 'queue_limit':
            break

    if check is not None:
        check()
    total_remaining = queue_len(0) + queue_len(1)
    if found is not None and status == 'exhausted' and total_remaining == 0:
        status = 'optimal'
    elif status == 'exhausted' and total_remaining > 0:
        status = 'budget' if expanded >= budget else 'limit'

    stats = dict(
        expanded=expanded,
        best_at_expanded=best_at_expanded if best_at_expanded is not None else expanded,
        improvements=improvements,
        completed=len(terms),
        peak=peak,
        remaining=total_remaining,
        remaining_primary=queue_len(0),
        remaining_deferred=queue_len(1),
        depth=depth,
        algebra_pruned=algebra_pruned,
        refuted_pruned=refuted_pruned,
        policy_pruned=policy_pruned,
        policy_deferred=policy_deferred,
        deferred_reactivated=deferred_reactivated,
        size_pruned=size_pruned,
        found=found,
        generated=generated,
        initial_count=initial_count,
        pops=pops,
        priority_calls=priority_calls,
        hole_calls=hole_calls,
        prune_calls=prune_calls,
        scheduler_cpu_ns=scheduler_cpu_ns,
        equivalent_states=equivalent,
        scanned=scanned,
        filtered=filtered,
        candidate_digest=digest.hexdigest(),
        status=status,
        truncated=status in ('queue_limit', 'budget', 'limit', 'raw_limit', 'anytime_budget', 'stratum_limit'),
        cpu_ns=time.process_time_ns() - start_ns,
    )
    if stratified is not None:
        stats["stratified_frontier"] = stratified.record()
    if frontier_diagnostics:
        for tier_name, queue in (("primary", queue_entries(0)), ("deferred", queue_entries(1))):
            for prio, _sz, _cost, nid, term, _b, ob, _fp, _lb, _t in queue:
                frontier_event(term, "remaining:" + tier_name, priority=prio, semantic_key=ob.state_key, node_id=nid)
        stats['frontier_diagnostics'] = dict(schema='rsi_r_2.2.frontier.v1', status=status,
            counts=[dict(stage=k[0], operator_count=k[1], remaining_holes=k[2], events=v)
                    for k,v in sorted(frontier_counts.items())],
            samples=[frontier_samples[k] for k in sorted(frontier_samples)],
            residence=[dict(operator_count=k[0], remaining_holes=k[1], popped=v[0],
                       total_pop_wait=v[1], max_pop_wait=v[2]) for k,v in sorted(residence.items())])
    if record_trace:
        stats['trace'] = dict(
            nodes=trace_nodes,
            popped_order=tuple(popped_order),
            solution_node_id=solution_node_id,
        )
    return terms, stats
