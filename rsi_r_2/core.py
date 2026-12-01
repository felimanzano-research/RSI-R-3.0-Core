"""Core AST constructors, domain/policy primitives, and formal state-space contracts.

Establishes a single portable source of truth for:
  1. Immutable S-expression AST constructors and typed-hole structural operations.
  2. Canonical Boolean circuit primitives (`op_and`, `op_or`, `op_xor`, `op_diff`)
     and independent scalar truth-table evaluation.
  3. Canonical integer policy primitives (`p_add`, `p_sub`, `p_min`, `p_max`, `p_ifpos`)
     closed over `SCORE_BOUNDS = (-CAP, CAP)`, with independent scalar evaluation
     and strict AST validation.
  4. Formal feature-domain contracts (`FEATURE_BOUNDS` and `CONTEXT_FEATURE_BOUNDS`)
     shared identically between runtime feature emission and symbolic `QF_LIA` proofs.
  5. Minimal native VM kernel (`CORE_PROGRAM`: `lgg` and `resolve_grammar`).
"""
from resource_meter import charge
from dataclasses import dataclass
from functools import lru_cache
import itertools

from vm import VM

HOLE = '__typed_hole__'
N = 'Nat'
B = 'Bool'
A = 'Any'
SCORE = 'Score'
BUNDLE = 'PolicyBundle'

DEFAULT_WEIGHT = 8
CAP = 1_000_000
SCORE_BOUNDS = (-CAP, CAP)
MAX_COMPONENT_NODES = 63
MAX_META_OP_NODES = 31

FEATURES = (
    'cost', 'bound', 'nodes', 'holes', 'depth', 'remaining',
    'refuted', 'undecided', 'matched', 'residual', 'gain', 'ready_holes',
)
FEATURE_INDEX = {name: idx for idx, name in enumerate(FEATURES)}

# Universal sound envelope across all 6 policy component contexts
FEATURE_BOUNDS = {
    'cost': (0, CAP),
    'bound': (0, CAP),
    'nodes': (1, 4096),
    'holes': (0, 256),
    'depth': (0, 64),
    'remaining': (0, 64),
    'refuted': (0, CAP),
    'undecided': (0, 1000),
    'matched': (0, 1000),
    'residual': (0, CAP),
    'gain': (-CAP, CAP),
    'ready_holes': (-CAP, 1000),
}
FEATURE_BOUNDS_TUPLE = tuple(FEATURE_BOUNDS[name] for name in FEATURES)

CONTEXT_FEATURE_BOUNDS = {
    'universal': dict(FEATURE_BOUNDS),
    'search': {**FEATURE_BOUNDS, 'ready_holes': (0, 1000)},
    'hole': {
        **FEATURE_BOUNDS,
        'cost': (0, 256),
        'gain': (0, 256),
        'ready_holes': (0, 1000),
    },
    'library': {
        **FEATURE_BOUNDS,
        'nodes': (3, MAX_META_OP_NODES),
        'holes': (1, 3),
        'ready_holes': (-CAP, 1000),
    },
    'hindsight': {
        **FEATURE_BOUNDS,
        'cost': (0, 1000),
        'bound': (0, 10000),
        'ready_holes': (0, 1000),
    },
}


def clamp_int(value, lo, hi):
    """Clamp `value` to closed integer interval `[lo, hi]`."""
    iv = int(value)
    if iv < lo:
        return lo
    if iv > hi:
        return hi
    return iv


_CONTEXT_BOUNDS_TUPLES = {
    ctx: tuple(bmap[name] for name in FEATURES)
    for ctx, bmap in CONTEXT_FEATURE_BOUNDS.items()
}


def clamp_features(raw_values, context='universal'):
    """Project a 12-element numeric sequence into exact integer `CONTEXT_FEATURE_BOUNDS`."""
    if len(raw_values) != 12:
        raise ValueError(f'Expected 12 features, got {len(raw_values)}')
    charge('obs_ops', len(raw_values))
    bt = _CONTEXT_BOUNDS_TUPLES[context]
    out = []
    for idx in range(12):
        val = raw_values[idx]
        iv = val if type(val) is int else int(round(val))
        lo, hi = bt[idx]
        out.append(lo if iv < lo else (hi if iv > hi else iv))
    return tuple(out)


def validate_feature_vector(vec, context='universal'):
    """Verify `vec` is a 12-tuple of strict `int` values inside `CONTEXT_FEATURE_BOUNDS`."""
    if not isinstance(vec, tuple) or len(vec) != len(FEATURES):
        raise ValueError(f'Feature vector must be a {len(FEATURES)}-tuple')
    charge('obs_ops', len(vec))
    bounds = CONTEXT_FEATURE_BOUNDS[context]
    for name, val in zip(FEATURES, vec):
        if type(val) is not int:
            raise ValueError(f'Feature {name!r} must be strict int, got {type(val).__name__}')
        lo, hi = bounds[name]
        if not (lo <= val <= hi):
            raise ValueError(f'Feature {name}={val} outside bounds [{lo}, {hi}] for context={context!r}')
    return vec


# Concise S-expression AST constructors
Q = lambda x: ('q', x)
V = lambda x: ('v', x)
C = lambda n, *a: ('call', n, *a)
L = lambda n, v, b: ('let', n, v, b)
I = lambda c, a, b: ('if', c, a, b)
T = lambda *a: ('tuple', *a)
M = lambda n, x, b: ('map', n, x, b)
F = lambda n, x, b: ('filter', n, x, b)
D = lambda z, x, xs, init, b: ('fold', z, x, xs, init, b)
G = lambda x, i: ('get', x, i)
E = lambda k, *a: (k, *a)


def define(program, name, params, sig, body):
    param_tuple = tuple(params.split()) if isinstance(params, str) else tuple(params)
    program[name] = ('def', param_tuple, sig, body)
    return program[name]


def tuples(value):
    """Recursively convert JSON lists into immutable tuples."""
    return tuple(map(tuples, value)) if isinstance(value, list) else value


def ast_nodes(term):
    """Count AST nodes (`1` for literals, variables, quotes, and typed holes)."""
    charge("obs_ops")
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', HOLE):
        return 1
    start = 2 if term[0] in ('call', 'partial') else 1
    return 1 + sum(ast_nodes(child) for child in term[start:])


def ast_depth(term):
    """Compute nested call depth (`0` for leaves and typed holes)."""
    charge("obs_ops")
    if not isinstance(term, tuple) or not term or term[0] in ('v', 'q', HOLE):
        return 0
    start = 2 if term[0] in ('call', 'partial') else 1
    children = term[start:]
    return 1 + max((ast_depth(child) for child in children), default=0)


def is_ground_term(term):
    """Return `True` iff `term` contains no unfilled `HOLE` nodes."""
    charge("obs_ops")
    if not isinstance(term, tuple) or not term:
        return True
    tag = term[0]
    if tag == HOLE:
        return False
    if tag in ('v', 'q'):
        return True
    start = 2 if tag in ('call', 'partial') else 1
    return all(is_ground_term(child) for child in term[start:])


def free_vars(term):
    """Return ordered tuple of distinct variable names referenced in `term`."""
    charge("obs_ops")
    seen = []

    def walk(node):
        charge("obs_ops")
        if not isinstance(node, tuple) or not node or node[0] in ('q', HOLE):
            return
        if node[0] == 'v':
            if node[1] not in seen:
                seen.append(node[1])
            return
        start = 2 if node[0] in ('call', 'partial') else 1
        for child in node[start:]:
            walk(child)

    walk(term)
    return tuple(seen)


def first_hole(term, path=()):
    """Locate the first `(path, expected_type, remaining_depth)` hole in pre-order."""
    charge("obs_ops")
    if isinstance(term, tuple) and term:
        if term[0] == HOLE:
            return path, term[1], term[2]
        if term[0] in ('v', 'q'):
            return None
        start = 2 if term[0] in ('call', 'partial') else 1
        for idx in range(start, len(term)):
            found = first_hole(term[idx], path + (idx,))
            if found is not None:
                return found
    return None


def holes(term, path=()):
    """Return all `(path, expected_type, remaining_depth)` holes in pre-order."""
    charge("obs_ops")
    if not isinstance(term, tuple) or not term:
        return ()
    if term[0] == HOLE:
        return ((path, term[1], term[2]),)
    if term[0] in ('v', 'q'):
        return ()
    start = 2 if term[0] in ('call', 'partial') else 1
    out = []
    for idx in range(start, len(term)):
        out.extend(holes(term[idx], path + (idx,)))
    return tuple(out)


def hole_paths(term, prefix=()):
    """Return tuple of index-path tuples for every `HOLE` in `term`."""
    charge("obs_ops")
    return tuple(path for path, _, _ in holes(term, prefix))


def paths(term, path=()):
    """Yield every editable subtree path in `term` (root plus call arguments)."""
    charge("obs_ops")
    yield path
    if isinstance(term, tuple) and term and term[0] == 'call':
        for idx, child in enumerate(term[2:], 2):
            yield from paths(child, path + (idx,))


def replace(term, path, replacement):
    """Return a copy of `term` with the subtree at `path` replaced by `replacement`."""
    charge("obs_ops")
    if not path:
        return replacement
    head, *tail = path
    return (*term[:head], replace(term[head], tail, replacement), *term[head + 1:])


# Minimal self-contained native VM program: structural anti-unification (`lgg`)
# and parametric type matching/resolution (`resolve_grammar`).
CORE_PROGRAM = {}

_fresh = C('fresh_type', V('a'), V('b'), V('seen'))
_merge = D(
    'acc', 'ab', E('zip', V('a'), V('b')), T(Q(()), V('seen')),
    L(
        'z', C('lgg', G(V('ab'), 0), G(V('ab'), 1), G(V('acc'), 1)),
        T(E('cat', G(V('acc'), 0), T(G(V('z'), 0))), G(V('z'), 1)),
    ),
)
_same_len = I(E('eq', E('len', V('a')), E('len', V('b'))), _merge, _fresh)
_both_tuple = I(E('all', T(E('is_tuple', V('a')), E('is_tuple', V('b')))), _same_len, _fresh)
_known_pair = I(
    E('has', V('seen'), T(V('a'), V('b'))),
    T(E('lookup', V('seen'), T(V('a'), V('b')), 0), V('seen')),
    _both_tuple,
)
define(
    CORE_PROGRAM, 'lgg', 'a b seen', ((A, A, A), A),
    I(E('eq', V('a'), V('b')), T(V('a'), V('seen')), _known_pair),
)
define(
    CORE_PROGRAM, 'fresh_type', 'a b seen', ((A, A, A), A),
    L(
        'z', T(Q('var'), E('len', E('keys', V('seen')))),
        T(V('z'), E('put', V('seen'), T(V('a'), V('b')), V('z'))),
    ),
)

define(
    CORE_PROGRAM, 'isvar', 't', ((A,), B),
    I(
        E('is_tuple', V('t')),
        I(E('eq', E('len', V('t')), 2), E('eq', G(V('t'), 0), Q('var')), False),
        False,
    ),
)
_fail_match = T(False, V('env'))
_var_match = I(
    E('has', V('env'), V('pat')),
    T(E('eq', E('lookup', V('env'), V('pat'), 0), V('actual')), V('env')),
    T(True, E('put', V('env'), V('pat'), V('actual'))),
)
_walk_match = D(
    'acc', 'ab', E('zip', V('pat'), V('actual')), T(True, V('env')),
    I(G(V('acc'), 0), C('match_type', G(V('ab'), 0), G(V('ab'), 1), G(V('acc'), 1)), V('acc')),
)
_struct_match = I(
    E('all', T(E('is_tuple', V('pat')), E('is_tuple', V('actual')))),
    I(E('eq', E('len', V('pat')), E('len', V('actual'))), _walk_match, _fail_match),
    _fail_match,
)
define(
    CORE_PROGRAM, 'match_type', 'pat actual env', ((A, A, A), A),
    I(C('isvar', V('pat')), _var_match, I(E('eq', V('pat'), V('actual')), T(True, V('env')), _struct_match)),
)
define(
    CORE_PROGRAM, 'subst_type', 't env', ((A, A), A),
    I(
        C('isvar', V('t')),
        E('lookup', V('env'), V('t'), Q(('unbound',))),
        I(E('is_tuple', V('t')), M('z', V('t'), C('subst_type', V('z'), V('env'))), V('t')),
    ),
)
define(
    CORE_PROGRAM, 'bound_type', 't', ((A,), B),
    I(
        E('eq', V('t'), Q(('unbound',))),
        False,
        I(E('is_tuple', V('t')), E('all', M('z', V('t'), C('bound_type', V('z')))), True),
    ),
)
define(
    CORE_PROGRAM, 'resolve_out', 'p ty', ((A, A), A),
    L(
        'm', C('match_type', G(V('p'), 2), V('ty'), E('dict')),
        I(
            G(V('m'), 0),
            L(
                'args', C('subst_type', G(V('p'), 1), G(V('m'), 1)),
                I(C('bound_type', V('args')), T(T(G(V('p'), 0), V('args'), V('ty'))), Q(())),
            ),
            Q(()),
        ),
    ),
)
define(
    CORE_PROGRAM, 'resolve_grammar', 'gr ty', ((A, A), A),
    D('acc', 'p', V('gr'), Q(()), E('cat', V('acc'), C('resolve_out', V('p'), V('ty')))),
)


@lru_cache(None)
def resolved(prods, ty):
    """Resolve productions matching output type `ty` via native `CORE_PROGRAM`."""
    candidates = tuple(
        prod for prod in prods
        if prod[2] == ty or (isinstance(prod[2], tuple) and prod[2])
    )
    if not candidates:
        return ()
    vm = VM(compiled=True, profile=False)
    return vm.call(CORE_PROGRAM, 'resolve_grammar', candidates, ty)


def clear_caches():
    """Clear memoized grammar resolutions."""
    resolved.cache_clear()


# Canonical Object-Domain Boolean Primitives (`op_and`, `op_or`, `op_xor`, `op_diff`)
BASE_OPERATOR_CODES = {
    'op_and': 8,   # 0b1000: a & b
    'op_or': 14,   # 0b1110: a | b
    'op_xor': 6,   # 0b0110: a ^ b
    'op_diff': 4,  # 0b0100: a & ~b
}

BASE_TASK_GRAMMAR = tuple(
    (name, (N, N), N) for name in ('op_and', 'op_or', 'op_xor', 'op_diff')
)

BASE_TASK_PROGRAM = dict(CORE_PROGRAM)
define(BASE_TASK_PROGRAM, 'op_and', ('a', 'b'), ((N, N), N), E('band', V('a'), V('b')))
define(BASE_TASK_PROGRAM, 'op_or', ('a', 'b'), ((N, N), N), E('bor', V('a'), V('b')))
define(BASE_TASK_PROGRAM, 'op_xor', ('a', 'b'), ((N, N), N), E('bxor', V('a'), V('b')))
define(BASE_TASK_PROGRAM, 'op_diff', ('a', 'b'), ((N, N), N), E('band', V('a'), E('bnot', V('b'))))


def scalar_bool_eval(term, values):
    """Independent scalar Boolean interpreter over pure `op_*` expressions."""
    charge("obs_ops")
    if type(term) in (int, bool):
        return 1 if int(term) else 0
    if term[0] == 'v':
        return int(values[int(term[1][1:])])
    left = scalar_bool_eval(term[2], values)
    right = scalar_bool_eval(term[3], values)
    op_name = term[1]
    if op_name == 'op_and':
        return left & right
    if op_name == 'op_or':
        return left | right
    if op_name == 'op_xor':
        return left ^ right
    if op_name == 'op_diff':
        return left & (1 - right)
    raise ValueError(f'Unsupported pure Boolean operator: {op_name!r}')


def scalar_bool_truth(term, width):
    """Exhaustive scalar truth table over `{0, 1}^width`."""
    return tuple(
        scalar_bool_eval(term, row)
        for row in itertools.product((0, 1), repeat=width)
    )


# Canonical Meta-Policy Primitives (`p_add`, `p_sub`, `p_min`, `p_max`, `p_ifpos`)
def _bounded_ast(expr):
    return E('max', T(-CAP, E('min', T(CAP, expr))))


POLICY_OPERATIONS = {
    'p_add': (('a', 'b'), _bounded_ast(E('add', V('a'), V('b')))),
    'p_sub': (('a', 'b'), _bounded_ast(E('sub', V('a'), V('b')))),
    'p_min': (('a', 'b'), E('min', T(V('a'), V('b')))),
    'p_max': (('a', 'b'), E('max', T(V('a'), V('b')))),
    'p_ifpos': (('a', 'b', 'c'), I(E('lt', 0, V('a')), V('b'), V('c'))),
}

POLICY_BASE_GRAMMAR = tuple(
    (name, (SCORE,) * len(params), SCORE)
    for name, (params, _) in POLICY_OPERATIONS.items()
)
POLICY_LEAVES = ((0, SCORE), (1, SCORE))

POLICY_KERNEL_PROGRAM = dict(CORE_PROGRAM)
for _op_name, (_params, _body) in POLICY_OPERATIONS.items():
    define(POLICY_KERNEL_PROGRAM, _op_name, _params, ((SCORE,) * len(_params), SCORE), _body)


def policy_ops_dict(extra_ops=()):
    """Merge base `POLICY_OPERATIONS` with topological `extra_ops` (`(name, params, body)`)."""
    merged = dict(POLICY_OPERATIONS)
    for name, params, body in extra_ops:
        merged[name] = (tuple(params), body)
    return merged


def validate_policy_ast(term, limit=MAX_COMPONENT_NODES, extra_ops=(), allowed_vars=FEATURES):
    """Validate that `term` belongs to the total bounded-integer `Score` fragment."""
    charge("obs_ops")
    var_set = set(allowed_vars)
    ops = {}
    for name, (params, _) in POLICY_OPERATIONS.items():
        ops[name] = len(params)

    for name, params, op_body in extra_ops:
        param_tuple = tuple(params)
        if not (1 <= len(param_tuple) <= 3) or len(set(param_tuple)) != len(param_tuple):
            raise ValueError(f'Invalid meta-op parameters for {name!r}')
        if name in ops:
            raise ValueError(f'Duplicate meta-op name: {name!r}')
        validate_policy_ast(
            op_body,
            limit=MAX_META_OP_NODES,
            extra_ops=(),
            allowed_vars=param_tuple,
        ) if not ops else _validate_score_tree(op_body, set(param_tuple), ops, MAX_META_OP_NODES)
        ops[name] = len(param_tuple)

    _validate_score_tree(term, var_set, ops, limit)


def _validate_score_tree(term, var_set, op_arities, limit):
    def visit(node):
        charge("obs_ops")
        if type(node) is int and node in (0, 1):
            return
        if not isinstance(node, tuple) or not node:
            raise ValueError(f'Invalid policy literal: {node!r}')
        if len(node) == 2 and node[0] == 'v' and node[1] in var_set:
            return
        if (len(node) >= 3 and node[0] == 'call' and node[1] in op_arities
                and len(node) - 2 == op_arities[node[1]]):
            for child in node[2:]:
                visit(child)
            return
        raise ValueError(f'Policy term outside total typed fragment: {node!r}')

    visit(term)
    if ast_nodes(term) > limit:
        raise ValueError(f'Policy AST size {ast_nodes(term)} exceeds limit {limit}')


def eval_policy_scalar(term, env, extra_ops=()):
    """Independent pure-Python scalar evaluator for `Score` ASTs (`[-CAP, CAP]`-closed)."""
    helper_map = {name: (tuple(params), body) for name, params, body in extra_ops}

    def eval_node(node, local_env):
        charge("obs_ops")
        if type(node) is int and node in (0, 1):
            return node
        if isinstance(node, tuple) and node:
            if node[0] == 'v':
                val = int(local_env[node[1]])
                return clamp_int(val, -CAP, CAP)
            if node[0] == 'call':
                op_name = node[1]
                args = [eval_node(child, local_env) for child in node[2:]]
                if op_name == 'p_add':
                    return clamp_int(args[0] + args[1], -CAP, CAP)
                if op_name == 'p_sub':
                    return clamp_int(args[0] - args[1], -CAP, CAP)
                if op_name == 'p_min':
                    return args[0] if args[0] < args[1] else args[1]
                if op_name == 'p_max':
                    return args[0] if args[0] > args[1] else args[1]
                if op_name == 'p_ifpos':
                    return args[1] if args[0] > 0 else args[2]
                if op_name in helper_map:
                    h_params, h_body = helper_map[op_name]
                    return eval_node(h_body, dict(zip(h_params, args)))
        raise ValueError(f'Cannot evaluate invalid policy node: {node!r}')

    return eval_node(term, env)


@dataclass(frozen=True)
class TermObservation:
    """Unified structural and partial-semantic observation of a candidate AST."""
    size: int
    pending: tuple
    state_key: object
    can0: int
    can1: int
    refuted: int
    undecided: int
    matched: int
    residual: int
    gain: int
    ready_holes: int
    hole_metrics: tuple


def candidate_features(obs, accumulated_cost, lower_bound):
    """Project `TermObservation` and PCFG bounds onto a validated 12-int `FEATURES` vector."""
    charge("obs_ops", len(FEATURES))
    pending = obs.pending
    raw = (
        1000.0 * (accumulated_cost + lower_bound),
        1000.0 * lower_bound,
        obs.size,
        len(pending),
        max((len(path) for path, _, _ in pending), default=0),
        max((rem for _, _, rem in pending), default=0),
        obs.refuted,
        obs.undecided,
        obs.matched,
        obs.residual,
        obs.gain,
        obs.ready_holes,
    )
    return clamp_features(raw, context='search')


class StructuralObserver:
    """Domain-agnostic single-pass observer with optional symmetric-key canonicalization."""

    has_goal_semantics = False

    def __init__(self, state_key_fn=None, algebra=None, use_symmetric_quotient=False):
        self.state_key_fn = state_key_fn
        self.algebra = algebra
        self.use_symmetric_quotient = bool(use_symmetric_quotient and algebra is not None)

    def observe(self, term, parent_obs=None):
        size, pending, sym_key = self._walk(term, ())
        if self.state_key_fn is not None:
            skey = self.state_key_fn(term)
        elif self.use_symmetric_quotient:
            skey = sym_key
        else:
            skey = None
        return TermObservation(
            size=size,
            pending=tuple(pending),
            state_key=skey,
            can0=0,
            can1=0,
            refuted=0,
            undecided=0,
            matched=0,
            residual=0,
            gain=0,
            ready_holes=0,
            hole_metrics=tuple((0, 0, 0, 0, 0, 0) for _ in pending),
        )

    def _walk(self, term, path):
        charge("obs_ops")
        if not isinstance(term, tuple) or not term:
            return 1, (), (type(term).__name__, term)
        tag = term[0]
        if tag == HOLE:
            return 1, ((path, term[1], term[2]),), term
        if tag in ('v', 'q'):
            return 1, (), term
        total = 1
        pending = []
        child_keys = []
        start = 2 if tag in ('call', 'partial') else 1
        for idx in range(start, len(term)):
            sz, hs, ck = self._walk(term[idx], path + (idx,))
            total += sz
            if hs:
                pending.extend(hs)
            child_keys.append(ck)
        ck_tuple = tuple(child_keys)
        if tag == 'call' and self.use_symmetric_quotient:
            ck_tuple = self.algebra.canonicalize_child_keys(term[1], ck_tuple)
        sym_key = (tag, term[1], *ck_tuple) if tag in ('call', 'partial') else (tag, *ck_tuple)
        return total, pending, sym_key
