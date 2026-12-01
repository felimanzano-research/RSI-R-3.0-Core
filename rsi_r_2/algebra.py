"""Dual authoritative operator algebra certification for task and policy domains (Point 1.3).

Eliminates heuristic sample-grid mirages by proving every algebraic law universally:
  - `certify_task_algebra`: exhaustive `2^arity` truth-table verification in `VM` + scalar oracle.
  - `certify_policy_algebra`: diagnostic grid filtering followed by universal `QF_LIA` proof
    over `SCORE_BOUNDS = (-CAP, CAP)`, recording exact integer counterexamples for any
    off-grid mirage hypothesis.
"""
from resource_meter import charge
from dataclasses import dataclass
import itertools

from vm import VM
from core import (
    BASE_OPERATOR_CODES, BASE_TASK_PROGRAM, C, CAP, HOLE, N,
    POLICY_KERNEL_PROGRAM, POLICY_OPERATIONS, SCORE, SCORE_BOUNDS,
    V, define, eval_policy_scalar, is_ground_term, tuples,
)
from qf_lia import check_equivalence

_POLICY_DIAG_PTS_1 = (-CAP, -1000, -10, -1, 0, 1, 10, 1000, CAP)
_POLICY_DIAG_PTS_2 = (-CAP, -100, -1, 0, 1, 100, CAP)
_POLICY_DIAG_PTS_3 = (-CAP, -10, 0, 1, 10, CAP)


def _term_order_key(node):
    charge("obs_ops")
    if type(node) is bool:
        return (0, 1, int(node))
    if type(node) is int:
        return (1, 1, node)
    if isinstance(node, tuple) and node:
        tag = node[0]
        if tag == 'v':
            return (2, 1, str(node[1]))
        if tag == 'q':
            return (3, 1, repr(node[1]))
        if tag == HOLE:
            return (4, 1, str(node[1]), int(node[2]))
        sub_keys = tuple(_term_order_key(x) for x in node[1:])
        sz = 1 + sum(sk[1] for sk in sub_keys)
        return (5, sz, str(tag), sub_keys)
    return (6, 1, str(node))


@dataclass(frozen=True)
class OperatorAlgebra:
    """Formally certified universal algebraic laws for one domain operator."""
    name: str
    domain: str
    arity: int
    proof_method: str
    universally_sound: bool
    symmetric_pairs: tuple = ()
    symmetric_orbits: tuple = ()
    const_specializations: tuple = ()
    equal_pair_collapses: tuple = ()
    self_inverse: bool = False
    refuted_hypotheses: tuple = ()

    def record(self):
        return dict(
            name=self.name,
            domain=self.domain,
            arity=self.arity,
            proof_method=self.proof_method,
            universally_sound=self.universally_sound,
            symmetric_pairs=[list(p) for p in self.symmetric_pairs],
            symmetric_orbits=[list(o) for o in self.symmetric_orbits],
            const_specializations=[list(cs) for cs in self.const_specializations],
            equal_pair_collapses=[list(ep) for ep in self.equal_pair_collapses],
            self_inverse=self.self_inverse,
            refuted_hypotheses=[dict(r) for r in self.refuted_hypotheses],
        )


def _orbits_from_pairs(arity, pairs):
    parent = list(range(arity))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in pairs:
        ri, rj = find(i), find(j)
        if ri != rj:
            if ri < rj:
                parent[rj] = ri
            else:
                parent[ri] = rj

    groups = {}
    for idx in range(arity):
        groups.setdefault(find(idx), []).append(idx)
    return tuple(tuple(g) for g in groups.values() if len(g) >= 2)


def build_guard_ast(certificates):
    """Build verified metadata guard tuple; reject any unproven certificate."""
    certs = tuple(certificates)
    for cert in certs:
        if not cert.universally_sound:
            raise ValueError(f'Cannot build guard AST from unproven certificate {cert.name!r}')
        if cert.domain == 'task' and cert.proof_method != 'exhaustive_truth_table':
            raise ValueError(f'Invalid task proof provenance for {cert.name!r}: {cert.proof_method!r}')
        if cert.domain == 'policy' and cert.proof_method != 'qf_lia_universal':
            raise ValueError(f'Invalid policy proof provenance for {cert.name!r}: {cert.proof_method!r}')
    return tuple((c.name, c.proof_method) for c in certs)


class AlgebraicLawSet:
    """Verified algebraic pruning and symmetric-child canonicalization engine."""

    def __init__(self, certificates, guard_ast=None, require_sound=True):
        self.certificates = tuple(certificates)
        if require_sound:
            self.guard_ast = build_guard_ast(self.certificates) if guard_ast is None else guard_ast
            for cert in self.certificates:
                if not cert.universally_sound:
                    raise ValueError(f'Unproven operator certificate rejected: {cert.name!r}')
        else:
            self.guard_ast = guard_ast
        self.by_name = {c.name: c for c in self.certificates}

    def canonicalize_child_keys(self, op_name, child_keys):
        charge("obs_ops", 1 + len(child_keys))
        cert = self.by_name.get(op_name)
        ck = list(child_keys)
        if cert is None or not cert.symmetric_orbits:
            return tuple(ck)
        for orbit in cert.symmetric_orbits:
            sub = sorted((ck[idx] for idx in orbit), key=_term_order_key)
            for idx, val in zip(orbit, sub):
                ck[idx] = val
        return tuple(ck)

    def node_is_reducible(self, node):
        charge("obs_ops")
        if not isinstance(node, tuple) or len(node) < 3 or node[0] != 'call':
            return False
        op_name = node[1]
        cert = self.by_name.get(op_name)
        if cert is None:
            return False
        args = node[2:]
        if len(args) != cert.arity:
            return False

        # 1. Universal involution `f(f(x)) == x`
        if cert.self_inverse and cert.arity == 1:
            ch = args[0]
            if isinstance(ch, tuple) and len(ch) == 3 and ch[:2] == ('call', op_name):
                return True

        # 2. Universal constant specialization `f(..., c, ...) == const_or_arg`
        for arg_idx, c_val, _kind, _target in cert.const_specializations:
            a = args[arg_idx]
            if type(a) in (int, bool) and int(a) == c_val:
                return True

        # 3. Universal equal-pair collapse `f(..., x, ..., x, ...) == const_or_arg` on ground args
        for i, j, _kind, _target in cert.equal_pair_collapses:
            ai, aj = args[i], args[j]
            if is_ground_term(ai) and is_ground_term(aj) and type(ai) is type(aj) and ai == aj:
                return True

        # 4. Canonical symmetry ordering on ground arguments
        for i, j in cert.symmetric_pairs:
            ai, aj = args[i], args[j]
            if is_ground_term(ai) and is_ground_term(aj):
                if _term_order_key(ai) > _term_order_key(aj):
                    return True

        return False

    def _path_is_editable(self, path, free_prefixes):
        if free_prefixes is None:
            return True
        return any(
            len(fp) <= len(path) and path[:len(fp)] == fp
            for fp in free_prefixes
        )

    def is_reducible_along_path(self, term, path, free_prefixes=None):
        cur = term
        for depth_idx in range(len(path) + 1):
            charge("obs_ops")
            sub_path = path[:depth_idx]
            if self._path_is_editable(sub_path, free_prefixes) and self.node_is_reducible(cur):
                return True
            if depth_idx < len(path):
                step = path[depth_idx]
                if not isinstance(cur, tuple) or step >= len(cur):
                    break
                cur = cur[step]
        return False

    def is_reducible_tree(self, term, free_prefixes=None):
        def walk(node, path):
            charge("obs_ops")
            if not isinstance(node, tuple) or not node or node[0] in ('v', 'q', HOLE):
                return False
            if self._path_is_editable(path, free_prefixes) and self.node_is_reducible(node):
                return True
            start = 2 if node[0] in ('call', 'partial') else 1
            return any(
                walk(node[idx], path + (idx,))
                for idx in range(start, len(node))
            )

        return walk(term, ())


def certify_task_algebra(operator_codes=None, extra_defs=()):
    """Exhaustively certify Boolean operator laws over `{0, 1}^arity` verified in `VM`."""
    codes = dict(BASE_OPERATOR_CODES if operator_codes is None else operator_codes)
    prog = dict(BASE_TASK_PROGRAM)
    for d_name, d_params, d_body in extra_defs:
        define(prog, d_name, d_params, ((N,) * len(d_params), N), d_body)
    vm = VM(compiled=True, profile=False, fuel=100_000)

    certs = []
    for name, spec in codes.items():
        arity, code = spec if isinstance(spec, tuple) else (2, spec)
        rows = tuple(itertools.product((0, 1), repeat=arity))
        table = {}
        for idx, row in enumerate(rows):
            bit = (code >> idx) & 1
            if name in prog:
                vm.steps = 0
                vm_bit = 1 if (vm.call(prog, name, *row) & 1) else 0
                if vm_bit != bit:
                    raise ValueError(f'VM disagreed with operator_codes on {name!r} at {row}')
            table[row] = bit

        sym_pairs = []
        for i in range(arity):
            for j in range(i + 1, arity):
                if all(
                    table[row] == table[tuple(
                        row[j] if k == i else (row[i] if k == j else row[k])
                        for k in range(arity)
                    )]
                    for row in rows
                ):
                    sym_pairs.append((i, j))

        const_specs = []
        for arg_idx in range(arity):
            for c_val in (0, 1):
                restricted = [row for row in rows if row[arg_idx] == c_val]
                if all(table[r] == 0 for r in restricted):
                    const_specs.append((arg_idx, c_val, 'const', 0))
                elif all(table[r] == 1 for r in restricted):
                    const_specs.append((arg_idx, c_val, 'const', 1))
                else:
                    for other_idx in range(arity):
                        if other_idx == arg_idx:
                            continue
                        if all(table[r] == r[other_idx] for r in restricted):
                            const_specs.append((arg_idx, c_val, 'arg', other_idx))
                            break

        eq_collapses = []
        for i in range(arity):
            for j in range(i + 1, arity):
                diag = [row for row in rows if row[i] == row[j]]
                if all(table[r] == 0 for r in diag):
                    eq_collapses.append((i, j, 'const', 0))
                elif all(table[r] == 1 for r in diag):
                    eq_collapses.append((i, j, 'const', 1))
                else:
                    for k in range(arity):
                        if k == j:
                            continue
                        if all(table[r] == r[k] for r in diag):
                            eq_collapses.append((i, j, 'arg', k))
                            break

        self_inv = (arity == 1 and all(table[(table[(x,)],)] == x for x in (0, 1)))
        certs.append(OperatorAlgebra(
            name=name,
            domain='task',
            arity=arity,
            proof_method='exhaustive_truth_table',
            universally_sound=True,
            symmetric_pairs=tuple(sym_pairs),
            symmetric_orbits=_orbits_from_pairs(arity, sym_pairs),
            const_specializations=tuple(const_specs),
            equal_pair_collapses=tuple(eq_collapses),
            self_inverse=self_inv,
            refuted_hypotheses=(),
        ))

    return AlgebraicLawSet(certs)


def certify_policy_algebra(extra_ops=()):
    """Universally certify integer policy operator laws over `[-CAP, CAP]^arity` via `QF_LIA`."""
    extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
    all_ops = list(POLICY_OPERATIONS.items()) + [(n, (ps, b)) for n, ps, b in extra_ops]

    prog = dict(POLICY_KERNEL_PROGRAM)
    for n, ps, b in extra_ops:
        define(prog, n, ps, ((SCORE,) * len(ps), SCORE), b)
    vm = VM(compiled=True, profile=False, fuel=100_000)

    certs = []
    for idx_op, (name, (params, _body)) in enumerate(all_ops):
        arity = len(params)
        var_names = tuple(f'p{k}' for k in range(arity))
        var_bounds = {v: SCORE_BOUNDS for v in var_names}
        active_extra = extra_ops

        pts = (
            _POLICY_DIAG_PTS_1 if arity == 1
            else (_POLICY_DIAG_PTS_2 if arity == 2 else _POLICY_DIAG_PTS_3)
        )
        grid = tuple(itertools.product(pts, repeat=arity))
        grid_vals = {}
        for row in grid:
            vm.steps = 0
            val = vm.call(prog, name, *row)
            grid_vals[row] = val

        refuted = []
        call_vars = C(name, *(V(v) for v in var_names))

        # 1. Self-inverse (`arity == 1`): `f(f(p0)) == p0`
        self_inv = False
        if arity == 1:
            sample_inv = True
            for (x,) in grid:
                fx = grid_vals[(x,)]
                ffx = grid_vals.get((fx,))
                if ffx is None:
                    ffx = eval_policy_scalar(C(name, V('p0')), {'p0': fx}, extra_ops=active_extra)
                if ffx != x:
                    sample_inv = False
                    break
            if sample_inv:
                res = check_equivalence(
                    C(name, call_vars), V('p0'), var_bounds=var_bounds, extra_ops=active_extra
                )
                if res.valid:
                    self_inv = True
                else:
                    refuted.append(dict(
                        law='self_inverse',
                        counterexample=[int(res.counterexample['p0'])],
                    ))

        # 2. Symmetry pairs `(i, j)`
        sym_pairs = []
        for i in range(arity):
            for j in range(i + 1, arity):
                sample_sym = all(
                    grid_vals[row] == grid_vals[tuple(
                        row[j] if k == i else (row[i] if k == j else row[k])
                        for k in range(arity)
                    )]
                    for row in grid
                )
                if sample_sym:
                    swapped_vars = [
                        V(var_names[j] if k == i else (var_names[i] if k == j else var_names[k]))
                        for k in range(arity)
                    ]
                    res = check_equivalence(
                        call_vars, C(name, *swapped_vars), var_bounds=var_bounds, extra_ops=active_extra
                    )
                    if res.valid:
                        sym_pairs.append((i, j))
                    else:
                        refuted.append(dict(
                            law='symmetry',
                            pair=[i, j],
                            counterexample=[int(res.counterexample[v]) for v in var_names],
                        ))

        # 3. Constant specializations (`c_val in (0, 1)`)
        const_specs = []
        for arg_idx in range(arity):
            other_vars = {v: SCORE_BOUNDS for k, v in enumerate(var_names) if k != arg_idx}
            for c_val in (0, 1):
                sub_rows = [r for r in grid if r[arg_idx] == c_val]
                spec_Args = [c_val if k == arg_idx else V(var_names[k]) for k in range(arity)]
                spec_call = C(name, *spec_Args)

                candidates = [('const', 0, 0), ('const', 1, 1)] + [
                    ('arg', other_idx, V(var_names[other_idx]))
                    for other_idx in range(arity) if other_idx != arg_idx
                ]
                for kind, target_id, target_expr in candidates:
                    if kind == 'const':
                        sample_ok = all(grid_vals[r] == target_id for r in sub_rows)
                    else:
                        sample_ok = all(grid_vals[r] == r[target_id] for r in sub_rows)
                    if not sample_ok:
                        continue
                    res = check_equivalence(
                        spec_call, target_expr, var_bounds=other_vars, extra_ops=active_extra
                    )
                    if res.valid:
                        const_specs.append((arg_idx, c_val, kind, target_id))
                        break
                    wit = res.counterexample
                    ce_vec = [
                        c_val if k == arg_idx else int(wit[var_names[k]])
                        for k in range(arity)
                    ]
                    refuted.append(dict(
                        law='const_specialization',
                        arg_idx=arg_idx,
                        const_val=c_val,
                        target=[kind, target_id],
                        counterexample=ce_vec,
                    ))

        # 4. Equal-pair collapses `(i, j)`
        eq_collapses = []
        for i in range(arity):
            for j in range(i + 1, arity):
                diag_rows = [r for r in grid if r[i] == r[j]]
                diag_bounds = {v: SCORE_BOUNDS for k, v in enumerate(var_names) if k != j}
                diag_args = [V(var_names[i] if k == j else var_names[k]) for k in range(arity)]
                diag_call = C(name, *diag_args)

                candidates = [('const', 0, 0), ('const', 1, 1)] + [
                    ('arg', k, V(var_names[i if k == j else k]))
                    for k in range(arity) if k != j
                ]
                for kind, target_id, target_expr in candidates:
                    if kind == 'const':
                        sample_ok = all(grid_vals[r] == target_id for r in diag_rows)
                    else:
                        sample_ok = all(grid_vals[r] == r[target_id] for r in diag_rows)
                    if not sample_ok:
                        continue
                    res = check_equivalence(
                        diag_call, target_expr, var_bounds=diag_bounds, extra_ops=active_extra
                    )
                    if res.valid:
                        eq_collapses.append((i, j, kind, target_id))
                        break
                    wit = res.counterexample
                    ce_vec = [
                        int(wit[var_names[i if k == j else k]])
                        for k in range(arity)
                    ]
                    refuted.append(dict(
                        law='equal_pair_collapse',
                        pair=[i, j],
                        target=[kind, target_id],
                        counterexample=ce_vec,
                    ))

        certs.append(OperatorAlgebra(
            name=name,
            domain='policy',
            arity=arity,
            proof_method='qf_lia_universal',
            universally_sound=True,
            symmetric_pairs=tuple(sym_pairs),
            symmetric_orbits=_orbits_from_pairs(arity, sym_pairs),
            const_specializations=tuple(const_specs),
            equal_pair_collapses=tuple(eq_collapses),
            self_inverse=self_inv,
            refuted_hypotheses=tuple(refuted),
        ))

    return AlgebraicLawSet(certs)


def audit_operator_certificate(cert_rec, *, operator_codes=None, extra_defs=(), extra_ops=()):
    """Independently recompute and verify an `OperatorAlgebra` certificate record."""
    domain = cert_rec.get('domain')
    method = cert_rec.get('proof_method')
    sound = bool(cert_rec.get('universally_sound'))

    if domain == 'task':
        if method != 'exhaustive_truth_table' or not sound:
            raise ValueError(f'Invalid proof provenance for task operator: {method!r}')
        alg = certify_task_algebra(operator_codes=operator_codes, extra_defs=extra_defs)
    elif domain == 'policy':
        if method != 'qf_lia_universal' or not sound:
            raise ValueError(f'Invalid proof provenance for policy operator: {method!r}')
        alg = certify_policy_algebra(extra_ops=extra_ops)
    else:
        raise ValueError(f'Unknown algebra certificate domain: {domain!r}')

    name = cert_rec.get('name')
    if name not in alg.by_name:
        raise ValueError(f'Operator {name!r} missing during algebra certificate audit')
    expected = alg.by_name[name].record()

    for key in (
        'arity', 'symmetric_pairs', 'symmetric_orbits',
        'const_specializations', 'equal_pair_collapses', 'self_inverse',
    ):
        if cert_rec.get(key) != expected[key]:
            raise ValueError(
                f'Algebra certificate mismatch on {name!r}.{key}: '
                f'{cert_rec.get(key)!r} != {expected[key]!r}'
            )
    return True
