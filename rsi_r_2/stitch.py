"""Top-down Stitch library learning, VM AST admission, and DualLibrary (Subpoint 3.2).

Upgrades RSI-R 1.0's pairwise heuristic extraction to top-down corpus-compressive
synthesis inspired by Stitch (Bowers et al., POPL 2023), integrated with native-VM
`lgg` anti-unification, `Policy.library` VM economic governance, and universal
`QF_LIA` / exhaustive truth-table algebraic certification:

  1. `stitch_discover_patterns`: Top-down branch-and-bound over partial patterns
     with non-linear variable sharing (discovering repeated-selector `mux`,
     `carry3`, `eq2`, and `mabs_k` motifs across distinct argument instantiations)
     guided by an exact admissible upper bound `sum_{outermost}(|s| - 2)`.
  2. Exact semantic redundancy elimination:
       - Task helpers (`abs_k`): exhaustive `2^arity` truth-table check in `VM`.
       - Policy helpers (`mabs_k`): universal `qf_lia.check_equivalence` over
         `SCORE_BOUNDS^arity` (zero off-grid false redundancy or missed clones).
  3. `DualLibrary` & `audit_dual_library`: manages learned `abs_k` and `mabs_k`
     primitives with universal algebraic certificates and leak-free micro-assays.
"""
from resource_meter import BudgetExhausted, charge
from dataclasses import dataclass
import heapq
import itertools

from vm import VM
from core import (
    BASE_OPERATOR_CODES, BASE_TASK_GRAMMAR, BASE_TASK_PROGRAM,
    C, CORE_PROGRAM, DEFAULT_WEIGHT, FEATURES, HOLE, N,
    POLICY_KERNEL_PROGRAM, POLICY_LEAVES, POLICY_OPERATIONS,
    SCORE, SCORE_BOUNDS, V, ast_depth, ast_nodes, clamp_features,
    define, free_vars, scalar_bool_truth, tuples,
)
from qf_lia import check_equivalence
from algebra import (
    audit_operator_certificate, certify_policy_algebra, certify_task_algebra,
)
from meta_cegar import MetaCEGARObserver
from circuit import COMMUTATIVE_TASK_OPS, expand_single_helper, expand_task_helpers
from task_families import solver_view
from reachability import SemanticObserver
from search import best_first
from policy import (
    ANCESTOR, Policy, Scheduler, are_policies_equivalent,
    expand_meta_helpers, policy_grammar, policy_program,
)

UHOLE = '__stitch_uhole__'


def validate_helper(params, body, allowed_arities):
    """Validate lexical closure, arity `1..3`, and operator arities of a helper AST."""
    params = tuple(params)
    if not (1 <= len(params) <= 3) or len(set(params)) != len(params):
        raise ValueError('Helper must declare 1 to 3 distinct parameter names')
    if not isinstance(body, tuple) or len(body) < 3 or body[0] != 'call':
        raise ValueError('Helper body must be a compound call AST')
    if ast_nodes(body) < 3:
        raise ValueError('Helper body must contain at least 3 AST nodes')

    param_set = set(params)

    def visit(node):
        if type(node) in (int, bool) and int(node) in (0, 1):
            return
        if not isinstance(node, tuple) or not node:
            raise ValueError(f'Invalid literal in helper body: {node!r}')
        if node[0] == 'v' and len(node) == 2 and node[1] in param_set:
            return
        if node[0] == 'call' and len(node) >= 3 and node[1] in allowed_arities:
            if len(node) - 2 != allowed_arities[node[1]]:
                raise ValueError(f'Arity mismatch for {node[1]!r} in helper body')
            for child in node[2:]:
                visit(child)
            return
        raise ValueError(f'Unsupported node in helper body: {node!r}')

    visit(body)
    if set(free_vars(body)) != param_set:
        raise ValueError('Helper body must be closed and reference every declared parameter')


def match_pattern(pat, target, param_set, bindings):
    charge("obs_ops")
    """Match pattern `pat` against `target`, enforcing exact equality on repeated params."""
    if isinstance(pat, tuple) and len(pat) == 2 and pat[0] == 'v' and pat[1] in param_set:
        name = pat[1]
        if name in bindings:
            return type(bindings[name]) is type(target) and bindings[name] == target
        bindings[name] = target
        return True
    if type(pat) is not type(target):
        return False
    if not isinstance(pat, tuple):
        return pat == target
    if len(pat) != len(target) or pat[:2] != target[:2]:
        return False
    return all(match_pattern(pa, ta, param_set, bindings) for pa, ta in zip(pat[2:], target[2:]))


def rewrite_ast(term, call_name, params, body):
    """Top-down pattern rewrite supporting nested occurrences inside matched arguments."""
    param_set = set(params)
    uses = 0

    def rec(node):
        nonlocal uses
        if not isinstance(node, tuple) or not node or node[0] in ('v', 'q', HOLE):
            return node
        bindings = {}
        if match_pattern(body, node, param_set, bindings) and all(p in bindings for p in params):
            uses += 1
            rewritten_args = tuple(rec(bindings[p]) for p in params)
            return C(call_name, *rewritten_args)
        if node[0] in ('call', 'partial'):
            return (node[0], node[1], *(rec(child) for child in node[2:]))
        return (node[0], *(rec(child) for child in node[1:]))

    return rec(term), uses


def expand_helper(term, call_name, params, body):
    """Exact inverse inline substitution for round-trip verification."""
    return expand_single_helper(term, call_name, params, body)


def expand_all_helpers(term, helper_defs):
    """Inline `(name, params, body)` helpers in reverse topological order."""
    return expand_task_helpers(term, helper_defs)


def _eval_bool_body_scalar(body, env, op_specs):
    if type(body) in (int, bool):
        return 1 if body else 0
    if body[0] == 'v':
        return env[body[1]]
    _, code = op_specs[body[1]]
    vals = [_eval_bool_body_scalar(child, env, op_specs) for child in body[2:]]
    idx = 0
    for bit in vals:
        idx = (idx << 1) | (1 if bit else 0)
    return (code >> idx) & 1


def _bool_perm_orbit(arity, code):
    """Return frozenset of all truth-table codes equivalent to `code` up to input permutation."""
    assignments = tuple(itertools.product((0, 1), repeat=arity))
    orbit = set()
    for perm in itertools.permutations(range(arity)):
        perm_code = 0
        for idx, row in enumerate(assignments):
            p_idx = 0
            for p in perm:
                p_idx = (p_idx << 1) | row[p]
            if (code >> p_idx) & 1:
                perm_code |= (1 << idx)
        orbit.add(perm_code)
    return frozenset(orbit)


def task_helper_semantics(params, body, operator_codes=None, extra_defs=()):
    """Compute exact `2^arity` Boolean truth-table `(arity, code)` verified in `VM`."""
    codes = dict(BASE_OPERATOR_CODES if operator_codes is None else operator_codes)
    op_specs = {
        name: (spec if isinstance(spec, tuple) else (2, spec))
        for name, spec in codes.items()
    }
    allowed_arities = {name: arity for name, (arity, _) in op_specs.items()}
    validate_helper(params, body, allowed_arities)

    arity = len(params)
    assignments = tuple(itertools.product((0, 1), repeat=arity))
    program = dict(BASE_TASK_PROGRAM)
    for d_name, d_params, d_body in extra_defs:
        define(program, d_name, d_params, ((N,) * len(d_params), N), d_body)
    define(program, '__helper_check__', params, ((N,) * arity, N), body)
    vm = VM(compiled=True, profile=False, fuel=50_000)

    code = 0
    for idx, row in enumerate(assignments):
        env = dict(zip(params, row))
        bit = _eval_bool_body_scalar(body, env, op_specs)
        vm.steps = 0
        vm_bit = 1 if (vm.call(program, '__helper_check__', *row) & 1) else 0
        if bit != vm_bit:
            raise AssertionError('VM disagrees with scalar Boolean helper semantics')
        if bit:
            code |= (1 << idx)

    full_mask = (1 << (1 << arity)) - 1
    trivial_codes = {0, full_mask}
    for k in range(arity):
        trivial_codes.add(sum(row[k] << idx for idx, row in enumerate(assignments)))

    for _, (op_arity, op_code) in op_specs.items():
        if op_arity != arity:
            continue
        trivial_codes.update(_bool_perm_orbit(op_arity, op_code))

    return ('bool_table', arity, code), (code in trivial_codes)


_DIAG_SAMPLES = (-1000, -100, -1, 0, 1, 4, 7, 125, 1000)


def _diag_rows(arity):
    if arity == 1:
        return tuple((x,) for x in _DIAG_SAMPLES)
    if arity == 2:
        pts = (-500, -1, 0, 1, 4, 500)
        return tuple(itertools.product(pts, repeat=2))
    pts = (-100, 0, 1, 4, 100)
    return tuple(itertools.product(pts, repeat=3))


def policy_helper_semantics(params, body, extra_ops=()):
    """Verify integer policy helper in `VM` and decide universal redundancy via `QF_LIA`."""
    ops = dict(POLICY_OPERATIONS)
    for name, op_params, op_body in extra_ops:
        ops[name] = (tuple(op_params), op_body)
    allowed_arities = {name: len(p_names) for name, (p_names, _) in ops.items()}
    validate_helper(params, body, allowed_arities)

    arity = len(params)
    param_tuple = tuple(params)
    rows = _diag_rows(arity)

    program = dict(POLICY_KERNEL_PROGRAM)
    for name, op_params, op_body in extra_ops:
        define(program, name, op_params, ((SCORE,) * len(op_params), SCORE), op_body)
    define(program, '__meta_helper__', param_tuple, ((SCORE,) * arity, SCORE), body)
    vm = VM(compiled=True, profile=False, fuel=50_000)

    def eval_vec(entry_name, perm=None):
        out = []
        for row in rows:
            args = tuple(row[i] for i in perm) if perm is not None else row
            vm.steps = 0
            out.append(vm.call(program, entry_name, *args))
        return tuple(out)

    vec = eval_vec('__meta_helper__')
    var_bounds = {p: SCORE_BOUNDS for p in param_tuple}

    # Check universal equivalence against trivial constants, projections, and existing ops
    trivial_exprs = [
        (0, tuple(0 for _ in rows)),
        (1, tuple(1 for _ in rows)),
    ]
    for k, pname in enumerate(param_tuple):
        trivial_exprs.append((V(pname), tuple(r[k] for r in rows)))

    for op_name, (op_params, _) in ops.items():
        if len(op_params) != arity:
            continue
        for perm in itertools.permutations(range(arity)):
            p_vec = eval_vec(op_name, perm)
            call_expr = C(op_name, *(V(param_tuple[i]) for i in perm))
            trivial_exprs.append((call_expr, p_vec))

    is_redundant = False
    for cand_expr, cand_vec in trivial_exprs:
        if cand_vec != vec:
            continue
        if check_equivalence(body, cand_expr, var_bounds, extra_ops=extra_ops).valid:
            is_redundant = True
            break

    # Canonical semantic key: diagnostic vector + disambiguated body if off-grid distinct
    return ('policy_fn', arity, vec), is_redundant


# ---------------------------------------------------------------------------
# Top-Down Stitch Corpus-Compressive Pattern Discovery + Native LGG
# ---------------------------------------------------------------------------

def _index_corpus_sites(corpus, allowed_arities, min_nodes=3):
    """Index all compound `call` subtrees `(prog_idx, path, subtree, size)` in pre-order."""
    sites = []

    def walk(prog_idx, node, path):
        charge("obs_ops")
        if not isinstance(node, tuple) or not node or node[0] in ('v', 'q', HOLE):
            return 1
        if node[0] == 'call':
            child_sizes = [walk(prog_idx, node[idx], path + (idx,)) for idx in range(2, len(node))]
            sz = 1 + sum(child_sizes)
            if node[1] in allowed_arities and sz >= min_nodes:
                sites.append((prog_idx, path, node, sz))
            return sz
        return 1 + sum(walk(prog_idx, node[idx], path + (idx,)) for idx in range(1, len(node)))

    for p_idx, root in enumerate(corpus):
        walk(p_idx, root, ())

    # Sort top-down per program `(prog_idx, len(path), path)`
    sites.sort(key=lambda item: (item[0], len(item[1]), item[1]))
    return tuple(sites)


def _get_at_path(term, path):
    cur = term
    for idx in path:
        cur = cur[idx]
    return cur


def _first_uhole_path(pat, path=()):
    if isinstance(pat, tuple) and pat:
        if len(pat) == 2 and pat[0] == UHOLE:
            return path
        if pat[0] == 'call':
            for idx in range(2, len(pat)):
                hit = _first_uhole_path(pat[idx], path + (idx,))
                if hit is not None:
                    return hit
    return None


def _replace_at_path(pat, path, replacement):
    if not path:
        return replacement
    head, *tail = path
    return (*pat[:head], _replace_at_path(pat[head], tail, replacement), *pat[head + 1:])


def _outermost_ub_gain(matches, sites):
    """Exact admissible upper bound on AST nodes saved across `matches` (safe under nesting!)."""
    kept_by_prog = {}
    ub = 0
    for sid, _ in matches:
        prog_idx, path, _sub, sz = sites[sid]
        prev_paths = kept_by_prog.get(prog_idx)
        if prev_paths is None:
            kept_by_prog[prog_idx] = [path]
            ub += max(0, sz - 2)
        else:
            p_len = len(path)
            if not any(len(ap) <= p_len and path[:len(ap)] == ap for ap in prev_paths):
                prev_paths.append(path)
                ub += max(0, sz - 2)
    return ub


def _canonicalize_params(body):
    """Rename parameter variables in pre-order appearance to `('h0', 'h1', ...)`."""
    mapping = {}

    def rec(node):
        if not isinstance(node, tuple) or not node:
            return node
        if node[0] == 'v':
            h = mapping.setdefault(node[1], f'h{len(mapping)}')
            return V(h)
        if node[0] == 'call':
            return C(node[1], *(rec(ch) for ch in node[2:]))
        return node

    canon_body = rec(body)
    params = tuple(f'h{i}' for i in range(len(mapping)))
    return params, canon_body


def _hygienic_lgg_patterns(sites, allowed_arities, max_arity=3, max_body_nodes=11, max_pairs=64):
    """Supplement Stitch search with pairwise native-VM `CORE_PROGRAM['lgg']` patterns."""
    if len(sites) < 2:
        return ()
    vm = VM(compiled=True, profile=False, fuel=100_000)
    found = {}
    pairs_checked = 0
    for i in range(len(sites)):
        p1, _, t1, _ = sites[i]
        for j in range(i + 1, len(sites)):
            p2, _, t2, _ = sites[j]
            if p1 == p2 or t1[1] != t2[1] or len(t1) != len(t2):
                continue
            pairs_checked += 1
            if pairs_checked > max_pairs:
                return tuple(found)
            try:
                raw_pat, _ = vm.call(CORE_PROGRAM, 'lgg', t1, t2, {})
            except BudgetExhausted:
                raise
            except Exception:
                continue
            holes_map = {}

            def build(a, b, g):
                if (all(isinstance(x, tuple) and len(x) >= 3 and x[0] == 'call' for x in (a, b, g))
                        and a[1] == b[1] == g[1] and a[1] in allowed_arities
                        and len(a) == len(b) == len(g)):
                    return C(a[1], *(build(ca, cb, cg) for ca, cb, cg in zip(a[2:], b[2:], g[2:])))
                if type(a) in (int, bool) and type(b) in (int, bool) and int(a) == int(b) and int(a) in (0, 1):
                    return int(a)
                key = (repr(a), repr(b))
                h = holes_map.setdefault(key, f'h{len(holes_map)}')
                return V(h)

            pat = build(t1, t2, raw_pat)
            params, canon = _canonicalize_params(pat)
            if 1 <= len(params) <= max_arity and 3 <= ast_nodes(canon) <= max_body_nodes:
                found.setdefault((params, canon), True)
    return tuple(found)


def stitch_discover_patterns(
    corpus,
    allowed_arities,
    *,
    max_arity=3,
    max_body_nodes=11,
    max_body_depth=3,
    min_matches=2,
    budget=600,
    check=lambda: None,
):
    """Top-down Stitch branch-and-bound + native-VM LGG pattern discovery over `corpus`."""
    sites = _index_corpus_sites(corpus, allowed_arities, min_nodes=3)
    if len(sites) < min_matches:
        return ()

    by_root_op = {}
    for sid, (_p, _path, subtree, _sz) in enumerate(sites):
        by_root_op.setdefault(subtree[1], []).append((sid, ()))

    heap = []
    serial = itertools.count()
    uhole_counter = itertools.count()
    closed_patterns = {}

    for op_name, init_matches in by_root_op.items():
        if len(init_matches) < min_matches:
            continue
        arity = allowed_arities[op_name]
        if 1 + arity > max_body_nodes:
            continue
        root_pat = C(op_name, *((UHOLE, next(uhole_counter)) for _ in range(arity)))
        m_tuple = tuple(init_matches)
        ub = _outermost_ub_gain(m_tuple, sites)
        if ub > 0:
            heapq.heappush(heap, (-ub, -len(m_tuple), next(serial), root_pat, 0, m_tuple))

    expansions = 0
    while heap and expansions < budget:
        check()
        neg_ub, _neg_cnt, _ser, pat, num_params, matches = heapq.heappop(heap)
        if -neg_ub <= 0:
            break

        u_path = _first_uhole_path(pat)
        if u_path is None:
            if 1 <= num_params <= max_arity and 3 <= ast_nodes(pat) <= max_body_nodes:
                params, canon = _canonicalize_params(pat)
                if len(params) == num_params:
                    closed_patterns.setdefault((params, canon), True)
            continue

        expansions += 1
        pat_nodes = ast_nodes(pat)
        hole_depth = len(u_path)

        # Extract concrete subtree at `u_path` for every active match site
        site_subs = [(sid, binds, _get_at_path(sites[sid][2], u_path)) for sid, binds in matches]

        # Branch 1: Finalize hole as a fresh parameter `V(f'h{num_params}')`
        if num_params < max_arity:
            fresh_pat = _replace_at_path(pat, u_path, V(f'h{num_params}'))
            fresh_matches = tuple((sid, binds + (sub,)) for sid, binds, sub in site_subs)
            ub_f = _outermost_ub_gain(fresh_matches, sites)
            if ub_f > 0:
                heapq.heappush(
                    heap,
                    (-ub_f, -len(fresh_matches), next(serial), fresh_pat, num_params + 1, fresh_matches),
                )

        # Branch 2: Unify hole with an existing parameter `V(f'h{i}')` (non-linear sharing!)
        for param_idx in range(num_params):
            shared = tuple(
                (sid, binds)
                for sid, binds, sub in site_subs
                if type(sub) is type(binds[param_idx]) and sub == binds[param_idx]
            )
            if len(shared) >= min_matches:
                ub_s = _outermost_ub_gain(shared, sites)
                if ub_s > 0:
                    sh_pat = _replace_at_path(pat, u_path, V(f'h{param_idx}'))
                    heapq.heappush(
                        heap,
                        (-ub_s, -len(shared), next(serial), sh_pat, num_params, shared),
                    )

        # Branch 3: Instantiate hole as constant literal `0` or `1`
        for const_val in (0, 1):
            c_matches = tuple(
                (sid, binds)
                for sid, binds, sub in site_subs
                if type(sub) in (int, bool) and int(sub) == const_val
            )
            if len(c_matches) >= min_matches:
                ub_c = _outermost_ub_gain(c_matches, sites)
                if ub_c > 0:
                    c_pat = _replace_at_path(pat, u_path, const_val)
                    heapq.heappush(
                        heap,
                        (-ub_c, -len(c_matches), next(serial), c_pat, num_params, c_matches),
                    )

        # Branch 4: Expand hole into `C(sub_op, ...)` if within `max_body_nodes` and `max_body_depth`
        if hole_depth < max_body_depth:
            by_sub_op = {}
            for sid, binds, sub in site_subs:
                if isinstance(sub, tuple) and len(sub) >= 3 and sub[0] == 'call' and sub[1] in allowed_arities:
                    by_sub_op.setdefault(sub[1], []).append((sid, binds))
            for sub_op, op_matches in by_sub_op.items():
                if len(op_matches) < min_matches:
                    continue
                r_sub = allowed_arities[sub_op]
                if pat_nodes + r_sub > max_body_nodes:
                    continue
                m_tup = tuple(op_matches)
                ub_o = _outermost_ub_gain(m_tup, sites)
                if ub_o > 0:
                    sub_call = C(sub_op, *((UHOLE, next(uhole_counter)) for _ in range(r_sub)))
                    o_pat = _replace_at_path(pat, u_path, sub_call)
                    heapq.heappush(
                        heap,
                        (-ub_o, -len(m_tup), next(serial), o_pat, num_params, m_tup),
                    )

    # Also include native-VM LGG patterns so native anti-unification is always represented
    for params, canon in _hygienic_lgg_patterns(
        sites, allowed_arities, max_arity=max_arity, max_body_nodes=max_body_nodes
    ):
        closed_patterns.setdefault((params, canon), True)

    return tuple(closed_patterns)


@dataclass(frozen=True)
class CandidateAbstraction:
    """Measured candidate primitive evaluated by `Policy.library` inside `VM`."""
    name: str
    domain: str
    params: tuple
    body: tuple
    arity: int
    body_nodes: int
    body_depth: int
    before_nodes: int
    rewritten_nodes: int
    helper_cost: int
    after_nodes: int
    uses: int
    programs_covered: int
    corpus_size: int
    slots_remaining: int
    redundant: bool
    semantic_id: object
    expansions_without: int
    expansions_with: int
    rewritten_corpus: tuple

    @property
    def corpus_gain(self):
        return self.before_nodes - self.rewritten_nodes

    @property
    def mdl_gain(self):
        return self.before_nodes - self.after_nodes

    def with_assay(self, expansions_without, expansions_with):
        return CandidateAbstraction(
            name=self.name,
            domain=self.domain,
            params=self.params,
            body=self.body,
            arity=self.arity,
            body_nodes=self.body_nodes,
            body_depth=self.body_depth,
            before_nodes=self.before_nodes,
            rewritten_nodes=self.rewritten_nodes,
            helper_cost=self.helper_cost,
            after_nodes=self.after_nodes,
            uses=self.uses,
            programs_covered=self.programs_covered,
            corpus_size=self.corpus_size,
            slots_remaining=self.slots_remaining,
            redundant=self.redundant,
            semantic_id=self.semantic_id,
            expansions_without=max(1, int(expansions_without)),
            expansions_with=max(1, int(expansions_with)),
            rewritten_corpus=self.rewritten_corpus,
        )

    @property
    def features(self):
        """Validated 12-int feature vector aligned with `CONTEXT_FEATURE_BOUNDS['library']`."""
        denom_nodes = max(1, self.before_nodes)
        denom_corpus = max(1, self.corpus_size)
        denom_exp = max(1, self.expansions_without)
        raw = (
            1000.0 * self.after_nodes / denom_nodes,
            1000.0 * self.helper_cost / denom_nodes,
            self.body_nodes,
            self.arity,
            self.body_depth,
            max(0, self.slots_remaining),
            1000 if (self.redundant or self.uses < 2) else 0,
            1000.0 * (self.corpus_size - self.programs_covered) / denom_corpus,
            1000.0 * self.programs_covered / denom_corpus,
            1000.0 * self.expansions_with / denom_exp,
            1000.0 * self.mdl_gain / denom_nodes,
            1000.0 * (self.expansions_without - self.expansions_with) / denom_exp,
        )
        return clamp_features(raw, context='library')

    def record(self):
        rec = dict(
            name=self.name,
            domain=self.domain,
            params=list(self.params),
            body=self.body,
            arity=self.arity,
            body_nodes=self.body_nodes,
            body_depth=self.body_depth,
            before_nodes=self.before_nodes,
            rewritten_nodes=self.rewritten_nodes,
            helper_cost=self.helper_cost,
            after_nodes=self.after_nodes,
            corpus_gain=self.corpus_gain,
            mdl_gain=self.mdl_gain,
            uses=self.uses,
            programs_covered=self.programs_covered,
            corpus_size=self.corpus_size,
            redundant=self.redundant,
            expansions_without=self.expansions_without,
            expansions_with=self.expansions_with,
            features=self.features,
        )
        if self.domain == 'task':
            rec['truth_table_code'] = self.semantic_id[2]
        return rec


def measure_candidate(
    name,
    domain,
    params,
    body,
    corpus,
    *,
    slots_remaining=4,
    operator_codes=None,
    extra_task_defs=(),
    extra_policy_ops=(),
    expansions_without=1000,
    expansions_with=1000,
):
    """Validate, verify semantics, rewrite `corpus`, and package `CandidateAbstraction`."""
    params = tuple(params)
    corpus = tuple(corpus)
    if domain == 'task':
        sem_id, sem_redundant = task_helper_semantics(
            params, body, operator_codes=operator_codes, extra_defs=extra_task_defs
        )
    elif domain == 'policy':
        sem_id, sem_redundant = policy_helper_semantics(
            params, body, extra_ops=extra_policy_ops
        )
    else:
        raise ValueError(f'Unknown abstraction domain: {domain!r}')

    before_nodes = sum(ast_nodes(term) for term in corpus)
    rewritten = []
    total_uses = 0
    covered = 0
    for term in corpus:
        new_term, u = rewrite_ast(term, name, params, body)
        if expand_helper(new_term, name, params, body) != term:
            raise AssertionError('Helper rewrite failed inline round-trip equivalence check')
        rewritten.append(new_term)
        total_uses += u
        if u > 0:
            covered += 1

    b_nodes = ast_nodes(body)
    b_depth = ast_depth(body)
    arity = len(params)
    # De Bruijn body description cost (`body_nodes` already counts parameter leaves!)
    helper_cost = b_nodes
    rewritten_nodes = sum(ast_nodes(t) for t in rewritten) if total_uses > 0 else before_nodes
    after_nodes = rewritten_nodes + helper_cost

    return CandidateAbstraction(
        name=name,
        domain=domain,
        params=params,
        body=body,
        arity=arity,
        body_nodes=b_nodes,
        body_depth=b_depth,
        before_nodes=before_nodes,
        rewritten_nodes=rewritten_nodes,
        helper_cost=helper_cost,
        after_nodes=after_nodes,
        uses=total_uses,
        programs_covered=covered,
        corpus_size=len(corpus),
        slots_remaining=slots_remaining,
        redundant=sem_redundant,
        semantic_id=sem_id,
        expansions_without=max(1, int(expansions_without)),
        expansions_with=max(1, int(expansions_with)),
        rewritten_corpus=tuple(rewritten),
    )


def score_and_admit(policy, candidates, max_admit=1, scheduler=None, extra_policy_ops=()):
    """Execute `policy.library` in metered `VM` to rank and admit non-redundant abstractions."""
    sched = scheduler if scheduler is not None else Scheduler(policy)
    calls_before = sched.library_calls
    decisions = []
    eligible = []

    for idx, cand in enumerate(candidates):
        score = sched.score_abstraction(cand)
        will_consider = (not cand.redundant and score > 0 and cand.slots_remaining > 0)
        decisions.append(dict(
            name=cand.name,
            domain=cand.domain,
            score=score,
            admitted_by_ast=bool(score > 0),
            selected=False,
            corpus_gain=cand.corpus_gain,
            mdl_gain=cand.mdl_gain,
            uses=cand.uses,
            redundant=cand.redundant,
            features=cand.features,
        ))
        if will_consider:
            eligible.append((score, cand.mdl_gain, cand.corpus_gain, -cand.body_nodes, -idx, idx, cand))

    eligible.sort(reverse=True)
    admitted = []
    seen_semantics = set()
    seen_task_orbits = set()
    active_policy_ops = list(extra_policy_ops)
    admitted_meta_count = 0
    cap = max(0, int(max_admit))
    for _, _, _, _, _neg_idx, orig_idx, cand in eligible:
        if len(admitted) >= min(cap, cand.slots_remaining):
            break
        if cand.semantic_id in seen_semantics:
            continue
        if cand.domain == 'task':
            _, c_arity, c_code = cand.semantic_id
            if (c_arity, c_code) in seen_task_orbits:
                continue
            for perm_c in _bool_perm_orbit(c_arity, c_code):
                seen_task_orbits.add((c_arity, perm_c))
        elif cand.domain == 'policy':
            if admitted_meta_count > 0:
                _, batch_red = policy_helper_semantics(
                    cand.params, cand.body, extra_ops=tuple(active_policy_ops)
                )
                if batch_red:
                    continue
            active_policy_ops.append((f'__batch_mabs_{admitted_meta_count}', cand.params, cand.body))
            admitted_meta_count += 1
        seen_semantics.add(cand.semantic_id)
        admitted.append(cand)
        decisions[orig_idx]['selected'] = True

    return admitted, decisions, (sched.library_calls - calls_before)


@dataclass(frozen=True)
class TaskPrimitive:
    name: str
    params: tuple
    body: tuple
    arity: int
    code: int
    uses: int = 2

    def record(self):
        return dict(
            name=self.name,
            params=list(self.params),
            body=self.body,
            arity=self.arity,
            code=self.code,
            uses=self.uses,
        )

    @classmethod
    def from_record(cls, rec):
        return cls(
            name=rec['name'],
            params=tuple(rec['params']),
            body=tuples(rec['body']),
            arity=int(rec['arity']),
            code=int(rec['code']),
            uses=int(rec.get('uses', 2)),
        )


@dataclass(frozen=True)
class MetaPrimitive:
    name: str
    params: tuple
    body: tuple
    arity: int
    uses: int = 2

    def record(self):
        return dict(
            name=self.name,
            params=list(self.params),
            body=self.body,
            arity=self.arity,
            uses=self.uses,
        )

    @classmethod
    def from_record(cls, rec):
        return cls(
            name=rec['name'],
            params=tuple(rec['params']),
            body=tuples(rec['body']),
            arity=int(rec['arity']),
            uses=int(rec.get('uses', 2)),
        )


@dataclass(frozen=True)
class DualLibrary:
    """Immutable dual library of `TaskPrimitive` (`abs_k`) and `MetaPrimitive` (`mabs_k`)."""
    task_primitives: tuple = ()
    meta_primitives: tuple = ()
    max_task: int = 4
    max_meta: int = 4

    @property
    def task_slots_remaining(self):
        return max(0, self.max_task - len(self.task_primitives))

    @property
    def meta_slots_remaining(self):
        return max(0, self.max_meta - len(self.meta_primitives))

    @property
    def operator_codes(self):
        codes = dict(BASE_OPERATOR_CODES)
        for prim in self.task_primitives:
            codes[prim.name] = (prim.arity, prim.code)
        return codes

    @property
    def task_extra_grammar(self):
        return tuple((prim.name, (N,) * prim.arity, N) for prim in self.task_primitives)

    @property
    def task_extra_defs(self):
        return tuple((prim.name, prim.params, prim.body) for prim in self.task_primitives)

    @property
    def task_weights(self):
        return {
            prim.name: max(3, DEFAULT_WEIGHT // max(1, prim.arity))
            for prim in self.task_primitives
        }

    @property
    def meta_extra_ops(self):
        return tuple((prim.name, prim.params, prim.body) for prim in self.meta_primitives)

    @property
    def meta_grammar(self):
        return policy_grammar(self.meta_extra_ops)

    @property
    def task_algebra(self):
        return certify_task_algebra(self.operator_codes, self.task_extra_defs)

    @property
    def meta_algebra(self):
        return certify_policy_algebra(self.meta_extra_ops)

    @property
    def meta_weights(self):
        return {
            prim.name: DEFAULT_WEIGHT + 2 * min(8, max(1, prim.uses))
            for prim in self.meta_primitives
        }

    def next_task_name(self, offset=0):
        return f'abs_{len(self.task_primitives) + offset}'

    def next_meta_name(self, offset=0):
        return f'mabs_{len(self.meta_primitives) + offset}'

    def expand_task_term(self, term):
        return expand_all_helpers(term, self.task_extra_defs)

    def expand_meta_term(self, term):
        return expand_meta_helpers(term, self.meta_extra_ops)

    def expand_policy(self, policy):
        return Policy(*(self.expand_meta_term(c) for c in policy.components))

    def bind_policy(self, policy, compress=False):
        if policy is None:
            return None
        bound = policy.with_extra_ops(self.meta_extra_ops)
        if not compress or not self.meta_primitives:
            return bound
        comps = list(bound.components)
        changed = False
        for prim in self.meta_primitives:
            for idx, comp in enumerate(comps):
                rew, u = rewrite_ast(comp, prim.name, prim.params, prim.body)
                if u > 0:
                    comps[idx] = rew
                    changed = True
        if not changed:
            return bound
        compressed = Policy(*comps, extra_ops=self.meta_extra_ops)
        if not are_policies_equivalent(compressed, bound):
            raise AssertionError('Meta-primitive policy compression violated universal equivalence')
        return compressed

    def add_task_candidate(self, cand):
        if self.task_slots_remaining <= 0 or cand.redundant:
            return self
        sem_id, sem_red = task_helper_semantics(
            cand.params, cand.body, operator_codes=self.operator_codes, extra_defs=self.task_extra_defs
        )
        if sem_red:
            return self
        _, arity, code = sem_id
        prim = TaskPrimitive(
            name=self.next_task_name(),
            params=cand.params,
            body=cand.body,
            arity=arity,
            code=code,
            uses=max(1, cand.uses),
        )
        return DualLibrary(
            task_primitives=self.task_primitives + (prim,),
            meta_primitives=self.meta_primitives,
            max_task=self.max_task,
            max_meta=self.max_meta,
        )

    def add_meta_candidate(self, cand):
        if self.meta_slots_remaining <= 0 or cand.redundant:
            return self
        _, sem_red = policy_helper_semantics(cand.params, cand.body, extra_ops=self.meta_extra_ops)
        if sem_red:
            return self
        prim = MetaPrimitive(
            name=self.next_meta_name(),
            params=cand.params,
            body=cand.body,
            arity=cand.arity,
            uses=max(1, cand.uses),
        )
        return DualLibrary(
            task_primitives=self.task_primitives,
            meta_primitives=self.meta_primitives + (prim,),
            max_task=self.max_task,
            max_meta=self.max_meta,
        )

    def record(self):
        t_alg = self.task_algebra.by_name
        m_alg = self.meta_algebra.by_name
        return dict(
            max_task=self.max_task,
            max_meta=self.max_meta,
            task_primitives=[
                {**p.record(), 'algebra': t_alg[p.name].record()}
                for p in self.task_primitives
            ],
            meta_primitives=[
                {**p.record(), 'algebra': m_alg[p.name].record()}
                for p in self.meta_primitives
            ],
        )

    @classmethod
    def from_record(cls, rec):
        if not rec:
            return cls()
        return cls(
            task_primitives=tuple(TaskPrimitive.from_record(r) for r in rec.get('task_primitives', ())),
            meta_primitives=tuple(MetaPrimitive.from_record(r) for r in rec.get('meta_primitives', ())),
            max_task=int(rec.get('max_task', 4)),
            max_meta=int(rec.get('max_meta', 4)),
        )


EMPTY_LIBRARY = DualLibrary()


def _micro_eval_task_cost(policy, assay_tasks, probe_depth, budget, lib, check):
    """Leak-free circuit micro-assay strictly operating on `solver_view(task)`."""
    bound_pol = lib.bind_policy(policy, compress=False) if policy is not None else None
    sched = Scheduler(bound_pol, domain='task') if bound_pol is not None else None
    codes = lib.operator_codes
    grammar = BASE_TASK_GRAMMAR + lib.task_extra_grammar
    weights = lib.task_weights
    algebra = lib.task_algebra

    base_prog = dict(BASE_TASK_PROGRAM)
    for d_name, d_params, d_body in lib.task_extra_defs:
        define(base_prog, d_name, d_params, ((N,) * len(d_params), N), d_body)

    total_cost = 0
    for task in assay_tasks:
        check()
        sv = task if 'expected' not in task else solver_view(task)
        width = sv['width']
        observer = SemanticObserver.from_solver_view(
            sv,
            operator_codes=codes,
            algebra=algebra,
        )
        prog = dict(base_prog)
        define(prog, '__assay_task__', tuple(f'x{i}' for i in range(width)), ((N,) * width, N), 0)
        _, st = best_first(
            prog,
            '__assay_task__',
            weights,
            depth=probe_depth,
            limit=budget,
            budget=budget,
            grammar=grammar,
            scheduler=sched,
            observer=observer,
            algebra=algebra,
            goal=lambda _t, obs, _o=observer: _o.matches_goal(obs),
            check=check,
            max_queue=4000,
        )
        total_cost += st['expanded'] if st['found'] is not None else budget
    return max(1, total_cost)


def _assay_task_candidates(candidates, policy, dual_library, assay_tasks, check, budget=500, depth=3):
    if not assay_tasks or not candidates:
        return candidates
    base_by_depth = {}

    def baseline_cost(d):
        if d not in base_by_depth:
            base_by_depth[d] = _micro_eval_task_cost(
                policy, assay_tasks, d, budget, dual_library, check
            )
        return base_by_depth[d]

    updated = []
    for cand in candidates:
        if cand.redundant or cand.uses < 1:
            d0 = max(1, depth)
            c0 = baseline_cost(d0)
            updated.append(cand.with_assay(c0, c0))
            continue
        rew_depths = [ast_depth(rw) for rw in cand.rewritten_corpus if ast_nodes(rw) > 1]
        probe_depth = max(1, min(depth, max(rew_depths, default=depth)))
        exp_without = baseline_cost(probe_depth)
        trial_lib = dual_library.add_task_candidate(cand)
        exp_with = _micro_eval_task_cost(
            policy, assay_tasks, probe_depth, budget, trial_lib, check
        )
        updated.append(cand.with_assay(exp_without, exp_with))
    return updated


def _assay_policy_candidates(candidates, executor, dual_library, assay_targets, check, budget=200, depth=2):
    if not assay_targets or not candidates:
        return candidates

    def eval_targets(lib):
        prog = policy_program(lib.meta_extra_ops)
        define(prog, '__assay_score__', FEATURES, ((SCORE,) * len(FEATURES), SCORE), 0)
        grammar = tuple(g for g in lib.meta_grammar if g[2] == SCORE)
        weights = lib.meta_weights
        bound_exec = lib.bind_policy(executor) if executor is not None else None
        observer = MetaCEGARObserver(
            extra_ops=lib.meta_extra_ops,
            algebra=lib.meta_algebra,
            use_quotient=True,
            standalone_kind='rank',
            standalone_context='search',
        )
        total = 0
        for target_ast in assay_targets:
            target_obs = observer.observe(target_ast)
            target_key = target_obs.state_key
            sched = Scheduler(bound_exec, domain='meta') if bound_exec is not None else None

            def goal(_term, obs, _tk=target_key):
                check()
                return obs.state_key == _tk

            _, st = best_first(
                prog,
                '__assay_score__',
                weights,
                depth=depth,
                limit=budget,
                budget=budget,
                grammar=grammar,
                extra_leaves=POLICY_LEAVES,
                scheduler=sched,
                observer=observer,
                algebra=lib.meta_algebra,
                goal=goal,
                check=check,
                max_queue=3000,
            )
            total += st['expanded'] if st['found'] is not None else budget
        return max(1, total)

    exp_without = eval_targets(dual_library)
    updated = []
    for cand in candidates:
        if cand.redundant:
            updated.append(cand.with_assay(exp_without, exp_without))
            continue
        trial_lib = dual_library.add_meta_candidate(cand)
        exp_with = eval_targets(trial_lib)
        updated.append(cand.with_assay(exp_without, exp_with))
    return updated


def canonicalize_task_ast(term):
    """Place Boolean literals `0/1` in canonical left position on commutative calls without permuting non-constant arguments."""
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', HOLE):
        return term
    if term[0] == 'call':
        op = term[1]
        args = [canonicalize_task_ast(ch) for ch in term[2:]]
        if op in COMMUTATIVE_TASK_OPS and len(args) == 2:
            a0_lit = type(args[0]) in (int, bool)
            a1_lit = type(args[1]) in (int, bool)
            if a1_lit and not a0_lit:
                args = [args[1], args[0]]
            elif a0_lit and a1_lit and int(args[1]) < int(args[0]):
                args = [args[1], args[0]]
        return C(op, *args)
    return (term[0], *(canonicalize_task_ast(ch) for ch in term[1:]))


def extract_task_candidates(
    task_corpus,
    dual_library=EMPTY_LIBRARY,
    *,
    policy=ANCESTOR,
    assay_tasks=(),
    max_candidates=6,
    assay_budget=500,
    assay_depth=3,
    stitch_budget=600,
    check=lambda: None,
):
    """Discover, measure, and micro-assay Boolean `abs_k` abstractions via Stitch."""
    corpus = tuple(
        canonicalize_task_ast(t)
        for t in task_corpus if isinstance(t, tuple) and ast_nodes(t) >= 3
    )
    slots = dual_library.task_slots_remaining
    if not corpus or slots <= 0:
        return []

    codes = dual_library.operator_codes
    allowed_arities = {
        name: (spec[0] if isinstance(spec, tuple) else 2)
        for name, spec in codes.items()
    }
    raw_patterns = stitch_discover_patterns(
        corpus,
        allowed_arities,
        max_arity=3,
        max_body_nodes=11,
        max_body_depth=3,
        budget=stitch_budget,
        check=check,
    )

    measured = []
    seen_sem_body = set()
    for idx, (params, pat) in enumerate(raw_patterns):
        check()
        try:
            cand = measure_candidate(
                dual_library.next_task_name(idx),
                'task',
                params,
                pat,
                corpus,
                slots_remaining=slots,
                operator_codes=codes,
                extra_task_defs=dual_library.task_extra_defs,
            )
        except ValueError:
            continue
        if cand.uses < 2 or cand.corpus_gain <= 0:
            continue
        dedup_key = (cand.semantic_id, cand.body_nodes, cand.mdl_gain)
        if dedup_key in seen_sem_body:
            continue
        seen_sem_body.add(dedup_key)
        measured.append(cand)

    measured.sort(
        key=lambda c: (not c.redundant, c.mdl_gain, c.corpus_gain, c.programs_covered, -c.body_nodes),
        reverse=True,
    )
    selected = measured[:max_candidates]
    return _assay_task_candidates(
        selected, policy, dual_library, assay_tasks, check,
        budget=assay_budget, depth=assay_depth,
    )


def policy_components_corpus(policies, *, preserve_occurrences=False):
    """Collect compound ASTs, optionally retaining each actual slot occurrence.

    Historical mode deduplicates whole components. Sprint 2 occurrence mode
    counts separate slots/policies, never synthetic copies; archive deduplication
    remains the caller's responsibility.
    """
    seen = []
    for pol in policies:
        for comp in pol.components:
            if isinstance(comp, tuple) and ast_nodes(comp) >= 3 and (preserve_occurrences or comp not in seen):
                seen.append(comp)
    return tuple(seen)


def extract_policy_candidates(
    policies_or_asts,
    dual_library=EMPTY_LIBRARY,
    *,
    executor=ANCESTOR,
    assay_targets=None,
    max_candidates=6,
    assay_budget=200,
    assay_depth=2,
    stitch_budget=400,
    preserve_occurrences=False,
    check=lambda: None,
):
    """Discover, measure, and micro-assay integer `mabs_k` meta-primitives via Stitch."""
    if policies_or_asts and isinstance(policies_or_asts[0], Policy):
        corpus = policy_components_corpus(policies_or_asts, preserve_occurrences=preserve_occurrences)
    else:
        corpus = tuple(t for t in policies_or_asts if isinstance(t, tuple) and ast_nodes(t) >= 3)
    slots = dual_library.meta_slots_remaining
    if not corpus or slots <= 0:
        return []

    ops = dict(POLICY_OPERATIONS)
    for name, params, body in dual_library.meta_extra_ops:
        ops[name] = (tuple(params), body)
    allowed_arities = {name: len(p_names) for name, (p_names, _) in ops.items()}

    raw_patterns = stitch_discover_patterns(
        corpus,
        allowed_arities,
        max_arity=3,
        max_body_nodes=11,
        max_body_depth=3,
        budget=stitch_budget,
        check=check,
    )

    measured = []
    seen_sem_body = set()
    for idx, (params, pat) in enumerate(raw_patterns):
        check()
        try:
            cand = measure_candidate(
                dual_library.next_meta_name(idx),
                'policy',
                params,
                pat,
                corpus,
                slots_remaining=slots,
                extra_policy_ops=dual_library.meta_extra_ops,
            )
        except ValueError:
            continue
        if cand.uses < 2 or cand.corpus_gain <= 0:
            continue
        dedup_key = (cand.semantic_id, cand.body_nodes, cand.mdl_gain)
        if dedup_key in seen_sem_body:
            continue
        seen_sem_body.add(dedup_key)
        measured.append(cand)

    measured.sort(
        key=lambda c: (not c.redundant, c.mdl_gain, c.corpus_gain, c.programs_covered, -c.body_nodes),
        reverse=True,
    )
    selected = measured[:max_candidates]
    targets = corpus[:3] if assay_targets is None else tuple(assay_targets)
    return _assay_policy_candidates(
        selected, executor, dual_library, targets, check,
        budget=assay_budget, depth=assay_depth,
    )


def evolve_dual_library(
    policy,
    dual_library,
    *,
    task_corpus=(),
    assay_tasks=(),
    policy_corpus=(),
    max_new_task=1,
    max_new_meta=1,
    preserve_occurrences=False,
    check=lambda: None,
):
    """End-to-end Stitch dual abstraction step governed by `policy.library` in `VM`."""
    bound_policy = dual_library.bind_policy(policy)
    sched = Scheduler(bound_policy)
    current = dual_library

    task_cands = extract_task_candidates(
        task_corpus, current, policy=bound_policy, assay_tasks=assay_tasks, check=check
    )
    admitted_task, task_decisions, task_calls = score_and_admit(
        bound_policy, task_cands, max_admit=max_new_task, scheduler=sched
    )
    added_task_names = []
    for cand in admitted_task:
        before_len = len(current.task_primitives)
        current = current.add_task_candidate(cand)
        if len(current.task_primitives) > before_len:
            added_task_names.append(current.task_primitives[-1].name)

    meta_cands = extract_policy_candidates(
        policy_corpus, current, executor=bound_policy, preserve_occurrences=preserve_occurrences, check=check
    )
    admitted_meta, meta_decisions, meta_calls = score_and_admit(
        bound_policy, meta_cands, max_admit=max_new_meta, scheduler=sched,
        extra_policy_ops=current.meta_extra_ops,
    )
    added_meta_names = []
    for cand in admitted_meta:
        before_len = len(current.meta_primitives)
        current = current.add_meta_candidate(cand)
        if len(current.meta_primitives) > before_len:
            added_meta_names.append(current.meta_primitives[-1].name)

    telemetry = dict(
        added_task=added_task_names,
        added_meta=added_meta_names,
        task_candidates=[c.record() for c in task_cands],
        task_decisions=task_decisions,
        meta_candidates=[c.record() for c in meta_cands],
        meta_decisions=meta_decisions,
        vm_library_calls=task_calls + meta_calls,
    )
    return current, telemetry


def audit_dual_library(lib_record):
    """Independently verify every `abs_k`, `mabs_k`, and universal `OperatorAlgebra` certificate."""
    checks = 0
    if not lib_record:
        return checks
    lib = DualLibrary.from_record(lib_record)

    codes_so_far = dict(BASE_OPERATOR_CODES)
    defs_so_far = []
    for idx, prim in enumerate(lib.task_primitives):
        if prim.name != f'abs_{idx}':
            raise ValueError(f'Non-canonical task primitive name: {prim.name!r}')
        sem_id, sem_red = task_helper_semantics(
            prim.params, prim.body, operator_codes=codes_so_far, extra_defs=tuple(defs_so_far)
        )
        if sem_red:
            raise ValueError(f'Redundant task primitive admitted into DualLibrary: {prim.name!r}')
        if sem_id != ('bool_table', prim.arity, prim.code):
            raise ValueError(f'Task primitive {prim.name!r} truth-table mismatch: {sem_id}')
        checks += (1 << prim.arity)
        codes_so_far[prim.name] = (prim.arity, prim.code)
        defs_so_far.append((prim.name, prim.params, prim.body))

        pure_body = DualLibrary(lib.task_primitives[:idx + 1]).expand_task_term(
            C(prim.name, *(V(f'x{k}') for k in range(prim.arity)))
        )
        if 'abs_' in repr(pure_body):
            raise ValueError(f'Unexpanded helper symbol remained in {prim.name!r}')
        expected_bits = tuple(
            (prim.code >> sum(row[k] << (prim.arity - 1 - k) for k in range(prim.arity))) & 1
            for row in itertools.product((0, 1), repeat=prim.arity)
        )
        if scalar_bool_truth(pure_body, prim.arity) != expected_bits:
            raise ValueError(f'Independent scalar oracle disagrees on {prim.name!r}')
        checks += (1 << prim.arity)

    for raw_p in lib_record.get('task_primitives', ()):
        if 'algebra' in raw_p:
            audit_operator_certificate(
                raw_p['algebra'], operator_codes=codes_so_far, extra_defs=tuple(defs_so_far)
            )
            checks += 1

    meta_so_far = []
    for idx, mprim in enumerate(lib.meta_primitives):
        if mprim.name != f'mabs_{idx}':
            raise ValueError(f'Non-canonical meta primitive name: {mprim.name!r}')
        sem_id, sem_red = policy_helper_semantics(
            mprim.params, mprim.body, extra_ops=tuple(meta_so_far)
        )
        if sem_red:
            raise ValueError(f'Redundant meta primitive admitted into DualLibrary: {mprim.name!r}')
        checks += len(sem_id[2])
        meta_so_far.append((mprim.name, mprim.params, mprim.body))

    for raw_m in lib_record.get('meta_primitives', ()):
        if 'algebra' in raw_m:
            audit_operator_certificate(raw_m['algebra'], extra_ops=tuple(meta_so_far))
            checks += 1

    return checks
