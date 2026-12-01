"""Exact Quantifier-Free Linear Integer Arithmetic (QF_LIA) decision procedure (Point 1.2).

Compiles bounded-integer piecewise `Score` ASTs (`p_add`, `p_sub`, `p_min`, `p_max`,
`p_ifpos`, plus topological `extra_ops`) into guarded affine forms with interval-pruned
saturation splitting, and decides universal equivalence across all four behavioral
semantics (`value`, `bool_pos`, `rank`, `nonneg_rank`) using exact Omega / Euclidean
integer feasibility with independent scalar verification of every counterexample.
"""
from resource_meter import charge
from dataclasses import dataclass
from functools import reduce
import itertools
import math

from core import (
    CAP, CONTEXT_FEATURE_BOUNDS, FEATURES, SCORE_BOUNDS,
    eval_policy_scalar, validate_policy_ast,
)


@dataclass(frozen=True)
class AffineForm:
    """Exact affine integer expression `const + sum_v coeffs[v] * v`."""
    coeffs: tuple  # sorted tuple of `(var_name, int_coeff)` with non-zero coeff
    const: int = 0

    @classmethod
    def from_dict(cls, mapping, const=0):
        charge("qf_lia_ops", 1 + len(mapping))
        items = tuple(sorted((k, int(v)) for k, v in mapping.items() if int(v) != 0))
        return cls(items, int(const))

    @classmethod
    def var(cls, name):
        return cls(((name, 1),), 0)

    @classmethod
    def lit(cls, value):
        return cls((), int(value))

    def to_dict(self):
        charge("qf_lia_ops", 1 + len(self.coeffs))
        return dict(self.coeffs)

    def add(self, other):
        d = self.to_dict()
        for k, v in other.coeffs:
            d[k] = d.get(k, 0) + v
        return AffineForm.from_dict(d, self.const + other.const)

    def sub(self, other):
        d = self.to_dict()
        for k, v in other.coeffs:
            d[k] = d.get(k, 0) - v
        return AffineForm.from_dict(d, self.const - other.const)

    def neg(self):
        charge("qf_lia_ops", 1 + len(self.coeffs))
        return AffineForm(tuple((k, -v) for k, v in self.coeffs), -self.const)

    def scale(self, factor):
        charge("qf_lia_ops", 1 + len(self.coeffs))
        factor = int(factor)
        if factor == 0:
            return AffineForm((), 0)
        return AffineForm(tuple((k, v * factor) for k, v in self.coeffs), self.const * factor)

    def eval_env(self, env):
        charge("qf_lia_ops", 1 + len(self.coeffs))
        return self.const + sum(c * int(env[k]) for k, c in self.coeffs)

    def bounds(self, var_bounds):
        charge("qf_lia_ops", 1 + len(self.coeffs))
        lo = hi = self.const
        for k, c in self.coeffs:
            v_lo, v_hi = var_bounds[k]
            if c > 0:
                lo += c * v_lo
                hi += c * v_hi
            else:
                lo += c * v_hi
                hi += c * v_lo
        return lo, hi


def _subst_var_in_form(form, var_name, replacement):
    """Substitute `var_name = replacement` (`AffineForm`) inside `form`."""
    d = form.to_dict()
    coeff = d.pop(var_name, 0)
    if coeff == 0:
        return form
    return AffineForm.from_dict(d, form.const).add(replacement.scale(coeff))


def _normalize_leq(form):
    """Normalize `form <= 0` (`sum a_i x_i + c <= 0`) by GCD tightening!

    If `g = gcd(|a_i|) > 1`, `sum a_i x_i <= -c` over integers is equivalent to
    `sum (a_i / g) x_i <= floor((-c) / g)`, i.e. `sum (a_i / g) x_i - floor((-c)/g) <= 0`!
    """
    charge("qf_lia_ops", 1 + len(form.coeffs))
    if not form.coeffs:
        return AffineForm((), 1 if form.const > 0 else 0)
    g = reduce(math.gcd, (abs(c) for _, c in form.coeffs))
    if g > 1:
        rhs = (-form.const) // g
        return AffineForm(tuple((k, c // g) for k, c in form.coeffs), -rhs)
    return form


def _tighten_system_bounds(ineqs, var_bounds):
    """Propagate interval bounds across `sum a_i x_i + c <= 0`; return `(bounds_dict, feasible)`."""
    b = {k: [int(lo), int(hi)] for k, (lo, hi) in var_bounds.items()}
    for k, (lo, hi) in b.items():
        if lo > hi:
            return b, False

    changed = True
    iters = 0
    while changed and iters < 24:
        changed = False
        iters += 1
        for form in ineqs:
            charge("qf_lia_ops", 1 + 2 * len(form.coeffs))
            if not form.coeffs:
                if form.const > 0:
                    return b, False
                continue
            # Compute min value of `form`
            min_total = form.const
            contrib_min = {}
            for k, c in form.coeffs:
                v_lo, v_hi = b[k]
                cm = c * v_lo if c > 0 else c * v_hi
                contrib_min[k] = cm
                min_total += cm
            if min_total > 0:
                return b, False

            # Tighten each variable in `form`: `c * x_k + (min_total - contrib_min[k]) <= 0`
            for k, c in form.coeffs:
                rest_min = min_total - contrib_min[k]
                # c * x_k <= -rest_min
                rhs = -rest_min
                if c > 0:
                    new_hi = rhs // c
                    if new_hi < b[k][1]:
                        b[k][1] = new_hi
                        if b[k][0] > b[k][1]:
                            return b, False
                        changed = True
                        contrib_min[k] = c * b[k][0]
                else:
                    # (-c) * x_k >= rest_min -> x_k >= ceil(rest_min / (-c))
                    ac = -c
                    new_lo = -(rhs // ac)
                    if new_lo > b[k][0]:
                        b[k][0] = new_lo
                        if b[k][0] > b[k][1]:
                            return b, False
                        changed = True
                        contrib_min[k] = c * b[k][1]
    return b, True


def solve_qf_lia(inequalities, var_bounds):
    """Decide integer feasibility of `{form <= 0 for form in inequalities}` inside `var_bounds`.

    Uses GCD hyperplane tightening + interval constraint propagation + exact Omega
    elimination (unit-coefficient exact projection and exact dark/splinter disjunction
    when coefficients > 1), reconstructing an exact integer witness dictionary.
    """
    inequalities = tuple(inequalities)
    charge("qf_lia_ops", 1 + len(inequalities) + len(var_bounds))
    norm_ineqs = []
    seen = set()
    for raw_f in inequalities:
        nf = _normalize_leq(raw_f)
        if not nf.coeffs:
            if nf.const > 0:
                return None
            continue
        if nf not in seen:
            seen.add(nf)
            norm_ineqs.append(nf)

    tight_b, ok = _tighten_system_bounds(norm_ineqs, var_bounds)
    if not ok:
        return None

    active_vars = sorted({k for f in norm_ineqs for k, _ in f.coeffs})
    if not active_vars:
        return {k: tight_b[k][0] for k in var_bounds}

    omega_serial = itertools.count()

    def solve_with_equality(eq_form, ineqs, cur_tb, rem_vars):
        """Eliminate `eq_form == 0` in O(log max_coeff) Euclidean steps, strictly reducing `len(rem_vars)`."""
        cur_eq = eq_form
        cur_ineqs = list(ineqs)
        cur_b = {k: tuple(v) for k, v in cur_tb.items()}
        cur_vars = list(rem_vars)
        back_subst = []
        aux_vars = set()

        while True:
            charge("qf_lia_ops", 1 + len(cur_eq.coeffs))
            if not cur_eq.coeffs:
                if cur_eq.const != 0:
                    return None
                break
            g = reduce(math.gcd, (abs(c) for _, c in cur_eq.coeffs))
            if cur_eq.const % g != 0:
                return None
            if g > 1:
                cur_eq = AffineForm(
                    tuple((k, c // g) for k, c in cur_eq.coeffs),
                    cur_eq.const // g,
                )
            piv_v, piv_c = min(cur_eq.coeffs, key=lambda kv: (abs(kv[1]), kv[0]))
            if piv_c < 0:
                cur_eq = cur_eq.neg()
                piv_c = -piv_c

            eq_dict = cur_eq.to_dict()
            if piv_c == 1:
                eq_dict.pop(piv_v)
                rhs = AffineForm.from_dict(eq_dict, cur_eq.const).neg()
                v_lo, v_hi = cur_b[piv_v]
                cand_ineqs = [
                    rhs.neg().add(AffineForm.lit(v_lo)),
                    rhs.add(AffineForm.lit(-v_hi)),
                ]
                for f in cur_ineqs:
                    cand_ineqs.append(_subst_var_in_form(f, piv_v, rhs))
                next_ineqs = []
                seen_n = set()
                for f in cand_ineqs:
                    nf = _normalize_leq(f)
                    if not nf.coeffs:
                        if nf.const > 0:
                            return None
                    elif nf not in seen_n:
                        seen_n.add(nf)
                        next_ineqs.append(nf)
                cur_ineqs = next_ineqs
                cur_vars = [v for v in cur_vars if v != piv_v]
                cur_b.pop(piv_v, None)
                back_subst.append((piv_v, rhs))
                break

            m = piv_c
            half_m = m // 2
            sigma_name = f'__omega_s_{next(omega_serial)}'
            aux_vars.add(sigma_name)
            q_map = {k: (c + half_m) // m for k, c in cur_eq.coeffs}
            q_0 = (cur_eq.const + half_m) // m
            r_map = {k: c - m * q_map[k] for k, c in cur_eq.coeffs}
            r_0 = cur_eq.const - m * q_0
            sigma_in_old = AffineForm.from_dict(q_map, q_0)
            sig_lo, sig_hi = sigma_in_old.bounds(cur_b)
            rhs_map = {sigma_name: 1}
            for k, qk in q_map.items():
                if k != piv_v and qk != 0:
                    rhs_map[k] = -qk
            rhs = AffineForm.from_dict(rhs_map, -q_0)
            v_lo, v_hi = cur_b[piv_v]
            cand_ineqs = [
                rhs.neg().add(AffineForm.lit(v_lo)),
                rhs.add(AffineForm.lit(-v_hi)),
            ]
            for f in cur_ineqs:
                cand_ineqs.append(_subst_var_in_form(f, piv_v, rhs))
            next_ineqs = []
            seen_n = set()
            for f in cand_ineqs:
                nf = _normalize_leq(f)
                if not nf.coeffs:
                    if nf.const > 0:
                        return None
                elif nf not in seen_n:
                    seen_n.add(nf)
                    next_ineqs.append(nf)
            new_eq_map = {sigma_name: m}
            for k, rk in r_map.items():
                if k != piv_v and rk != 0:
                    new_eq_map[k] = rk
            cur_eq = AffineForm.from_dict(new_eq_map, r_0)
            cur_ineqs = next_ineqs
            cur_vars = [sigma_name if v == piv_v else v for v in cur_vars]
            cur_b.pop(piv_v, None)
            cur_b[sigma_name] = (sig_lo, sig_hi)
            back_subst.append((piv_v, rhs))

        sub_sol = search_omega(cur_ineqs, cur_b, cur_vars)
        if sub_sol is None:
            return None
        sol_out = dict(sub_sol)
        for elim_v, rhs_form in reversed(back_subst):
            sol_out[elim_v] = rhs_form.eval_env(sol_out)
        for av in aux_vars:
            sol_out.pop(av, None)
        return sol_out

    def search_omega(ineqs, cur_bounds, remaining_vars):
        charge("qf_lia_ops", 1 + len(ineqs) + len(remaining_vars))
        tb, feas = _tighten_system_bounds(ineqs, cur_bounds)
        if not feas:
            return None

        # Simplify constraints where variables became fixed (`lo == hi`)
        fixed_Some = any(tb[v][0] == tb[v][1] for v in remaining_vars)
        if fixed_Some:
            rem_next = []
            fixed_env = {}
            for v in remaining_vars:
                if tb[v][0] == tb[v][1]:
                    fixed_env[v] = tb[v][0]
                else:
                    rem_next.append(v)
            next_ineqs = []
            for f in ineqs:
                c_acc = f.const
                rem_c = []
                for k, c in f.coeffs:
                    if k in fixed_env:
                        c_acc += c * fixed_env[k]
                    else:
                        rem_c.append((k, c))
                nf = _normalize_leq(AffineForm(tuple(rem_c), c_acc))
                if not nf.coeffs:
                    if nf.const > 0:
                        return None
                else:
                    next_ineqs.append(nf)
            sub_sol = search_omega(next_ineqs, {k: tuple(v) for k, v in tb.items()}, rem_next)
            if sub_sol is None:
                return None
            sub_sol.update(fixed_env)
            return sub_sol

        if not remaining_vars or not ineqs:
            return {v: tb[v][0] for v in remaining_vars}

        # Choose pivot variable preferring unit coefficients (`|c| == 1`) or smallest domain/degree
        def pivot_score(v):
            span = tb[v][1] - tb[v][0]
            pos = neg = max_abs = 0
            for f in ineqs:
                d = dict(f.coeffs)
                if v in d:
                    c = d[v]
                    if c > 0:
                        pos += 1
                    else:
                        neg += 1
                    if abs(c) > max_abs:
                        max_abs = abs(c)
            return (0 if max_abs <= 1 else 1, pos * neg, span, max_abs, v)

        pivot = min(remaining_vars, key=pivot_score)
        other_vars = [v for v in remaining_vars if v != pivot]
        p_lo, p_hi = tb[pivot]

        # If domain is tiny (`<= 16`), direct integer branching with propagation is instant & exact
        if p_hi - p_lo <= 16:
            # Try boundary & zero-near values first for clean counterexamples
            candidates = sorted(
                range(p_lo, p_hi + 1),
                key=lambda x: (0 if x in (0, 1, -1, p_lo, p_hi) else 1, abs(x), x),
            )
            for val in candidates:
                nb = {k: tuple(v) for k, v in tb.items()}
                nb[pivot] = (val, val)
                sol = search_omega(ineqs, nb, remaining_vars)
                if sol is not None:
                    return sol
            return None

        # Partition constraints on `pivot`:
        #   Upper bounds on `pivot`: `a * pivot + rest <= 0` (`a > 0`) -> `a * pivot <= -rest`
        #   Lower bounds on `pivot`: `-b * pivot + rest <= 0` (`b > 0`) -> `rest <= b * pivot`
        uppers = [(1, AffineForm((), -p_hi))]   # 1 * pivot - p_hi <= 0
        lowers = [(1, AffineForm((), p_lo))]    # -1 * pivot + p_lo <= 0 -> p_lo <= 1 * pivot
        untouched = []

        for f in ineqs:
            d = dict(f.coeffs)
            if pivot not in d:
                untouched.append(f)
                continue
            c_piv = d.pop(pivot)
            rest = AffineForm.from_dict(d, f.const)
            if c_piv > 0:
                uppers.append((c_piv, rest))
            else:
                lowers.append((-c_piv, rest))

        # Exact Omega real/dark shadow + exact grey splinters!
        # Real shadow for `(b, L)` (`L <= b * x`) and `(a, U)` (`a * x <= -U`, i.e. `a * x + U <= 0`):
        #   `a * L + b * U <= 0`!
        # Dark shadow (sufficient for integer `x` existence):
        #   `a * L + b * U + (a - 1) * (b - 1) <= 0`!
        all_unit_upper = all(a == 1 for a, _ in uppers)
        all_unit_lower = all(b == 1 for b, _ in lowers)

        if all_unit_upper or all_unit_lower:
            # Exact projection! Zero grey shadow!
            proj_ineqs = list(untouched)
            seen_p = set(proj_ineqs)
            for b, L in lowers:
                for a, U in uppers:
                    comb = _normalize_leq(L.scale(a).add(U.scale(b)))
                    if not comb.coeffs:
                        if comb.const > 0:
                            return None
                    elif comb not in seen_p:
                        seen_p.add(comb)
                        proj_ineqs.append(comb)

            sub_sol = search_omega(proj_ineqs, {k: tuple(v) for k, v in tb.items()}, other_vars)
            if sub_sol is None:
                return None

            # Reconstruct exact integer `pivot` from `sub_sol`!
            actual_lo = p_lo
            for b, L in lowers:
                lhs = L.eval_env(sub_sol)
                # ceil(lhs / b)
                cand_lo = -((-lhs) // b)
                if cand_lo > actual_lo:
                    actual_lo = cand_lo
            actual_hi = p_hi
            for a, U in uppers:
                rhs = -U.eval_env(sub_sol)
                cand_hi = rhs // a
                if cand_hi < actual_hi:
                    actual_hi = cand_hi
            if actual_lo > actual_hi:
                return None
            # Prefer small-magnitude integer in `[actual_lo, actual_hi]`
            if actual_lo <= 0 <= actual_hi:
                piv_val = 0
            elif abs(actual_lo) <= abs(actual_hi):
                piv_val = actual_lo
            else:
                piv_val = actual_hi
            sub_sol[pivot] = piv_val
            return sub_sol

        # Non-unit coefficients on BOTH sides:
        # 1) Try dark shadow first (sound sufficient condition)
        dark_ineqs = list(untouched)
        for b, L in lowers:
            for a, U in uppers:
                slack = (a - 1) * (b - 1)
                comb = L.scale(a).add(U.scale(b)).add(AffineForm.lit(slack))
                nf = _normalize_leq(comb)
                if not nf.coeffs:
                    if nf.const > 0:
                        dark_ineqs = None
                        break
                else:
                    dark_ineqs.append(nf)
            if dark_ineqs is None:
                break

        if dark_ineqs is not None:
            sub_sol = search_omega(dark_ineqs, {k: tuple(v) for k, v in tb.items()}, other_vars)
            if sub_sol is not None:
                actual_lo = max(p_lo, *(-((-L.eval_env(sub_sol)) // b) for b, L in lowers))
                actual_hi = min(p_hi, *((-U.eval_env(sub_sol)) // a for a, U in uppers))
                if actual_lo <= actual_hi:
                    sub_sol[pivot] = 0 if (actual_lo <= 0 <= actual_hi) else actual_lo
                    return sub_sol

        # 2) Exact Omega grey splinters: for each `(b, L)` and `k in 0 .. b - 2` (using minimal `b` side):
        #    `b * pivot == L + k` -> substitute `b * pivot = L + k`? Even simpler:
        #    First check real shadow feasibility; if real shadow is UNSAT, integer system is UNSAT!
        real_ineqs = list(untouched)
        for b, L in lowers:
            for a, U in uppers:
                nf = _normalize_leq(L.scale(a).add(U.scale(b)))
                if not nf.coeffs:
                    if nf.const > 0:
                        return None
                else:
                    real_ineqs.append(nf)

        real_sol = search_omega(real_ineqs, {k: tuple(v) for k, v in tb.items()}, other_vars)
        if real_sol is None:
            return None

        # Check if `real_sol` happens to admit an integer `pivot` directly
        r_lo = max(p_lo, *(-((-L.eval_env(real_sol)) // b) for b, L in lowers))
        r_hi = min(p_hi, *((-U.eval_env(real_sol)) // a for a, U in uppers))
        if r_lo <= r_hi:
            real_sol[pivot] = 0 if (r_lo <= 0 <= r_hi) else r_lo
            return real_sol

        piv_var = AffineForm.var(pivot)
        max_a = max(a for a, _ in uppers)
        max_b = max(b for b, _ in lowers)
        lower_splinters = [
            piv_var.scale(b).sub(L).add(AffineForm.lit(-k_off))
            for b, L in lowers if b > 1
            for k_off in range(((max_a - 1) * (b - 1) - 1) // max_a + 1)
        ]
        upper_splinters = [
            piv_var.scale(a).add(U).add(AffineForm.lit(k_off))
            for a, U in uppers if a > 1
            for k_off in range(((max_b - 1) * (a - 1) - 1) // max_b + 1)
        ]
        splinter_eqs = lower_splinters if len(lower_splinters) <= len(upper_splinters) else upper_splinters
        for eq_form in splinter_eqs:
            sp_sol = solve_with_equality(eq_form, ineqs, tb, remaining_vars)
            if sp_sol is not None:
                return sp_sol
        return None

    sol = search_omega(norm_ineqs, {k: tuple(v) for k, v in tight_b.items()}, active_vars)
    if sol is None:
        return None
    full_env = {}
    for k, (lo, hi) in var_bounds.items():
        if k in sol:
            full_env[k] = int(sol[k])
        else:
            full_env[k] = 0 if (lo <= 0 <= hi) else int(lo)
    # Final exact check against all input inequalities & bounds
    for k, (lo, hi) in var_bounds.items():
        if not (lo <= full_env[k] <= hi):
            raise AssertionError(f'QF_LIA witness {k}={full_env[k]} outside [{lo}, {hi}]')
    for f in inequalities:
        if f.eval_env(full_env) > 0:
            raise AssertionError('QF_LIA witness violated linear inequality')
    return full_env


def _prune_guarded_branches(branches, var_bounds):
    """Keep only piecewise branches `(guards_tuple, affine_form)` whose guard region is feasible."""
    kept = []
    for guards, expr in branches:
        _, ok = _tighten_system_bounds(guards, var_bounds)
        if ok:
            kept.append((guards, expr))
    return tuple(kept)


def compile_piecewise_ast(term, var_bounds, extra_ops=(), var_rename=None):
    """Compile a `Score` AST into a partition of `(guards_tuple, AffineForm)` over `var_bounds`."""
    helper_map = {name: (tuple(params), body) for name, params, body in extra_ops}

    def saturate(guards, form):
        lo, hi = form.bounds(var_bounds)
        if lo >= -CAP and hi <= CAP:
            return ((guards, form),)
        out = []
        if lo < -CAP:
            # form <= -CAP - 1  <=>  form + CAP + 1 <= 0
            g_low = guards + (_normalize_leq(form.add(AffineForm.lit(CAP + 1))),)
            if _tighten_system_bounds(g_low, var_bounds)[1]:
                out.append((g_low, AffineForm.lit(-CAP)))
        # -CAP <= form <= CAP  <=>  -form - CAP <= 0  AND  form - CAP <= 0
        g_mid = list(guards)
        if lo < -CAP:
            g_mid.append(_normalize_leq(form.neg().add(AffineForm.lit(-CAP))))
        if hi > CAP:
            g_mid.append(_normalize_leq(form.add(AffineForm.lit(-CAP))))
        g_mid_t = tuple(g_mid)
        if _tighten_system_bounds(g_mid_t, var_bounds)[1]:
            out.append((g_mid_t, form))
        if hi > CAP:
            # form >= CAP + 1  <=>  -form + CAP + 1 <= 0
            g_hi = guards + (_normalize_leq(form.neg().add(AffineForm.lit(CAP + 1))),)
            if _tighten_system_bounds(g_hi, var_bounds)[1]:
                out.append((g_hi, AffineForm.lit(CAP)))
        return tuple(out)

    def comp(node, local_env):
        charge("qf_lia_ops")
        if type(node) is int and node in (0, 1):
            return (((), AffineForm.lit(node)),)
        if isinstance(node, tuple) and node:
            if node[0] == 'v':
                vname = node[1]
                if local_env is not None and vname in local_env:
                    return local_env[vname]
                actual_v = var_rename.get(vname, vname) if var_rename is not None else vname
                return (((), AffineForm.var(actual_v)),)
            if node[0] == 'call':
                op = node[1]
                c_args = [comp(ch, local_env) for ch in node[2:]]
                if op in ('p_add', 'p_sub'):
                    res = []
                    for g1, f1 in c_args[0]:
                        for g2, f2 in c_args[1]:
                            g12 = g1 + g2
                            if not _tighten_system_bounds(g12, var_bounds)[1]:
                                continue
                            comb = f1.add(f2) if op == 'p_add' else f1.sub(f2)
                            res.extend(saturate(g12, comb))
                    return tuple(res)
                if op in ('p_min', 'p_max'):
                    res = []
                    for g1, f1 in c_args[0]:
                        for g2, f2 in c_args[1]:
                            g12 = g1 + g2
                            if not _tighten_system_bounds(g12, var_bounds)[1]:
                                continue
                            diff = f1.sub(f2)
                            d_lo, d_hi = diff.bounds(var_bounds)
                            if d_hi <= 0:
                                res.append((g12, f1 if op == 'p_min' else f2))
                            elif d_lo >= 0:
                                res.append((g12, f2 if op == 'p_min' else f1))
                            else:
                                # Branch 1: f1 <= f2  (diff <= 0)
                                ga = g12 + (_normalize_leq(diff),)
                                if _tighten_system_bounds(ga, var_bounds)[1]:
                                    res.append((ga, f1 if op == 'p_min' else f2))
                                # Branch 2: f1 >= f2 + 1  (-diff + 1 <= 0)
                                gb = g12 + (_normalize_leq(diff.neg().add(AffineForm.lit(1))),)
                                if _tighten_system_bounds(gb, var_bounds)[1]:
                                    res.append((gb, f2 if op == 'p_min' else f1))
                    return tuple(res)
                if op == 'p_ifpos':
                    res = []
                    for gc, fc in c_args[0]:
                        c_lo, c_hi = fc.bounds(var_bounds)
                        if c_lo > 0:
                            for gt, ft in c_args[1]:
                                g_all = gc + gt
                                if _tighten_system_bounds(g_all, var_bounds)[1]:
                                    res.append((g_all, ft))
                        elif c_hi <= 0:
                            for ge, fe in c_args[2]:
                                g_all = gc + ge
                                if _tighten_system_bounds(g_all, var_bounds)[1]:
                                    res.append((g_all, fe))
                        else:
                            # fc >= 1  (-fc + 1 <= 0) -> then
                            g_pos = gc + (_normalize_leq(fc.neg().add(AffineForm.lit(1))),)
                            if _tighten_system_bounds(g_pos, var_bounds)[1]:
                                for gt, ft in c_args[1]:
                                    g_all = g_pos + gt
                                    if _tighten_system_bounds(g_all, var_bounds)[1]:
                                        res.append((g_all, ft))
                            # fc <= 0 -> else
                            g_nonpos = gc + (_normalize_leq(fc),)
                            if _tighten_system_bounds(g_nonpos, var_bounds)[1]:
                                for ge, fe in c_args[2]:
                                    g_all = g_nonpos + ge
                                    if _tighten_system_bounds(g_all, var_bounds)[1]:
                                        res.append((g_all, fe))
                    return tuple(res)
                if op in helper_map:
                    h_params, h_body = helper_map[op]
                    return comp(h_body, dict(zip(h_params, c_args)))
        raise ValueError(f'Unsupported policy AST node in QF_LIA compiler: {node!r}')

    return _prune_guarded_branches(comp(term, None), var_bounds)


@dataclass(frozen=True)
class EquivalenceResult:
    valid: bool
    counterexample: object = None

    @property
    def equivalent(self):
        return self.valid

    @property
    def witness(self):
        return self.counterexample


def check_equivalence(term_a, term_b, var_bounds=None, extra_ops=(), context='universal'):
    """Decide universal pointwise equality `forall x in var_bounds: term_a(x) == term_b(x)`."""
    if term_a == term_b:
        return EquivalenceResult(True, None)
    bounds = dict(CONTEXT_FEATURE_BOUNDS[context] if var_bounds is None else var_bounds)
    allowed_vars = tuple(bounds.keys())
    if not extra_ops:
        validate_policy_ast(term_a, limit=4096, extra_ops=(), allowed_vars=allowed_vars)
        validate_policy_ast(term_b, limit=4096, extra_ops=(), allowed_vars=allowed_vars)

    br_a = compile_piecewise_ast(term_a, bounds, extra_ops=extra_ops)
    br_b = compile_piecewise_ast(term_b, bounds, extra_ops=extra_ops)

    for ga, fa in br_a:
        for gb, fb in br_b:
            gab = ga + gb
            if not _tighten_system_bounds(gab, bounds)[1]:
                continue
            diff = fa.sub(fb)
            d_lo, d_hi = diff.bounds(bounds)
            if d_lo == 0 and d_hi == 0:
                continue
            # Check `fa - fb >= 1` (`-diff + 1 <= 0`) OR `fb - fa >= 1` (`diff + 1 <= 0`)
            for ineq in (diff.neg().add(AffineForm.lit(1)), diff.add(AffineForm.lit(1))):
                wit = solve_qf_lia(gab + (ineq,), bounds)
                if wit is not None:
                    va = eval_policy_scalar(term_a, wit, extra_ops=extra_ops)
                    vb = eval_policy_scalar(term_b, wit, extra_ops=extra_ops)
                    if va == vb:
                        raise AssertionError('QF_LIA false counterexample in check_equivalence')
                    return EquivalenceResult(False, wit)
    return EquivalenceResult(True, None)


def check_slot_equivalence(kind, term_a, term_b, extra_ops=(), context='universal', var_bounds=None):
    """Decide universal slot equivalence under `kind in ('value', 'bool_pos', 'rank', 'nonneg_rank')`."""
    if kind == 'value':
        return check_equivalence(term_a, term_b, var_bounds=var_bounds, extra_ops=extra_ops, context=context)

    bounds = dict(CONTEXT_FEATURE_BOUNDS[context] if var_bounds is None else var_bounds)
    if term_a == term_b:
        return EquivalenceResult(True, None)

    allowed_vars = tuple(bounds.keys())
    if not extra_ops:
        validate_policy_ast(term_a, limit=4096, extra_ops=(), allowed_vars=allowed_vars)
        validate_policy_ast(term_b, limit=4096, extra_ops=(), allowed_vars=allowed_vars)

    if kind == 'bool_pos':
        br_a = compile_piecewise_ast(term_a, bounds, extra_ops=extra_ops)
        br_b = compile_piecewise_ast(term_b, bounds, extra_ops=extra_ops)
        for ga, fa in br_a:
            for gb, fb in br_b:
                gab = ga + gb
                if not _tighten_system_bounds(gab, bounds)[1]:
                    continue
                # Disjunct 1: fa >= 1 (-fa + 1 <= 0) AND fb <= 0
                # Disjunct 2: fa <= 0 AND fb >= 1 (-fb + 1 <= 0)
                for conds in (
                    (fa.neg().add(AffineForm.lit(1)), fb),
                    (fa, fb.neg().add(AffineForm.lit(1))),
                ):
                    wit = solve_qf_lia(gab + conds, bounds)
                    if wit is not None:
                        va = eval_policy_scalar(term_a, wit, extra_ops=extra_ops)
                        vb = eval_policy_scalar(term_b, wit, extra_ops=extra_ops)
                        if (va > 0) == (vb > 0):
                            raise AssertionError('QF_LIA false counterexample in bool_pos')
                        return EquivalenceResult(False, wit)
        return EquivalenceResult(True, None)

    if kind not in ('rank', 'nonneg_rank'):
        raise ValueError(f'Unknown slot equivalence kind: {kind!r}')

    # Fast check: if pointwise equal (`value`), then `rank` and `nonneg_rank` hold trivially!
    # Wait: only skip if branches are identical, otherwise `check_equivalence` would find a harmless
    # shift witness like `holes + 1 != holes`! Instead check if both are constants:
    br_a_1 = compile_piecewise_ast(term_a, bounds, extra_ops=extra_ops)
    br_b_1 = compile_piecewise_ast(term_b, bounds, extra_ops=extra_ops)

    # For `nonneg_rank`, first check 1-point sign parity `(fa >= 0) <=> (fb >= 0)`:
    if kind == 'nonneg_rank':
        for ga, fa in br_a_1:
            for gb, fb in br_b_1:
                gab = ga + gb
                if not _tighten_system_bounds(gab, bounds)[1]:
                    continue
                # fa >= 0 (-fa <= 0) & fb <= -1 (fb + 1 <= 0)  OR  fa <= -1 (fa + 1 <= 0) & fb >= 0 (-fb <= 0)
                for conds in (
                    (fa.neg(), fb.add(AffineForm.lit(1))),
                    (fa.add(AffineForm.lit(1)), fb.neg()),
                ):
                    wit = solve_qf_lia(gab + conds, bounds)
                    if wit is not None:
                        va = eval_policy_scalar(term_a, wit, extra_ops=extra_ops)
                        vb = eval_policy_scalar(term_b, wit, extra_ops=extra_ops)
                        if (va >= 0) == (vb >= 0):
                            raise AssertionError('QF_LIA false sign witness in nonneg_rank')
                        return EquivalenceResult(False, (wit,))

    # 2-point order isomorphism over `(x, y) in bounds x bounds`!
    rename_x = {v: f'x__{v}' for v in allowed_vars}
    rename_y = {v: f'y__{v}' for v in allowed_vars}
    bounds_2 = {}
    for v, lohi in bounds.items():
        bounds_2[f'x__{v}'] = lohi
        bounds_2[f'y__{v}'] = lohi

    br_ax = compile_piecewise_ast(term_a, bounds_2, extra_ops=extra_ops, var_rename=rename_x)
    br_ay = compile_piecewise_ast(term_a, bounds_2, extra_ops=extra_ops, var_rename=rename_y)
    br_bx = compile_piecewise_ast(term_b, bounds_2, extra_ops=extra_ops, var_rename=rename_x)
    br_by = compile_piecewise_ast(term_b, bounds_2, extra_ops=extra_ops, var_rename=rename_y)

    for gax, fax in br_ax:
        for gbx, fbx in br_bx:
            gx = gax + gbx
            if kind == 'nonneg_rank':
                gx = gx + (fax.neg(), fbx.neg())
            if not _tighten_system_bounds(gx, bounds_2)[1]:
                continue
            for gay, fay in br_ay:
                for gby, fby in br_by:
                    gy = gay + gby
                    if kind == 'nonneg_rank':
                        gy = gy + (fay.neg(), fby.neg())
                    g_all = gx + gy
                    if not _tighten_system_bounds(g_all, bounds_2)[1]:
                        continue
                    # Disjunct 1: fax < fay (`fax - fay + 1 <= 0`) AND fbx >= fby (`fby - fbx <= 0`)
                    # Disjunct 2: fax >= fay (`fay - fax <= 0`) AND fbx < fby (`fbx - fby + 1 <= 0`)
                    c1 = (fax.sub(fay).add(AffineForm.lit(1)), fby.sub(fbx))
                    c2 = (fay.sub(fax), fbx.sub(fby).add(AffineForm.lit(1)))
                    for conds in (c1, c2):
                        wit2 = solve_qf_lia(g_all + conds, bounds_2)
                        if wit2 is not None:
                            env_x = {v: wit2[f'x__{v}'] for v in allowed_vars}
                            env_y = {v: wit2[f'y__{v}'] for v in allowed_vars}
                            vax = eval_policy_scalar(term_a, env_x, extra_ops=extra_ops)
                            vay = eval_policy_scalar(term_a, env_y, extra_ops=extra_ops)
                            vbx = eval_policy_scalar(term_b, env_x, extra_ops=extra_ops)
                            vby = eval_policy_scalar(term_b, env_y, extra_ops=extra_ops)
                            if (vax < vay) == (vbx < vby):
                                raise AssertionError('QF_LIA false 2-point rank witness')
                            return EquivalenceResult(False, (env_x, env_y))

    return EquivalenceResult(True, None)
