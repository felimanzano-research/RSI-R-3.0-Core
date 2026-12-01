"""Goal-conditioned 6-component executable policies with universal CEGAR equivalence (Subpoint 3.2).

Defines `policy_bundle(queue, hole, prune, library, hindsight, meta_queue)`:
  0 `queue`:      Object-level circuit-search priority (`priority`).
  1 `hole`:       Typed hole selection (`hole_select`).
  2 `prune`:      Goal-conditioned two-tier safe deferral / refuted pruning (`prune_gate > 0`).
  3 `library`:    Abstraction scoring and economic admission (`library_score > 0`, `argmax`).
  4 `hindsight`:  Counterfactual trace-conflict curation (`hindsight_score >= 0`, `argmax`).
  5 `meta_queue`: Meta-level policy-search priority (`meta_priority`).

Integrates directly with `BundleQuotientArena` (`meta_cegar.py`) so policy
equivalence and mutation classification (`identical`, `object_only`, `meta_only`,
`joint`) are decided universally over `CONTEXT_FEATURE_BOUNDS` with zero static-probe
blind spots.
"""
from dataclasses import dataclass
import hashlib

from vm import VM
from core import (
    BUNDLE, C, FEATURES, HOLE, MAX_COMPONENT_NODES, MAX_META_OP_NODES,
    POLICY_BASE_GRAMMAR, POLICY_KERNEL_PROGRAM, POLICY_LEAVES,
    POLICY_OPERATIONS, SCORE, T, V, ast_nodes, candidate_features,
    clamp_features, define, paths, replace, tuples, validate_policy_ast,
)
from meta_cegar import BUNDLE_SLOT_SPECS, BundleQuotientArena

BUNDLE_ARITY = len(BUNDLE_SLOT_SPECS)
SLOT_NAMES = tuple(spec[0] for spec in BUNDLE_SLOT_SPECS)
DEFAULT_META_QUEUE = V('cost')

GRAMMAR = POLICY_BASE_GRAMMAR + (('policy_bundle', (SCORE,) * BUNDLE_ARITY, BUNDLE),)
LEAVES = POLICY_LEAVES

POLICY_PROGRAM = dict(POLICY_KERNEL_PROGRAM)
define(
    POLICY_PROGRAM,
    'policy_bundle',
    SLOT_NAMES,
    ((SCORE,) * BUNDLE_ARITY, BUNDLE),
    T(*(V(name) for name in SLOT_NAMES)),
)


def policy_grammar(extra_ops=()):
    """Return typed policy grammar augmented with learned meta-primitives (`mabs_k`)."""
    learned = tuple(
        (name, (SCORE,) * len(params), SCORE)
        for name, params, _ in extra_ops
    )
    return POLICY_BASE_GRAMMAR + learned + (('policy_bundle', (SCORE,) * BUNDLE_ARITY, BUNDLE),)


def expand_single_meta_helper(term, call_name, params, body):
    """Inline one `(call_name, params, body)` meta-operation throughout `term`."""
    param_tuple = tuple(params)

    def subst(pat, env):
        if not isinstance(pat, tuple) or not pat:
            return pat
        if pat[0] == 'v' and pat[1] in env:
            return env[pat[1]]
        if pat[0] in ('call', 'partial'):
            return (pat[0], pat[1], *(subst(child, env) for child in pat[2:]))
        return (pat[0], *(subst(child, env) for child in pat[1:]))

    def rec(node):
        if not isinstance(node, tuple) or not node or node[0] in ('v', 'q', HOLE):
            return node
        if node[0] == 'call':
            expanded_args = tuple(rec(child) for child in node[2:])
            if node[1] == call_name:
                if len(expanded_args) != len(param_tuple):
                    raise ValueError(f'Meta helper {call_name!r} arity mismatch during inline expansion')
                return subst(body, dict(zip(param_tuple, expanded_args)))
            return ('call', node[1], *expanded_args)
        if node[0] == 'partial':
            return ('partial', node[1], *(rec(child) for child in node[2:]))
        return (node[0], *(rec(child) for child in node[1:]))

    return rec(term)


def expand_meta_helpers(term, extra_ops=()):
    """Inline all `(name, params, body)` meta-helpers in reverse topological order."""
    current = term
    for name, params, body in reversed(tuple(extra_ops)):
        current = expand_single_meta_helper(current, name, params, body)
    return current


@dataclass(frozen=True)
class Policy:
    """Immutable 6-AST executable policy with optional learned meta-operations."""
    queue: object
    hole: object = 0
    prune: object = 0
    library: object = 0
    hindsight: object = 0
    meta_queue: object = DEFAULT_META_QUEUE
    extra_ops: tuple = ()

    def __post_init__(self):
        norm_ops = []
        for name, params, op_body in self.extra_ops:
            p_tuple = tuple(params)
            b_tuple = tuples(op_body)
            validate_policy_ast(
                b_tuple,
                limit=MAX_META_OP_NODES,
                extra_ops=tuple(norm_ops),
                allowed_vars=p_tuple,
            )
            if name in POLICY_OPERATIONS or any(name == prev[0] for prev in norm_ops):
                raise ValueError(f'Duplicate meta-op name: {name!r}')
            norm_ops.append((name, p_tuple, b_tuple))
        object.__setattr__(self, 'extra_ops', tuple(norm_ops))

        for comp in self.components:
            validate_policy_ast(comp, limit=MAX_COMPONENT_NODES, extra_ops=self.extra_ops)

    @property
    def components(self):
        return (
            self.queue,
            self.hole,
            self.prune,
            self.library,
            self.hindsight,
            self.meta_queue,
        )

    @property
    def object_components(self):
        """First-order circuit-search components `(queue, hole, prune)`."""
        return (self.queue, self.hole, self.prune)

    @property
    def meta_components(self):
        """Second-order self-improvement components `(library, hindsight, meta_queue)`."""
        return (self.library, self.hindsight, self.meta_queue)

    @property
    def body(self):
        return C('policy_bundle', *self.components)

    @property
    def key(self):
        return hashlib.sha256(repr((self.body, self.extra_ops)).encode('utf-8')).hexdigest()[:16]

    def expanded_components(self):
        """Return 6-tuple of pure base-primitive ASTs after inlining `extra_ops`."""
        if not self.extra_ops:
            return self.components
        return tuple(expand_meta_helpers(c, self.extra_ops) for c in self.components)

    def with_extra_ops(self, extra_ops):
        extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        if extra_ops == self.extra_ops:
            return self
        return Policy(*self.components, extra_ops=extra_ops)

    def record(self):
        rec = dict(
            id=self.key,
            body=self.body,
            queue=self.queue,
            hole=self.hole,
            prune=self.prune,
            library=self.library,
            hindsight=self.hindsight,
            meta_queue=self.meta_queue,
            nodes=ast_nodes(self.body),
        )
        if self.extra_ops:
            rec['extra_ops'] = [
                dict(name=n, params=list(ps), body=b) for n, ps, b in self.extra_ops
            ]
        return rec

    @classmethod
    def from_record(cls, rec, fallback_extra_ops=()):
        raw_ops = rec.get('extra_ops')
        if raw_ops:
            extra_ops = tuple(
                (item['name'], tuple(item['params']), tuples(item['body']))
                if isinstance(item, dict) else (item[0], tuple(item[1]), tuples(item[2]))
                for item in raw_ops
            )
        else:
            extra_ops = fallback_extra_ops
        return cls.from_body(rec['body'], extra_ops=extra_ops)

    @classmethod
    def from_body(cls, body, extra_ops=()):
        body = tuples(body)
        extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        if (isinstance(body, tuple)
                and len(body) == BUNDLE_ARITY + 2
                and body[:2] == ('call', 'policy_bundle')):
            return cls(*body[2:], extra_ops=extra_ops)
        raise ValueError('Invalid PolicyBundle AST')


ANCESTOR = Policy(V('cost'), 0, 0, 0, 0, V('cost'))
MDL_REFERENCE_POLICY = Policy(
    V('cost'), 0, 0, C('p_ifpos', V('refuted'), 0, V('gain')), 0, V('cost')
)
OCCAM_SEMANTIC_POLICY = Policy(
    queue=C('p_sub', C('p_add', V('cost'), V('residual')), V('matched')),
    hole=C('p_sub', 0, V('remaining')),
    prune=V('refuted'),
    library=C('p_ifpos', V('refuted'), 0, V('gain')),
    hindsight=0,
    meta_queue=V('cost'),
)


def policy_program(extra_ops=()):
    """Return VM program dictionary for `candidate_policy` meta-search."""
    prog = dict(POLICY_PROGRAM)
    for name, params, op_body in extra_ops:
        define(prog, name, params, ((SCORE,) * len(params), SCORE), op_body)
    define(prog, 'candidate_policy', FEATURES, ((SCORE,) * len(FEATURES), BUNDLE), ANCESTOR.body)
    return prog


class Scheduler:
    """Metered VM executor for all 6 policy components across `task` and `meta` domains."""

    def __init__(self, policy, domain='task'):
        if domain not in ('task', 'meta'):
            raise ValueError(f'Unknown scheduler domain: {domain!r}')
        self.policy = policy
        self.domain = domain
        self._priority_entry = 'meta_priority' if domain == 'meta' else 'priority'
        sig = ((SCORE,) * len(FEATURES), SCORE)

        self.program = dict(POLICY_PROGRAM)
        for name, params, op_body in policy.extra_ops:
            define(self.program, name, params, ((SCORE,) * len(params), SCORE), op_body)
        self.program.update(
            priority=('def', FEATURES, sig, policy.queue),
            hole_select=('def', FEATURES, sig, policy.hole),
            prune_gate=('def', FEATURES, sig, policy.prune),
            library_score=('def', FEATURES, sig, policy.library),
            hindsight_score=('def', FEATURES, sig, policy.hindsight),
            meta_priority=('def', FEATURES, sig, policy.meta_queue),
        )
        self.vm = VM(compiled=True, profile=False, fuel=10_000)
        self.calls = 0
        self.priority_calls = 0
        self.meta_priority_calls = 0
        self.hole_calls = 0
        self.prune_calls = 0
        self.library_calls = 0
        self.hindsight_calls = 0

    def _eval(self, entry, features):
        # Local safety fuel only: VM._tick charges the shared generation ledger.
        self.vm.steps = 0
        self.calls += 1
        return self.vm.call(self.program, entry, *features)

    def should_prune_features(self, features):
        self.prune_calls += 1
        return self._eval('prune_gate', clamp_features(features, context='search')) > 0

    def priority_features(self, features):
        self.priority_calls += 1
        if self.domain == 'meta':
            self.meta_priority_calls += 1
        return self._eval(self._priority_entry, clamp_features(features, context='search'))

    def task_priority_features(self, features):
        self.priority_calls += 1
        return self._eval('priority', clamp_features(features, context='search'))

    def meta_priority_features(self, features):
        self.priority_calls += 1
        self.meta_priority_calls += 1
        return self._eval('meta_priority', clamp_features(features, context='search'))

    def score_abstraction_features(self, features):
        self.library_calls += 1
        return self._eval('library_score', clamp_features(features, context='library'))

    def score_conflict_features(self, features):
        self.hindsight_calls += 1
        return self._eval('hindsight_score', clamp_features(features, context='hindsight'))

    def should_prune(self, obs, accumulated_cost, lower_bound):
        return self.should_prune_features(candidate_features(obs, accumulated_cost, lower_bound))

    def priority(self, obs, accumulated_cost, lower_bound):
        return self.priority_features(candidate_features(obs, accumulated_cost, lower_bound))

    def score_abstraction(self, candidate):
        return self.score_abstraction_features(candidate.features)

    def score_conflict(self, conflict_or_features):
        feats = getattr(conflict_or_features, 'conflict_features', conflict_or_features)
        return self.score_conflict_features(feats)

    def select_hole(self, obs, hole_bounds):
        pending = obs.pending
        if not pending:
            return None
        values = []
        metrics = obs.hole_metrics
        total_holes = len(pending)
        for idx, (path, _, rem_depth) in enumerate(pending):
            h_dead, h_undec, h_care, h_res, h_compat, h_ready = metrics[idx]
            h_features = clamp_features((
                idx,
                1000.0 * hole_bounds[idx],
                obs.size,
                total_holes,
                len(path),
                rem_depth,
                h_dead,
                h_undec,
                h_care,
                h_res,
                h_compat,
                h_ready,
            ), context='hole')
            self.hole_calls += 1
            values.append(self._eval('hole_select', h_features))
        return pending[min(range(total_holes), key=lambda i: (values[i], i))]


@dataclass(frozen=True)
class PolicyDelta:
    """Universal CEGAR behavioral comparison between `candidate` and `reference` policies."""
    kind: str                  # 'identical' | 'object_only' | 'meta_only' | 'joint'
    changed_slots: tuple       # tuple of slot indices in 0..5
    changed_slot_names: tuple  # tuple of slot names
    candidate_cids: tuple      # 6-int universal class_id tuple
    reference_cids: tuple      # 6-int universal class_id tuple

    @property
    def object_changed(self):
        return any(idx < 3 for idx in self.changed_slots)

    @property
    def meta_changed(self):
        return any(idx >= 3 for idx in self.changed_slots)

    def record(self):
        return dict(
            kind=self.kind,
            changed_slots=list(self.changed_slots),
            changed_slot_names=list(self.changed_slot_names),
            object_changed=self.object_changed,
            meta_changed=self.meta_changed,
            candidate_cids=list(self.candidate_cids),
            reference_cids=list(self.reference_cids),
        )


def _compatible_arena_for_pair(pol_a, pol_b, arena=None):
    """Resolve a shared `BundleQuotientArena` for comparing `pol_a` and `pol_b` universally."""
    if (arena is not None
            and pol_a.extra_ops == arena.extra_ops
            and pol_b.extra_ops == arena.extra_ops):
        return arena, pol_a.components, pol_b.components

    if pol_a.extra_ops == pol_b.extra_ops:
        return BundleQuotientArena(extra_ops=pol_a.extra_ops), pol_a.components, pol_b.components

    # Check if `extra_ops` can be cleanly merged without conflicting definitions
    by_name = {}
    merged = []
    conflict = False
    for name, params, body in pol_a.extra_ops + pol_b.extra_ops:
        prev = by_name.get(name)
        if prev is None:
            by_name[name] = (params, body)
            merged.append((name, params, body))
        elif prev != (params, body):
            conflict = True
            break

    if not conflict:
        return BundleQuotientArena(extra_ops=tuple(merged)), pol_a.components, pol_b.components

    # Conflicting helper names across independent libraries: inline both to pure base ASTs!
    exp_a = pol_a.expanded_components()
    exp_b = pol_b.expanded_components()
    max_sz = max(
        MAX_COMPONENT_NODES,
        *(ast_nodes(c) for c in exp_a + exp_b),
    )
    return BundleQuotientArena(extra_ops=(), max_component_nodes=max_sz), exp_a, exp_b


def universal_signature(policy, arena=None):
    """Return universal CEGAR 6-slot behavioral `class_id` tuple `(cid_0, ..., cid_5)`."""
    if arena is None:
        arena = BundleQuotientArena(extra_ops=policy.extra_ops)
        return arena.intern_bundle(policy.components)
    if policy.extra_ops == arena.extra_ops:
        return arena.intern_bundle(policy.components)
    exp_comps = policy.expanded_components()
    return arena.intern_bundle(exp_comps)


def classify_policy_delta(candidate, reference, arena=None):
    """Classify universal behavioral changes between `candidate` and `reference` across all 6 slots."""
    shared_arena, comps_cand, comps_ref = _compatible_arena_for_pair(candidate, reference, arena=arena)
    cids_cand = shared_arena.intern_bundle(comps_cand)
    cids_ref = shared_arena.intern_bundle(comps_ref)

    changed = tuple(idx for idx in range(BUNDLE_ARITY) if cids_cand[idx] != cids_ref[idx])
    names = tuple(SLOT_NAMES[idx] for idx in changed)
    obj_chg = any(idx < 3 for idx in changed)
    meta_chg = any(idx >= 3 for idx in changed)

    if not changed:
        kind = 'identical'
    elif obj_chg and meta_chg:
        kind = 'joint'
    elif obj_chg:
        kind = 'object_only'
    else:
        kind = 'meta_only'

    return PolicyDelta(
        kind=kind,
        changed_slots=changed,
        changed_slot_names=names,
        candidate_cids=cids_cand,
        reference_cids=cids_ref,
    )


def are_policies_equivalent(pol_a, pol_b, arena=None):
    """Return `True` iff all 6 slots of `pol_a` and `pol_b` are universally equivalent."""
    return classify_policy_delta(pol_a, pol_b, arena=arena).kind == 'identical'


def mutation_roots(archive, depth, include_coadaptation=True):
    """Generate single-slot subtree edits across all 6 slots plus 2-slot co-adaptation roots."""
    roots = [(HOLE, BUNDLE, depth + 1)]
    for policy in archive:
        comps = list(policy.components)
        for slot in range(BUNDLE_ARITY):
            for path in paths(comps[slot]):
                mutated = list(comps)
                mutated[slot] = replace(comps[slot], path, (HOLE, SCORE, depth))
                roots.append(C('policy_bundle', *mutated))
        if include_coadaptation:
            for slot_a, slot_b in ((0, 2), (0, 5), (2, 5), (0, 3), (4, 5)):
                mutated = list(comps)
                mutated[slot_a] = (HOLE, SCORE, depth)
                mutated[slot_b] = (HOLE, SCORE, depth)
                roots.append(C('policy_bundle', *mutated))
    return tuple(dict.fromkeys(roots))
