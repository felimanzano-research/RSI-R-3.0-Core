"""Classical leak-free synthesis baselines and aligned holdout baseline suite (Points 2.3 & 4.3.2.a).

Implements three algorithmic control families operating strictly on `solver_view(task)`:
  1. `classic_dnf`: Canonical minterm DNF over observed `1`-rows (memorization control).
  2. `bottom_up_enum`: Observational equivalence-reduced bottom-up circuit enumerator,
     instantiated both on the primitive vocabulary (`bottom_up_base`) and on the Stitch
     `extra_defs` vocabulary (`bottom_up_library`) to isolate vocabulary vs policy gains.
  3. `exact_dag_synth`: Iterative-deepening minimum-`dag_gates` CSE DAG synthesizer.

Also provides `HoldoutBaselineSuite`, `evaluate_holdout_baselines`, and
`audit_holdout_baselines` for aligned `held` (w) and `transfer` (w+1) campaign evaluation.
"""
import copy
from dataclasses import dataclass
import itertools
import time

from core import BASE_OPERATOR_CODES, C, HOLE, V, free_vars, is_ground_term, tuples
from circuit import (
    CircuitDAG, audit_bank_summary, evaluate_circuit_on_task,
    summarize_task_rows, verify_task_mask_hygiene,
)
from task_families import solver_view, uses_mcsp, validate_contract_name

BASELINE_NAMES = (
    'classic_dnf',
    'bottom_up_base',
    'bottom_up_library',
    'exact_dag_synth',
)


def _strict_int(val, name):
    if type(val) is bool or not isinstance(val, int):
        raise ValueError(f'{name} must be a strict int, got {val!r}')
    return int(val)


def _ensure_no_raw_leak(sv):
    if 'expected' in sv:
        raise ValueError('Leakage guard: baseline solver received raw task containing expected')


def coerce_task_extra_defs(extra_defs=(), dual_library=None):
    """Extract and validate `(name, params_tuple, body_tuple)` task helpers without importing `stitch`."""
    lib_defs = None
    if dual_library is not None:
        if hasattr(dual_library, 'task_extra_defs'):
            lib_defs = tuple(
                (str(n), tuple(str(p) for p in ps), tuples(b))
                for n, ps, b in dual_library.task_extra_defs
            )
        elif isinstance(dual_library, dict):
            lib_defs = tuple(
                (str(p['name']), tuple(str(x) for x in p['params']), tuples(p['body']))
                for p in dual_library.get('task_primitives', ())
            )
        else:
            raise ValueError(
                f'Unsupported dual_library in baselines: expected DualLibrary or dict, got {type(dual_library)!r}'
            )

    explicit_defs = tuple(
        (str(n), tuple(str(p) for p in ps), tuples(b))
        for n, ps, b in (extra_defs or ())
    )
    if lib_defs is not None and explicit_defs and explicit_defs != lib_defs:
        raise ValueError('Conflicting extra_defs and dual_library provided to baselines')
    chosen = lib_defs if lib_defs is not None else explicit_defs

    seen_names = set()
    validated = []
    for name, params, body in chosen:
        if not name or name in BASE_OPERATOR_CODES or name in seen_names:
            raise ValueError(f'Invalid or duplicate task helper name in baselines: {name!r}')
        if not (1 <= len(params) <= 3) or len(set(params)) != len(params):
            raise ValueError(f'Task helper {name!r} must have 1..3 unique parameters, got {params!r}')
        if not is_ground_term(body) or set(free_vars(body)) != set(params):
            raise ValueError(f'Task helper {name!r} body must be closed over {params!r}')
        seen_names.add(name)
        validated.append((name, params, body))
        # Verify topological closure & valid Boolean DAG expansion
        probe_call = C(name, *(V(f'x{k}') for k in range(len(params))))
        CircuitDAG.from_ast(probe_call, extra_defs=tuple(validated))

    return tuple(validated)


def _precompute_extra_op_tables(extra_defs):
    """Precompute `2^arity` positive minterm bit-tuples for each learned task helper."""
    tables = {}
    defs_so_far = []
    for name, params, body in extra_defs:
        arity = len(params)
        defs_so_far.append((name, params, body))
        probe_call = C(name, *(V(f'x{k}') for k in range(arity)))
        dag = CircuitDAG.from_ast(probe_call, extra_defs=tuple(defs_so_far))
        tt = dag.eval_truth_table(arity)
        pos_assigns = []
        for idx, bit in enumerate(tt):
            if bit:
                pos_assigns.append(
                    tuple((idx >> (arity - 1 - j)) & 1 for j in range(arity))
                )
        tables[name] = tuple(pos_assigns)
    return tables


def _eval_op_bitmask(op_name, combo, full_mask, extra_tables):
    """Evaluate `op_name` on child bitmasks `(c[0] for c in combo)` in O(1) integer ops."""
    if op_name == 'op_and':
        return combo[0][0] & combo[1][0]
    if op_name == 'op_or':
        return combo[0][0] | combo[1][0]
    if op_name == 'op_xor':
        return combo[0][0] ^ combo[1][0]
    if op_name == 'op_diff':
        return combo[0][0] & (full_mask ^ combo[1][0])
    out = 0
    for bits in extra_tables[op_name]:
        reach = full_mask
        for child, b in zip(combo, bits):
            reach &= child[0] if b else (full_mask ^ child[0])
            if not reach:
                break
        if reach:
            out |= reach
    return out


def classic_dnf(bank, *, contract=None, verify_vm=True):
    """Canonical minterm DNF baseline strictly synthesized from `solver_view(task)`."""
    start_ns = time.process_time_ns()
    rows_out = []
    inferred_contract = contract

    for task in bank:
        sv = solver_view(task)
        _ensure_no_raw_leak(sv)
        if inferred_contract is None:
            inferred_contract = sv['contract']
        width = int(sv['width'])
        vis = sv['visible_expected']
        obs_mask = int(sv['observed_mask'])

        one_rows = [r for r in range(1 << width) if ((obs_mask >> r) & 1) and int(vis[r]) == 1]
        if not one_rows:
            term = 0
        else:
            all_obs_ones = all(
                int(vis[r]) == 1 for r in range(1 << width) if (obs_mask >> r) & 1
            )
            if all_obs_ones:
                term = 1
            else:
                cubes = []
                for r in one_rows:
                    lits = []
                    for k in range(width):
                        bit = (r >> (width - 1 - k)) & 1
                        vk = V(f'x{k}')
                        lits.append(vk if bit else C('op_diff', 1, vk))
                    cube = lits[0]
                    for lit in lits[1:]:
                        cube = C('op_and', cube, lit)
                    cubes.append(cube)
                term = cubes[0]
                for cb in cubes[1:]:
                    term = C('op_or', term, cb)

        ev = evaluate_circuit_on_task(term, task, verify_vm=verify_vm)
        ev['stats'] = dict(expanded=len(one_rows), pops=len(one_rows))
        rows_out.append(ev)

    active_contract = validate_contract_name(inferred_contract or 'hybrid')
    summary = summarize_task_rows(
        rows_out, contract=active_contract, cpu_ns=time.process_time_ns() - start_ns
    )
    summary['baseline_name'] = 'classic_dnf'
    summary['library_task_primitives'] = []
    return summary


def bottom_up_enum(
    bank,
    *,
    contract=None,
    max_depth=3,
    max_nodes=11,
    budget=15_000,
    extra_defs=(),
    verify_vm=True,
):
    """Observational equivalence-reduced bottom-up circuit enumerator (`solver_view` only).

    Bounds compressed AST size `<= max_nodes` and compressed AST depth `<= max_depth`
    (matching `tasks.solve_task`'s typed-hole depth horizon when `extra_defs` provides
    learned `abs_k` primitives), using O(1) bitwise truth-table evaluation to skip
    redundant `CircuitDAG` constructions when an equivalent smaller circuit is already known.
    """
    start_ns = time.process_time_ns()
    norm_defs = coerce_task_extra_defs(extra_defs)
    extra_tables = _precompute_extra_op_tables(norm_defs) if norm_defs else {}
    has_extra = bool(norm_defs)

    inferred_contract = contract
    rows_out = []

    ops = [('op_and', 2), ('op_or', 2), ('op_xor', 2), ('op_diff', 2)]
    for d_name, d_params, _d_body in norm_defs:
        ops.append((d_name, len(d_params)))

    max_d = _strict_int(max_depth, 'max_depth')
    max_n = _strict_int(max_nodes, 'max_nodes')
    bud = _strict_int(budget, 'budget')

    for task in bank:
        sv = solver_view(task)
        _ensure_no_raw_leak(sv)
        if inferred_contract is None:
            inferred_contract = sv['contract']
        active_c = validate_contract_name(inferred_contract)
        mcsp = uses_mcsp(active_c)

        width = int(sv['width'])
        n_rows = 1 << width
        full_mask = (1 << n_rows) - 1
        obs_mask = int(sv['observed_mask']) & full_mask
        vis = sv['visible_expected']
        target_bits = sum(
            (1 << r) for r in range(n_rows) if ((obs_mask >> r) & 1) and int(vis[r]) == 1
        )

        by_size = {s: [] for s in range(1, max_n + 1)}
        seen_tt = {}  # full_tt_int -> (dag_gates, comp_nodes, comp_depth, ast)
        evaluated_cnt = 0
        best_hit = None  # (dag_gates, comp_nodes, ast)

        var_masks = [
            sum((1 << r) for r in range(n_rows) if (r >> (width - 1 - k)) & 1)
            for k in range(width)
        ]
        leaves = [(0, 0), (full_mask, 1)] + [(var_masks[i], V(f'x{i}')) for i in range(width)]
        for tt_int, lf in leaves:
            evaluated_cnt += 1
            if tt_int not in seen_tt:
                seen_tt[tt_int] = (0, 1, 0, lf)
                by_size[1].append((tt_int, 0, lf))
                if (tt_int & obs_mask) == target_bits:
                    cand = (0, 1, lf)
                    if best_hit is None or cand < best_hit:
                        best_hit = cand
                        if not mcsp:
                            break

        stop = (best_hit is not None and not mcsp)
        for sz in range(2, max_n + 1):
            if stop or evaluated_cnt >= bud:
                break
            for op_name, arity in ops:
                if stop or evaluated_cnt >= bud:
                    break
                rem = sz - 1
                if rem < arity:
                    continue
                if arity == 1:
                    tuples_sizes = [(rem,)]
                elif arity == 2:
                    tuples_sizes = [(s1, rem - s1) for s1 in range(1, rem)]
                else:
                    tuples_sizes = [
                        (s1, s2, rem - s1 - s2)
                        for s1 in range(1, rem - 1)
                        for s2 in range(1, rem - s1)
                    ]
                comm = op_name in ('op_and', 'op_or', 'op_xor')
                for sz_tup in tuples_sizes:
                    if comm and arity == 2 and sz_tup[0] > sz_tup[1]:
                        continue
                    pools = [by_size[s] for s in sz_tup]
                    if any(not p for p in pools):
                        continue
                    for combo in itertools.product(*pools):
                        if evaluated_cnt >= bud:
                            stop = True
                            break
                        comp_depth = 1 + max(c[1] for c in combo)
                        if comp_depth > max_d:
                            continue
                        if comm and arity == 2 and sz_tup[0] == sz_tup[1] and combo[0][0] > combo[1][0]:
                            continue

                        evaluated_cnt += 1
                        tt_int = _eval_op_bitmask(op_name, combo, full_mask, extra_tables)
                        prev = seen_tt.get(tt_int)

                        # Since `sz >= prev[1]`, `prev` can ONLY be improved if `dag_gates < prev[0]`.
                        # Without helpers, CSE gate reduction below `prev[0]` is impossible for `prev[0] <= 2` or `sz < 9`.
                        if prev is not None and not has_extra and (prev[0] <= 2 or sz < 9):
                            continue

                        ast_cand = C(op_name, *(c[2] for c in combo))
                        if not has_extra and sz <= 7:
                            # Binary tree with <= 3 gates and distinct truth-table children has zero CSE gate collapse
                            dag_gates = (sz - 1) // 2
                        else:
                            dag = CircuitDAG.from_ast(ast_cand, extra_defs=norm_defs)
                            dag_gates = dag.dag_gates

                        cur_key = (dag_gates, sz)
                        if prev is None or cur_key < (prev[0], prev[1]):
                            seen_tt[tt_int] = (dag_gates, sz, comp_depth, ast_cand)
                            if prev is None or dag_gates < prev[0] or comp_depth < prev[2]:
                                by_size[sz].append((tt_int, comp_depth, ast_cand))
                            if (tt_int & obs_mask) == target_bits:
                                hit = (dag_gates, sz, ast_cand)
                                if best_hit is None or hit < best_hit:
                                    best_hit = hit
                                    if not mcsp:
                                        stop = True
                                        break
                    if stop:
                        break

        best_term = None if best_hit is None else best_hit[2]
        ev = evaluate_circuit_on_task(best_term, task, extra_defs=norm_defs, verify_vm=verify_vm)
        ev['stats'] = dict(expanded=evaluated_cnt, pops=evaluated_cnt)
        rows_out.append(ev)

    active_contract = validate_contract_name(inferred_contract or 'hybrid')
    summary = summarize_task_rows(
        rows_out, contract=active_contract, cpu_ns=time.process_time_ns() - start_ns
    )
    summary['baseline_name'] = 'bottom_up_library' if has_extra else 'bottom_up_base'
    summary['library_task_primitives'] = [n for n, _, _ in norm_defs]
    return summary


def exact_dag_synth(
    bank,
    *,
    contract=None,
    max_gates=5,
    max_depth=3,
    budget_per_task=40_000,
    verify_vm=True,
):
    """Exact minimum-`dag_gates` Iterative-Deepening DAG synthesizer (`solver_view` only)."""
    start_ns = time.process_time_ns()
    inferred_contract = contract
    rows_out = []

    max_g = _strict_int(max_gates, 'max_gates')
    max_d = _strict_int(max_depth, 'max_depth')
    bud_task = _strict_int(budget_per_task, 'budget_per_task')

    for task in bank:
        sv = solver_view(task)
        _ensure_no_raw_leak(sv)
        if inferred_contract is None:
            inferred_contract = sv['contract']

        width = int(sv['width'])
        n_rows = 1 << width
        full_mask = (1 << n_rows) - 1
        obs_mask = int(sv['observed_mask']) & full_mask
        vis = sv['visible_expected']
        target_bits = sum(
            (1 << r) for r in range(n_rows) if ((obs_mask >> r) & 1) and int(vis[r]) == 1
        )

        base_wires = [(0, 0, 0), (full_mask, 0, 1)]
        for k in range(width):
            bit_pos = width - 1 - k
            m = sum((1 << r) for r in range(n_rows) if (r >> bit_pos) & 1)
            base_wires.append((m, 0, V(f'x{k}')))

        steps_used = 0
        found_ast = None

        for m, _d, w_ast in base_wires:
            steps_used += 1
            if (m & obs_mask) == target_bits:
                found_ast = w_ast
                break

        if found_ast is None:
            def search_dag(wires, gates_left, last_key, unused_mask):
                nonlocal steps_used, found_ast
                if steps_used >= bud_task:
                    return False
                u_cnt = unused_mask.bit_count()
                if u_cnt > gates_left + 1:
                    return False
                w_len = len(wires)
                known_masks = {w[0] for w in wires}
                must_use_both = (u_cnt == gates_left + 1)
                must_use_one = (gates_left == 1 and u_cnt == 1)
                depth_cap = max_d if gates_left == 1 else (max_d - 1)
                if depth_cap < 1:
                    return False

                if gates_left == 1:
                    for j in range(1, w_len):
                        j_unused = bool((unused_mask >> j) & 1)
                        if must_use_both and not j_unused:
                            continue
                        mj, dj, aj = wires[j]
                        if dj + 1 > depth_cap:
                            continue
                        for i in range(j):
                            i_unused = bool((unused_mask >> i) & 1)
                            if must_use_both and not i_unused:
                                continue
                            if must_use_one and not (i_unused or j_unused):
                                continue
                            mi, di, ai = wires[i]
                            if 1 + max(di, dj) > depth_cap:
                                continue
                            for op_ord, (op_name, out_m, l_ast, r_ast) in enumerate((
                                ('op_and', mi & mj, ai, aj),
                                ('op_or', mi | mj, ai, aj),
                                ('op_xor', mi ^ mj, ai, aj),
                                ('op_diff', mi & (full_mask ^ mj), ai, aj),
                                ('op_diff', mj & (full_mask ^ mi), aj, ai),
                            )):
                                g_key = (j, i, op_ord)
                                if g_key <= last_key or out_m in known_masks:
                                    continue
                                steps_used += 1
                                if (out_m & obs_mask) == target_bits:
                                    found_ast = C(op_name, l_ast, r_ast)
                                    return True
                                if steps_used >= bud_task:
                                    return False
                    return False

                seen_step_masks = set()
                for j in range(1, w_len):
                    j_unused = bool((unused_mask >> j) & 1)
                    if must_use_both and not j_unused:
                        continue
                    mj, dj, aj = wires[j]
                    if dj + 1 > depth_cap:
                        continue
                    for i in range(j):
                        i_unused = bool((unused_mask >> i) & 1)
                        if must_use_both and not i_unused:
                            continue
                        mi, di, ai = wires[i]
                        nd = 1 + max(di, dj)
                        if nd > depth_cap:
                            continue
                        for op_ord, (op_name, out_m, l_ast, r_ast) in enumerate((
                            ('op_and', mi & mj, ai, aj),
                            ('op_or', mi | mj, ai, aj),
                            ('op_xor', mi ^ mj, ai, aj),
                            ('op_diff', mi & (full_mask ^ mj), ai, aj),
                            ('op_diff', mj & (full_mask ^ mi), aj, ai),
                        )):
                            g_key = (j, i, op_ord)
                            if g_key <= last_key or out_m in known_masks or out_m in seen_step_masks:
                                continue
                            seen_step_masks.add(out_m)
                            steps_used += 1
                            next_unused = (unused_mask & ~((1 << i) | (1 << j))) | (1 << w_len)
                            if search_dag(wires + [(out_m, nd, C(op_name, l_ast, r_ast))], gates_left - 1, g_key, next_unused):
                                return True
                            if steps_used >= bud_task:
                                return False
                return False

            for g_target in range(1, max_g + 1):
                if steps_used >= bud_task:
                    break
                if search_dag(list(base_wires), g_target, (-1, -1, -1), 0):
                    break

        ev = evaluate_circuit_on_task(found_ast, task, verify_vm=verify_vm)
        ev['stats'] = dict(expanded=steps_used, pops=steps_used)
        rows_out.append(ev)

    active_contract = validate_contract_name(inferred_contract or 'hybrid')
    summary = summarize_task_rows(
        rows_out, contract=active_contract, cpu_ns=time.process_time_ns() - start_ns
    )
    summary['baseline_name'] = 'exact_dag_synth'
    summary['library_task_primitives'] = []
    return summary


# ---------------------------------------------------------------------------
# Subpoint 4.3.2.a: Aligned Holdout Baseline Suite (`held` w & `transfer` w+1)
# ---------------------------------------------------------------------------

def _validate_holdout_bank_for_baselines(bank, split_name, expected_width=None):
    tasks = list(bank)
    if not tasks:
        raise ValueError(f'{split_name} must be non-empty')
    seen_ids = []
    seen_id_set = set()
    seen_tts = set()
    inferred_w = expected_width

    for task in tasks:
        if not isinstance(task, dict) or 'id' not in task or 'width' not in task or 'expected' not in task:
            raise ValueError(f'Invalid task dict in {split_name}: missing id, width, or expected')
        tid = str(task['id'])
        if tid in seen_id_set:
            raise ValueError(f'Duplicate task ID {tid!r} inside {split_name}')
        seen_id_set.add(tid)
        seen_ids.append(tid)

        w = _strict_int(task['width'], f'{split_name}.width')
        if inferred_w is None:
            inferred_w = w
        elif w != int(inferred_w):
            raise ValueError(f'{split_name} task {tid!r} has width {w}, expected {inferred_w}')

        tt = tuple(int(b) for b in task['expected'])
        if len(tt) != (1 << w) or any(b not in (0, 1) for b in tt):
            raise ValueError(f'Invalid expected truth table on task {tid!r} in {split_name}')
        if tt in seen_tts:
            raise ValueError(f'Duplicate truth table inside {split_name} on task {tid!r}')
        seen_tts.add(tt)
        verify_task_mask_hygiene(task)

    return tasks, int(inferred_w), tuple(seen_ids)


def _orthogonal_summary_entry(summary):
    return dict(
        total=int(summary['total']),
        consistent=int(summary['consistent']),
        solved=int(summary['solved']),
        unsolved=int(summary['unsolved']),
        overfit_count=int(summary['overfit_count']),
        solved_rate=float(summary['solved_rate']),
        solved_dag_gates=int(summary['solved_dag_gates']),
        solved_dag_nodes=int(summary['solved_dag_nodes']),
        solved_shared_gates=int(summary['solved_shared_gates']),
        solved_compressed_nodes=int(summary['solved_compressed_nodes']),
        solved_tree_nodes=int(summary['solved_tree_nodes']),
        mean_dag_gates_solved=summary['mean_dag_gates_solved'],
        total_expansions=int(summary['total_expansions']),
    )


def _paired_holdout_delta(cand_summary, ref_summary):
    """Compute penalty-free out-of-sample delta between `cand_summary` and `ref_summary`."""
    cand_rows = cand_summary.get('rows', ())
    ref_rows = ref_summary.get('rows', ())
    if len(cand_rows) != len(ref_rows):
        raise ValueError('Paired holdout delta requires matching task bank sizes')
    ref_by_id = {str(r['id']): r for r in ref_rows}

    common_solved = []
    c_gates = r_gates = c_comp = r_comp = 0
    for rc in cand_rows:
        tid = str(rc['id'])
        if tid not in ref_by_id:
            raise ValueError(f'Task ID {tid!r} missing from reference holdout summary')
        rr = ref_by_id[tid]
        if bool(rc['solved']) and bool(rr['solved']):
            common_solved.append(tid)
            c_gates += int(rc['dag_gates'])
            r_gates += int(rr['dag_gates'])
            c_comp += int(rc['compressed_nodes'])
            r_comp += int(rr['compressed_nodes'])

    return dict(
        cand_solved=int(cand_summary['solved']),
        ref_solved=int(ref_summary['solved']),
        delta_solved=int(cand_summary['solved']) - int(ref_summary['solved']),
        cand_consistent=int(cand_summary['consistent']),
        ref_consistent=int(ref_summary['consistent']),
        delta_consistent=int(cand_summary['consistent']) - int(ref_summary['consistent']),
        cand_overfit=int(cand_summary['overfit_count']),
        ref_overfit=int(ref_summary['overfit_count']),
        delta_overfit=int(cand_summary['overfit_count']) - int(ref_summary['overfit_count']),
        common_solved_count=len(common_solved),
        common_cand_dag_gates=c_gates,
        common_ref_dag_gates=r_gates,
        delta_common_solved_dag_gates=c_gates - r_gates,
        common_cand_compressed_nodes=c_comp,
        common_ref_compressed_nodes=r_comp,
        delta_common_solved_compressed_nodes=c_comp - r_comp,
        cand_expansions=int(cand_summary['total_expansions']),
        ref_expansions=int(ref_summary['total_expansions']),
        delta_expansions=int(cand_summary['total_expansions']) - int(ref_summary['total_expansions']),
    )


def _normalize_summary_dict(raw_sum):
    d = dict(raw_sum)
    rows = []
    for r in d.get('rows', ()):
        rc = dict(r)
        if rc.get('term') is not None:
            rc['term'] = tuples(rc['term'])
        if 'stats' in rc and isinstance(rc['stats'], dict):
            rc['stats'] = dict(rc['stats'])
        rows.append(rc)
    d['rows'] = rows
    if 'library_task_primitives' in d:
        d['library_task_primitives'] = [str(x) for x in d['library_task_primitives']]
    return d


@dataclass(frozen=True)
class HoldoutBaselineSuite:
    """Aligned classical control suite evaluated on `held` (w) and `transfer` (w+1)."""
    contract: str
    held_width: int
    transfer_width: int
    max_depth: int
    max_nodes: int
    max_gates: int
    held_bu_budget: int
    transfer_bu_budget: int
    held_dag_budget: int
    transfer_dag_budget: int
    library_task_primitives: tuple
    library_shared_with_base: bool
    held_ids: tuple
    transfer_ids: tuple
    held: dict
    transfer: dict
    cpu_ns: int = 0

    def __post_init__(self):
        validate_contract_name(self.contract)
        hw = _strict_int(self.held_width, 'held_width')
        tw = _strict_int(self.transfer_width, 'transfer_width')
        if hw < 2 or tw != hw + 1:
            raise ValueError(f'Expected transfer_width == held_width + 1, got {hw} and {tw}')
        object.__setattr__(self, 'held_width', hw)
        object.__setattr__(self, 'transfer_width', tw)

        for attr in (
            'max_depth', 'max_nodes', 'max_gates',
            'held_bu_budget', 'transfer_bu_budget',
            'held_dag_budget', 'transfer_dag_budget',
        ):
            val = _strict_int(getattr(self, attr), attr)
            if val < 1:
                raise ValueError(f'{attr} must be >= 1, got {val}')
            object.__setattr__(self, attr, val)

        if type(self.library_shared_with_base) is not bool:
            raise ValueError('library_shared_with_base must be a bool')
        tp_tup = tuple(str(x) for x in self.library_task_primitives)
        object.__setattr__(self, 'library_task_primitives', tp_tup)

        h_ids = tuple(str(x) for x in self.held_ids)
        t_ids = tuple(str(x) for x in self.transfer_ids)
        if not h_ids or not t_ids:
            raise ValueError('held_ids and transfer_ids must be non-empty')
        if len(set(h_ids)) != len(h_ids) or len(set(t_ids)) != len(t_ids):
            raise ValueError('Duplicate IDs in held_ids or transfer_ids')
        if not set(h_ids).isdisjoint(t_ids):
            raise ValueError('held_ids and transfer_ids must be disjoint')
        object.__setattr__(self, 'held_ids', h_ids)
        object.__setattr__(self, 'transfer_ids', t_ids)

        for split_attr, exp_ids in (('held', h_ids), ('transfer', t_ids)):
            s_dict = getattr(self, split_attr)
            if not isinstance(s_dict, dict) or tuple(s_dict.keys()) != BASELINE_NAMES:
                if not isinstance(s_dict, dict) or set(s_dict.keys()) != set(BASELINE_NAMES):
                    raise ValueError(
                        f'{split_attr} must map exact BASELINE_NAMES {BASELINE_NAMES}'
                    )
            norm_split = {}
            for bname in BASELINE_NAMES:
                bsum = _normalize_summary_dict(s_dict[bname])
                row_ids = tuple(str(r['id']) for r in bsum.get('rows', ()))
                if row_ids != exp_ids:
                    raise ValueError(
                        f'{split_attr}[{bname!r}] row IDs {row_ids} != expected {exp_ids}'
                    )
                norm_split[bname] = bsum
            object.__setattr__(self, split_attr, norm_split)

        cpu = _strict_int(self.cpu_ns, 'cpu_ns')
        if cpu < 0:
            raise ValueError('cpu_ns must be >= 0')
        object.__setattr__(self, 'cpu_ns', cpu)

    def summary_table(self):
        """Compact orthogonal penalty-free metrics across `held` and `transfer`."""
        return dict(
            held={b: _orthogonal_summary_entry(self.held[b]) for b in BASELINE_NAMES},
            transfer={b: _orthogonal_summary_entry(self.transfer[b]) for b in BASELINE_NAMES},
        )

    def compare_against(self, held_summary, transfer_summary):
        """Compare an RSI policy's `(held_summary, transfer_summary)` against all 4 controls.

        Also isolates:
          - `vocabulary_effect`: `bottom_up_library` vs `bottom_up_base` (gain from Stitch `abs_k` alone).
          - `policy_over_vocabulary_effect`: `rsi` vs `bottom_up_library` (gain from learned policy + search).
        """
        held_vs = {
            bname: _paired_holdout_delta(held_summary, self.held[bname])
            for bname in BASELINE_NAMES
        }
        trans_vs = {
            bname: _paired_holdout_delta(transfer_summary, self.transfer[bname])
            for bname in BASELINE_NAMES
        }
        return dict(
            held_vs_baselines=held_vs,
            transfer_vs_baselines=trans_vs,
            vocabulary_effect=dict(
                held=_paired_holdout_delta(self.held['bottom_up_library'], self.held['bottom_up_base']),
                transfer=_paired_holdout_delta(
                    self.transfer['bottom_up_library'], self.transfer['bottom_up_base']
                ),
            ),
            policy_over_vocabulary_effect=dict(
                held=held_vs['bottom_up_library'],
                transfer=trans_vs['bottom_up_library'],
            ),
        )

    def record(self):
        return dict(
            contract=self.contract,
            held_width=self.held_width,
            transfer_width=self.transfer_width,
            max_depth=self.max_depth,
            max_nodes=self.max_nodes,
            max_gates=self.max_gates,
            held_bu_budget=self.held_bu_budget,
            transfer_bu_budget=self.transfer_bu_budget,
            held_dag_budget=self.held_dag_budget,
            transfer_dag_budget=self.transfer_dag_budget,
            library_task_primitives=list(self.library_task_primitives),
            library_shared_with_base=self.library_shared_with_base,
            held_ids=list(self.held_ids),
            transfer_ids=list(self.transfer_ids),
            held={b: copy.deepcopy(self.held[b]) for b in BASELINE_NAMES},
            transfer={b: copy.deepcopy(self.transfer[b]) for b in BASELINE_NAMES},
            summary_table=self.summary_table(),
            cpu_ns=self.cpu_ns,
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        return cls(
            contract=rec['contract'],
            held_width=rec['held_width'],
            transfer_width=rec['transfer_width'],
            max_depth=rec['max_depth'],
            max_nodes=rec['max_nodes'],
            max_gates=rec['max_gates'],
            held_bu_budget=rec['held_bu_budget'],
            transfer_bu_budget=rec['transfer_bu_budget'],
            held_dag_budget=rec['held_dag_budget'],
            transfer_dag_budget=rec['transfer_dag_budget'],
            library_task_primitives=tuple(rec.get('library_task_primitives', ())),
            library_shared_with_base=bool(rec.get('library_shared_with_base', False)),
            held_ids=tuple(rec['held_ids']),
            transfer_ids=tuple(rec['transfer_ids']),
            held=rec['held'],
            transfer=rec['transfer'],
            cpu_ns=int(rec.get('cpu_ns', 0)),
        )


def evaluate_holdout_baselines(
    held_bank,
    transfer_bank,
    *,
    contract=None,
    extra_defs=(),
    dual_library=None,
    max_depth=3,
    max_nodes=9,
    max_gates=4,
    held_bu_budget=5_000,
    transfer_bu_budget=8_000,
    held_dag_budget=10_000,
    transfer_dag_budget=15_000,
    verify_vm=True,
):
    """Run all 4 leak-free classical baselines on `held` (w) and `transfer` (w+1)."""
    start_ns = time.process_time_ns()
    held_tasks, hw, held_ids = _validate_holdout_bank_for_baselines(held_bank, 'held_bank')
    trans_tasks, tw, trans_ids = _validate_holdout_bank_for_baselines(
        transfer_bank, 'transfer_bank', expected_width=hw + 1
    )
    if not set(held_ids).isdisjoint(trans_ids):
        raise ValueError('Task ID collision between held_bank and transfer_bank')

    norm_defs = coerce_task_extra_defs(extra_defs=extra_defs, dual_library=dual_library)
    active_contract = validate_contract_name(
        contract if contract is not None else held_tasks[0].get('contract', 'hybrid')
    )

    # 1. `classic_dnf`
    held_dnf = classic_dnf(held_tasks, contract=active_contract, verify_vm=verify_vm)
    trans_dnf = classic_dnf(trans_tasks, contract=active_contract, verify_vm=verify_vm)

    # 2. `bottom_up_base` (primitive operators only)
    held_bu_base = bottom_up_enum(
        held_tasks,
        contract=active_contract,
        max_depth=max_depth,
        max_nodes=max_nodes,
        budget=held_bu_budget,
        extra_defs=(),
        verify_vm=verify_vm,
    )
    trans_bu_base = bottom_up_enum(
        trans_tasks,
        contract=active_contract,
        max_depth=max_depth,
        max_nodes=max_nodes,
        budget=transfer_bu_budget,
        extra_defs=(),
        verify_vm=verify_vm,
    )

    # 3. `bottom_up_library` (aligned with Stitch `abs_k` vocabulary when non-empty)
    if norm_defs:
        held_bu_lib = bottom_up_enum(
            held_tasks,
            contract=active_contract,
            max_depth=max_depth,
            max_nodes=max_nodes,
            budget=held_bu_budget,
            extra_defs=norm_defs,
            verify_vm=verify_vm,
        )
        trans_bu_lib = bottom_up_enum(
            trans_tasks,
            contract=active_contract,
            max_depth=max_depth,
            max_nodes=max_nodes,
            budget=transfer_bu_budget,
            extra_defs=norm_defs,
            verify_vm=verify_vm,
        )
        shared_with_base = False
    else:
        held_bu_lib = copy.deepcopy(held_bu_base)
        held_bu_lib['baseline_name'] = 'bottom_up_library'
        held_bu_lib['library_task_primitives'] = []
        trans_bu_lib = copy.deepcopy(trans_bu_base)
        trans_bu_lib['baseline_name'] = 'bottom_up_library'
        trans_bu_lib['library_task_primitives'] = []
        shared_with_base = True

    # 4. `exact_dag_synth` (iterative-deepening minimum-`dag_gates` DAG synthesizer)
    held_dag = exact_dag_synth(
        held_tasks,
        contract=active_contract,
        max_gates=max_gates,
        max_depth=max_depth,
        budget_per_task=held_dag_budget,
        verify_vm=verify_vm,
    )
    trans_dag = exact_dag_synth(
        trans_tasks,
        contract=active_contract,
        max_gates=max_gates,
        max_depth=max_depth,
        budget_per_task=transfer_dag_budget,
        verify_vm=verify_vm,
    )

    return HoldoutBaselineSuite(
        contract=active_contract,
        held_width=hw,
        transfer_width=tw,
        max_depth=max_depth,
        max_nodes=max_nodes,
        max_gates=max_gates,
        held_bu_budget=held_bu_budget,
        transfer_bu_budget=transfer_bu_budget,
        held_dag_budget=held_dag_budget,
        transfer_dag_budget=transfer_dag_budget,
        library_task_primitives=tuple(n for n, _, _ in norm_defs),
        library_shared_with_base=shared_with_base,
        held_ids=held_ids,
        transfer_ids=trans_ids,
        held=dict(
            classic_dnf=held_dnf,
            bottom_up_base=held_bu_base,
            bottom_up_library=held_bu_lib,
            exact_dag_synth=held_dag,
        ),
        transfer=dict(
            classic_dnf=trans_dnf,
            bottom_up_base=trans_bu_base,
            bottom_up_library=trans_bu_lib,
            exact_dag_synth=trans_dag,
        ),
        cpu_ns=time.process_time_ns() - start_ns,
    )


def _term_uses_nonbase_op(term):
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', HOLE):
        return False
    if term[0] == 'call':
        if term[1] not in BASE_OPERATOR_CODES:
            return True
        return any(_term_uses_nonbase_op(ch) for ch in term[2:])
    return any(_term_uses_nonbase_op(ch) for ch in term[1:])


def audit_holdout_baselines(
    suite_or_record,
    held_bank,
    transfer_bank,
    *,
    extra_defs=(),
    dual_library=None,
):
    """Independently verify all 8 `(split, baseline)` summaries in a `HoldoutBaselineSuite`."""
    raw_rec = suite_or_record.record() if isinstance(suite_or_record, HoldoutBaselineSuite) else dict(suite_or_record)
    suite = HoldoutBaselineSuite.from_record(raw_rec)

    held_tasks, hw, held_ids = _validate_holdout_bank_for_baselines(held_bank, 'held_bank')
    trans_tasks, tw, trans_ids = _validate_holdout_bank_for_baselines(
        transfer_bank, 'transfer_bank', expected_width=hw + 1
    )
    if suite.held_width != hw or suite.transfer_width != tw:
        raise ValueError(
            f'HoldoutBaselineSuite widths ({suite.held_width}, {suite.transfer_width}) '
            f'!= bank widths ({hw}, {tw})'
        )
    if suite.held_ids != held_ids:
        raise ValueError('HoldoutBaselineSuite held_ids mismatch against held_bank')
    if suite.transfer_ids != trans_ids:
        raise ValueError('HoldoutBaselineSuite transfer_ids mismatch against transfer_bank')

    norm_defs = coerce_task_extra_defs(extra_defs=extra_defs, dual_library=dual_library)
    expected_tp = tuple(n for n, _, _ in norm_defs)
    if suite.library_task_primitives != expected_tp:
        raise ValueError(
            f'HoldoutBaselineSuite library_task_primitives {suite.library_task_primitives} != {expected_tp}'
        )
    if suite.library_shared_with_base != (len(norm_defs) == 0):
        raise ValueError('HoldoutBaselineSuite library_shared_with_base flag disagrees with library size')

    held_map = {str(t['id']): t for t in held_tasks}
    trans_map = {str(t['id']): t for t in trans_tasks}

    checks = 0
    for split_name, split_dict, tasks_map in (
        ('held', suite.held, held_map),
        ('transfer', suite.transfer, trans_map),
    ):
        for bname in BASELINE_NAMES:
            bsum = split_dict[bname]
            if bsum.get('contract') != suite.contract:
                raise ValueError(
                    f'{split_name}[{bname!r}] contract {bsum.get("contract")!r} != {suite.contract!r}'
                )
            if 'baseline_name' in bsum and bsum['baseline_name'] != bname:
                raise ValueError(
                    f'{split_name}[{bname!r}] baseline_name tag {bsum["baseline_name"]!r} != {bname!r}'
                )

            is_lib = (bname == 'bottom_up_library')
            active_defs = norm_defs if is_lib else ()
            exp_prim_list = list(expected_tp) if is_lib else []
            if 'library_task_primitives' in bsum and list(bsum['library_task_primitives']) != exp_prim_list:
                raise ValueError(
                    f'{split_name}[{bname!r}] library_task_primitives mismatch: '
                    f'{bsum["library_task_primitives"]} != {exp_prim_list}'
                )

            if not is_lib:
                for row in bsum['rows']:
                    if row.get('term') is not None and _term_uses_nonbase_op(row['term']):
                        raise ValueError(
                            f'Base-vocabulary baseline {split_name}[{bname!r}] illegally used non-base helper'
                        )

            checks += audit_bank_summary(bsum, tasks_map, extra_defs=active_defs)

            row_exp = sum(int(r.get('stats', {}).get('expanded', 0)) for r in bsum['rows'])
            row_pops = sum(int(r.get('stats', {}).get('pops', 0)) for r in bsum['rows'])
            if int(bsum['total_expansions']) != row_exp:
                raise ValueError(
                    f'{split_name}[{bname!r}] total_expansions={bsum["total_expansions"]} != {row_exp}'
                )
            if int(bsum['total_pops']) != row_pops:
                raise ValueError(
                    f'{split_name}[{bname!r}] total_pops={bsum["total_pops"]} != {row_pops}'
                )
            checks += 2

        if suite.library_shared_with_base:
            base_terms = [r['term'] for r in split_dict['bottom_up_base']['rows']]
            lib_terms = [r['term'] for r in split_dict['bottom_up_library']['rows']]
            if base_terms != lib_terms:
                raise ValueError(
                    f'{split_name} claims library_shared_with_base=True, but terms differ'
                )
            checks += 1

    if 'summary_table' in raw_rec and raw_rec['summary_table'] != suite.summary_table():
        raise ValueError('Tampered summary_table in HoldoutBaselineSuite record')
    checks += 1

    return checks
