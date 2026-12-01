"""Hash-consed CSE CircuitDAG, admissible partial DAG/tree bounds, and orthogonal audit (Point 2.1)."""
from resource_meter import charge
from dataclasses import dataclass
import itertools

from vm import VM
from core import (
    BASE_OPERATOR_CODES, BASE_TASK_PROGRAM, C, HOLE, L, N, V,
    ast_nodes, define, is_ground_term, scalar_bool_truth, tuples,
)

COMMUTATIVE_TASK_OPS = frozenset(('op_and', 'op_or', 'op_xor'))


def expand_single_helper(term, call_name, params, body):
    """Inline one `(call_name, params, body)` task helper throughout `term` (supports `HOLE`s)."""
    param_tuple = tuple(params)

    def subst(pat, env):
        charge("obs_ops")
        if not isinstance(pat, tuple) or not pat:
            return pat
        if pat[0] == 'v' and pat[1] in env:
            return env[pat[1]]
        if pat[0] in ('call', 'partial'):
            return (pat[0], pat[1], *(subst(ch, env) for ch in pat[2:]))
        return (pat[0], *(subst(ch, env) for ch in pat[1:]))

    def rec(node):
        charge("obs_ops")
        if not isinstance(node, tuple) or not node or node[0] in ('v', 'q', HOLE):
            return node
        if node[0] == 'call':
            exp_args = tuple(rec(ch) for ch in node[2:])
            if node[1] == call_name:
                if len(exp_args) != len(param_tuple):
                    raise ValueError(f'Task helper {call_name!r} arity mismatch')
                return subst(body, dict(zip(param_tuple, exp_args)))
            return ('call', node[1], *exp_args)
        if node[0] == 'partial':
            return ('partial', node[1], *(rec(ch) for ch in node[2:]))
        return (node[0], *(rec(ch) for ch in node[1:]))

    return rec(term)


def expand_task_helpers(term, extra_defs=()):
    """Inline all `(name, params, body)` task helpers in reverse topological order."""
    cur = tuples(term)
    for name, params, body in reversed(tuple(extra_defs)):
        cur = expand_single_helper(cur, name, params, body)
    return cur


def _count_call_gates(term):
    charge("obs_ops")
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', HOLE):
        return 0
    if term[0] == 'call':
        return 1 + sum(_count_call_gates(ch) for ch in term[2:])
    return sum(_count_call_gates(ch) for ch in term[1:])


class CircuitDAG:
    """Canonical hash-consed CSE Boolean circuit DAG over `{op_and, op_or, op_xor, op_diff}`."""

    def __init__(
        self,
        nodes,
        root_id,
        *,
        dag_gates,
        dag_nodes,
        shared_gates,
        depth,
        tree_gates,
        tree_nodes,
        compressed_gates,
        compressed_nodes,
        fanout,
    ):
        self.nodes = nodes          # tuple of ('const', b) | ('var', idx) | ('gate', op, l_id, r_id)
        self.root_id = root_id
        self.dag_gates = dag_gates
        self.dag_nodes = dag_nodes
        self.shared_gates = shared_gates
        self.depth = depth
        self.tree_gates = tree_gates
        self.tree_nodes = tree_nodes
        self.compressed_gates = compressed_gates
        self.compressed_nodes = compressed_nodes
        self.fanout = fanout

    @classmethod
    def from_ast(cls, term, extra_defs=()):
        term = tuples(term)
        if not is_ground_term(term):
            raise ValueError('CircuitDAG.from_ast requires a ground circuit AST without holes')

        comp_nodes = ast_nodes(term)
        comp_gates = _count_call_gates(term)
        pure_tree = expand_task_helpers(term, extra_defs=extra_defs)
        t_nodes = ast_nodes(pure_tree)
        t_gates = _count_call_gates(pure_tree)

        nodes = []
        depths = []
        intern_map = {}

        def intern_node(spec, d):
            nid = intern_map.get(spec)
            if nid is None:
                nid = len(nodes)
                nodes.append(spec)
                depths.append(d)
                intern_map[spec] = nid
            return nid

        def build(node):
            charge("obs_ops")
            if type(node) in (int, bool):
                b = 1 if int(node) else 0
                if int(node) not in (0, 1):
                    raise ValueError(f'Invalid Boolean constant {node!r}')
                return intern_node(('const', b), 0)
            if isinstance(node, tuple) and node:
                if node[0] == 'v' and len(node) == 2 and isinstance(node[1], str) and node[1].startswith('x'):
                    v_idx = int(node[1][1:])
                    return intern_node(('var', v_idx), 0)
                if node[0] == 'call' and len(node) == 4 and node[1] in BASE_OPERATOR_CODES:
                    op = node[1]
                    lid = build(node[2])
                    rid = build(node[3])
                    if op in COMMUTATIVE_TASK_OPS and lid > rid:
                        lid, rid = rid, lid
                    return intern_node(('gate', op, lid, rid), 1 + max(depths[lid], depths[rid]))
            raise ValueError(f'Invalid pure circuit AST node: {node!r}')

        root_id = build(pure_tree)

        # Compute exact reachable DAG nodes and incoming parent-edge fanout per node
        reachable = [False] * len(nodes)
        stack = [root_id]
        reachable[root_id] = True
        while stack:
            charge("obs_ops")
            uid = stack.pop()
            spec = nodes[uid]
            if spec[0] == 'gate':
                for cid in (spec[2], spec[3]):
                    if not reachable[cid]:
                        reachable[cid] = True
                        stack.append(cid)

        fanout = [0] * len(nodes)
        dag_gates = 0
        dag_leaves = 0
        for uid, spec in enumerate(nodes):
            if not reachable[uid]:
                continue
            if spec[0] == 'gate':
                dag_gates += 1
                fanout[spec[2]] += 1
                fanout[spec[3]] += 1
            else:
                dag_leaves += 1

        shared_gates = sum(
            1 for uid, spec in enumerate(nodes)
            if reachable[uid] and spec[0] == 'gate' and fanout[uid] >= 2
        )
        dag_nodes_cnt = max(1, dag_leaves + dag_gates)

        return cls(
            tuple(nodes),
            root_id,
            dag_gates=dag_gates,
            dag_nodes=dag_nodes_cnt,
            shared_gates=shared_gates,
            depth=depths[root_id],
            tree_gates=t_gates,
            tree_nodes=t_nodes,
            compressed_gates=comp_gates,
            compressed_nodes=comp_nodes,
            fanout=tuple(fanout),
        )

    def eval_truth_table(self, width):
        width = int(width)
        rows = 1 << width
        full_mask = (1 << rows) - 1
        var_masks = []
        for k in range(width):
            bit_pos = width - 1 - k
            m = 0
            for r in range(rows):
                if (r >> bit_pos) & 1:
                    m |= (1 << r)
            var_masks.append(m)

        vals = [0] * len(self.nodes)
        for nid, spec in enumerate(self.nodes):
            kind = spec[0]
            if kind == 'const':
                vals[nid] = full_mask if spec[1] else 0
            elif kind == 'var':
                v_idx = spec[1]
                if v_idx >= width:
                    raise ValueError(f'Circuit variable x{v_idx} exceeds width {width}')
                vals[nid] = var_masks[v_idx]
            else:
                op, lid, rid = spec[1], spec[2], spec[3]
                lv, rv = vals[lid], vals[rid]
                if op == 'op_and':
                    vals[nid] = lv & rv
                elif op == 'op_or':
                    vals[nid] = lv | rv
                elif op == 'op_xor':
                    vals[nid] = lv ^ rv
                elif op == 'op_diff':
                    vals[nid] = lv & (full_mask ^ rv)
                else:
                    raise ValueError(f'Unsupported gate {op!r}')

        out_bits = vals[self.root_id]
        return tuple((out_bits >> r) & 1 for r in range(rows))

    def to_let_ast(self):
        """Lower CSE DAG to nested `let`-bound wire AST so shared gates execute once in `VM`."""
        wire_names = {}
        bindings = []
        expr_by_id = {}

        for nid, spec in enumerate(self.nodes):
            kind = spec[0]
            if kind == 'const':
                expr_by_id[nid] = spec[1]
            elif kind == 'var':
                expr_by_id[nid] = V(f'x{spec[1]}')
            else:
                op, lid, rid = spec[1], spec[2], spec[3]
                call_expr = C(op, expr_by_id[lid], expr_by_id[rid])
                if self.fanout[nid] >= 2 and nid != self.root_id:
                    wname = f'__w{len(bindings)}'
                    wire_names[nid] = wname
                    bindings.append((wname, call_expr))
                    expr_by_id[nid] = V(wname)
                else:
                    expr_by_id[nid] = call_expr

        body = expr_by_id[self.root_id]
        for wname, wexpr in reversed(bindings):
            body = L(wname, wexpr, body)
        return body


class PartialDAGSizeModel:
    """Admissible lower bounds on `dag_gates` and `dag_nodes` for partial ASTs with `HOLE`s."""

    def __init__(self, extra_defs=()):
        self.extra_defs = tuple(extra_defs)

    def _analyze_partial(self, term):
        expanded = expand_task_helpers(term, extra_defs=self.extra_defs)
        closed_intern = {}
        closed_gates = 0
        closed_leaves = 0
        max_closed_depth = 0

        def walk(node):
            charge("obs_ops")
            nonlocal closed_gates, closed_leaves, max_closed_depth
            if type(node) in (int, bool):
                key = ('const', 1 if int(node) else 0)
                if key not in closed_intern:
                    closed_intern[key] = len(closed_intern)
                    closed_leaves += 1
                return True, closed_intern[key], 0
            if isinstance(node, tuple) and node:
                if node[0] == HOLE:
                    return False, None, 0
                if node[0] == 'v':
                    key = ('var', node[1])
                    if key not in closed_intern:
                        closed_intern[key] = len(closed_intern)
                        closed_leaves += 1
                    return True, closed_intern[key], 0
                if node[0] == 'call':
                    op = node[1]
                    ch_info = [walk(ch) for ch in node[2:]]
                    min_d = 1 + max((info[2] for info in ch_info), default=0)
                    if all(info[0] for info in ch_info) and len(ch_info) == 2:
                        lid, rid = ch_info[0][1], ch_info[1][1]
                        if op in COMMUTATIVE_TASK_OPS and lid > rid:
                            lid, rid = rid, lid
                        key = ('gate', op, lid, rid)
                        cid = closed_intern.get(key)
                        if cid is None:
                            cid = len(closed_intern)
                            closed_intern[key] = cid
                            closed_gates += 1
                        if min_d > max_closed_depth:
                            max_closed_depth = min_d
                        return True, cid, min_d
                    return False, None, min_d
            return False, None, 0

        _is_closed, _cid, root_min_depth = walk(expanded)
        gate_lb = closed_gates + max(0, root_min_depth - max_closed_depth)
        node_lb = max(1, closed_leaves) + gate_lb
        return gate_lb, node_lb

    def gate_lower_bound(self, term):
        return self._analyze_partial(term)[0]

    def node_lower_bound(self, term):
        return self._analyze_partial(term)[1]


class ExpandedTreeSizeModel:
    """Admissible lower bound on expanded pure-tree AST nodes (`tree_nodes`)."""

    def __init__(self, extra_defs=()):
        self.extra_defs = tuple(extra_defs)

    def node_lower_bound(self, term):
        return ast_nodes(expand_task_helpers(term, extra_defs=self.extra_defs))


@dataclass(frozen=True)
class CircuitLowerBound:
    """Leak-free minimum size bounds derived strictly from observed truth-table rows."""
    essential_vars: int
    min_dag_gates: int
    min_tree_gates: int
    min_tree_nodes: int


def provable_min_circuit_bounds(visible_expected, observed_mask, width):
    """Compute leak-free lower bounds on `dag_gates` and `tree_nodes` from observed rows ONLY."""
    rows = 1 << width
    full_mask = (1 << rows) - 1
    mask = full_mask if observed_mask is None else (int(observed_mask) & full_mask)
    obs_vals = {int(visible_expected[idx]) for idx in range(rows) if (mask >> idx) & 1}

    if len(obs_vals) <= 1:
        return CircuitLowerBound(0, 0, 0, 1)

    essential = 0
    for var_idx in range(width):
        step = 1 << (width - 1 - var_idx)
        for a in range(rows):
            if (a & step) == 0 and ((mask >> a) & 1) and ((mask >> (a ^ step)) & 1):
                if visible_expected[a] != visible_expected[a ^ step]:
                    essential += 1
                    break

    if essential >= 2:
        min_gates = essential - 1
        return CircuitLowerBound(essential, min_gates, min_gates, 2 * essential - 1)

    assignments = tuple(itertools.product((0, 1), repeat=width))
    matches_single_var = any(
        all(
            assignments[r][var_idx] == int(visible_expected[r])
            for r in range(rows) if (mask >> r) & 1
        )
        for var_idx in range(width)
    )
    if matches_single_var:
        return CircuitLowerBound(max(1, essential), 0, 0, 1)
    return CircuitLowerBound(max(1, essential), 1, 1, 3)


def evaluate_circuit_on_task(term, task, extra_defs=(), verify_vm=True):
    """Evaluate a synthesized AST (or `None`) on `task` with penalty-free orthogonal metrics."""
    width = int(task['width'])
    expected = tuple(int(b) for b in task['expected'])
    obs_mask = task.get('observed_mask')
    full_mask = (1 << (1 << width)) - 1
    active_mask = full_mask if obs_mask is None else (int(obs_mask) & full_mask)

    if term is None:
        return dict(
            id=task['id'],
            width=width,
            family=task.get('family', 'unknown'),
            term=None,
            consistent=False,
            solved=False,
            dag_gates=None,
            dag_nodes=None,
            shared_gates=None,
            depth=None,
            tree_gates=None,
            tree_nodes=None,
            compressed_gates=None,
            compressed_nodes=None,
        )

    term = tuples(term)
    dag = CircuitDAG.from_ast(term, extra_defs=extra_defs)
    dag_table = dag.eval_truth_table(width)

    pure_tree = expand_task_helpers(term, extra_defs=extra_defs)
    scalar_table = scalar_bool_truth(pure_tree, width)
    if dag_table != scalar_table:
        raise AssertionError('CircuitDAG truth table diverged from expanded scalar AST')
    if ast_nodes(pure_tree) != dag.tree_nodes:
        raise AssertionError('ExpandedTreeSizeModel diverged from expanded AST node count')

    if verify_vm:
        let_ast = dag.to_let_ast()
        prog = dict(BASE_TASK_PROGRAM)
        define(prog, '__eval_dag__', tuple(f'x{i}' for i in range(width)), ((N,) * width, N), let_ast)
        vm = VM(compiled=True, profile=False, fuel=200_000)
        vm_bits = tuple(
            1 if (vm.call(prog, '__eval_dag__', *args) & 1) else 0
            for args in itertools.product((0, 1), repeat=width)
        )
        if vm_bits != dag_table:
            raise AssertionError('VM execution of CircuitDAG.to_let_ast() diverged from DAG table')

    consistent = all(
        dag_table[idx] == expected[idx]
        for idx in range(1 << width)
        if (active_mask >> idx) & 1
    )
    solved = (dag_table == expected)

    return dict(
        id=task['id'],
        width=width,
        family=task.get('family', 'unknown'),
        term=term,
        consistent=consistent,
        solved=solved,
        dag_gates=dag.dag_gates,
        dag_nodes=dag.dag_nodes,
        shared_gates=dag.shared_gates,
        depth=dag.depth,
        tree_gates=dag.tree_gates,
        tree_nodes=dag.tree_nodes,
        compressed_gates=dag.compressed_gates,
        compressed_nodes=dag.compressed_nodes,
    )


def summarize_task_rows(rows, contract='hybrid', cpu_ns=0, policy_calls=0):
    """Aggregate bank rows into strictly orthogonal metrics with ZERO penalty mixing."""
    rows = list(rows)
    total = len(rows)
    solved_rows = [r for r in rows if r['solved']]
    consistent_rows = [r for r in rows if r['consistent']]
    solved = len(solved_rows)
    consistent = len(consistent_rows)

    solved_dag_gates = sum(r['dag_gates'] for r in solved_rows)
    solved_dag_nodes = sum(r['dag_nodes'] for r in solved_rows)
    solved_shared_gates = sum(r['shared_gates'] for r in solved_rows)
    solved_tree_gates = sum(r['tree_gates'] for r in solved_rows)
    solved_tree_nodes = sum(r['tree_nodes'] for r in solved_rows)
    solved_compressed_nodes = sum(r['compressed_nodes'] for r in solved_rows)

    consistent_dag_gates = sum(r['dag_gates'] for r in consistent_rows)
    consistent_dag_nodes = sum(r['dag_nodes'] for r in consistent_rows)
    consistent_compressed_nodes = sum(r['compressed_nodes'] for r in consistent_rows)

    total_expansions = sum(r.get('stats', {}).get('expanded', r.get('expansions', 0)) for r in rows)
    solved_expansions = sum(r.get('stats', {}).get('expanded', r.get('expansions', 0)) for r in solved_rows)
    total_pops = sum(r.get('stats', {}).get('pops', 0) for r in rows)

    return dict(
        contract=contract,
        total=total,
        consistent=consistent,
        solved=solved,
        unsolved=total - solved,
        overfit_count=max(0, consistent - solved),
        solved_rate=(solved / total) if total > 0 else 0.0,
        solved_dag_gates=solved_dag_gates,
        solved_dag_nodes=solved_dag_nodes,
        solved_shared_gates=solved_shared_gates,
        solved_tree_gates=solved_tree_gates,
        solved_tree_nodes=solved_tree_nodes,
        solved_compressed_nodes=solved_compressed_nodes,
        mean_dag_gates_solved=(solved_dag_gates / solved) if solved > 0 else None,
        mean_dag_nodes_solved=(solved_dag_nodes / solved) if solved > 0 else None,
        mean_tree_nodes_solved=(solved_tree_nodes / solved) if solved > 0 else None,
        consistent_dag_gates=consistent_dag_gates,
        consistent_dag_nodes=consistent_dag_nodes,
        consistent_compressed_nodes=consistent_compressed_nodes,
        total_expansions=total_expansions,
        solved_expansions=solved_expansions,
        total_pops=total_pops,
        policy_calls=policy_calls,
        cpu_ns=cpu_ns,
        rows=rows,
    )


def verify_task_mask_hygiene(task):
    """Ensure partial-table tasks never leak hidden row labels inside `visible_expected`."""
    obs_mask = task.get('observed_mask')
    if obs_mask is None:
        return
    width = int(task['width'])
    full_mask = (1 << (1 << width)) - 1
    if not (0 < (int(obs_mask) & full_mask) < full_mask):
        raise ValueError('Inductive task observed_mask must be a non-empty proper subset')
    expected = tuple(task['expected'])
    vis = task.get('visible_expected')
    if vis is None or len(vis) != len(expected):
        raise ValueError('Inductive task missing valid visible_expected')
    for idx, bit in enumerate(vis):
        if (obs_mask >> idx) & 1:
            if int(bit) != int(expected[idx]):
                raise ValueError('visible_expected disagrees with expected on observed row')
        elif int(bit) != 0:
            raise ValueError('Hidden label leaked into visible_expected')


def audit_task_row(row_entry, task, extra_defs=()):
    """Independently verify truth-table accuracy, `VM` execution, and penalty-free DAG/tree sizes."""
    verify_task_mask_hygiene(task)
    term = row_entry.get('term')
    solved = bool(row_entry.get('solved'))
    consistent = bool(row_entry.get('consistent'))

    if term is None:
        if solved or consistent:
            raise ValueError('Row claims solved or consistent with None term')
        for sz_field in ('dag_gates', 'dag_nodes', 'tree_gates', 'tree_nodes', 'compressed_nodes'):
            if row_entry.get(sz_field) is not None:
                raise ValueError(f'Unsolved None-term row reported non-null {sz_field}')
        return 0

    recomputed = evaluate_circuit_on_task(term, task, extra_defs=extra_defs, verify_vm=True)

    width = int(task['width'])
    prog = dict(BASE_TASK_PROGRAM)
    for d_name, d_params, d_body in extra_defs:
        define(prog, d_name, d_params, ((N,) * len(d_params), N), d_body)
    define(prog, '__audit_raw__', tuple(f'x{i}' for i in range(width)), ((N,) * width, N), tuples(term))
    vm = VM(compiled=True, profile=False, fuel=200_000)
    raw_vm_bits = tuple(
        1 if (vm.call(prog, '__audit_raw__', *args) & 1) else 0
        for args in itertools.product((0, 1), repeat=width)
    )
    dag = CircuitDAG.from_ast(tuples(term), extra_defs=extra_defs)
    if raw_vm_bits != dag.eval_truth_table(width):
        raise ValueError('Direct VM helper execution disagreed with CircuitDAG')

    if solved != recomputed['solved']:
        raise ValueError(f"Row solved={solved} disagrees with exact truth-table solved={recomputed['solved']}")
    if consistent != recomputed['consistent']:
        raise ValueError(f"Row consistent={consistent} disagrees with exact consistent={recomputed['consistent']}")
    if solved and not consistent:
        raise ValueError('Solved row cannot be observationally inconsistent')

    for metric in (
        'dag_gates', 'dag_nodes', 'shared_gates', 'depth',
        'tree_gates', 'tree_nodes', 'compressed_gates', 'compressed_nodes',
    ):
        if metric in row_entry and row_entry[metric] != recomputed[metric]:
            raise ValueError(
                f"Recorded {metric}={row_entry[metric]} != exact {recomputed[metric]}"
            )

    return 1 << width


def audit_bank_summary(summary_block, tasks_by_id, extra_defs=()):
    """Audit an entire `summarize_task_rows` block against `tasks_by_id`."""
    checks = 0
    rows = summary_block.get('rows', ())
    for r in rows:
        tid = r['id']
        if tid in tasks_by_id:
            checks += audit_task_row(r, tasks_by_id[tid], extra_defs=extra_defs)

    expected = summarize_task_rows(
        rows,
        contract=summary_block.get('contract', 'hybrid'),
        cpu_ns=summary_block.get('cpu_ns', 0),
        policy_calls=summary_block.get('policy_calls', 0),
    )
    for field in (
        'total', 'consistent', 'solved', 'unsolved', 'overfit_count',
        'solved_dag_gates', 'solved_dag_nodes', 'solved_shared_gates',
        'solved_tree_gates', 'solved_tree_nodes', 'solved_compressed_nodes',
        'mean_dag_gates_solved', 'mean_dag_nodes_solved', 'mean_tree_nodes_solved',
        'consistent_dag_gates', 'consistent_dag_nodes', 'consistent_compressed_nodes',
    ):
        if field in summary_block and summary_block[field] != expected[field]:
            raise ValueError(f'Summary metric {field}={summary_block[field]} != exact {expected[field]}')
    return checks
