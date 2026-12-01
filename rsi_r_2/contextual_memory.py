"""Sprint 2 preflight: observationally selected task vocabulary, independent of retention.

The retained DualLibrary is immutable. A view contains at most two visible task
productions and only the transitive executable definitions they require. Policy
(meta) operations remain bound to the retained library, never the task view.
This module is experimental until acquisition, metasearch and audits are wired.
"""
from dataclasses import dataclass
from itertools import product

from algebra import certify_task_algebra
from core import BASE_OPERATOR_CODES, N, ast_depth, ast_nodes, tuples, clamp_features
from policy import Scheduler
from resource_meter import charge
from stitch import DualLibrary


def calls(term):
    """Return syntactically referenced call names (including nested calls)."""
    charge("obs_ops")
    term = tuples(term)
    if not isinstance(term, tuple) or not term:
        return frozenset()
    if term[0] in ('call', 'partial'):
        return frozenset((term[1],)).union(*(calls(x) for x in term[2:]))
    return frozenset().union(*(calls(x) for x in term[1:]))


def executable_dependency_closure(retained, visible_names):
    """Resolve in retained/topological order; reject missing/forward/cyclic deps."""
    names = tuple(p.name for p in retained.task_primitives)
    if len(set(names)) != len(names) or set(names) & set(BASE_OPERATOR_CODES):
        raise ValueError('invalid retained task names')
    by_name = {p.name: p for p in retained.task_primitives}
    seen = set(BASE_OPERATOR_CODES)
    for p in retained.task_primitives:
        dependencies = calls(p.body)
        if not dependencies <= seen:
            raise ValueError(f'unknown or non-topological dependency in {p.name}')
        seen.add(p.name)
    required = set()
    def visit(name):
        if name in required:
            return
        if name not in by_name:
            raise ValueError(f'unknown visible primitive {name}')
        required.add(name)
        for dep in sorted(calls(by_name[name].body) - set(BASE_OPERATOR_CODES)):
            visit(dep)
    for name in visible_names:
        visit(name)
    return tuple(p for p in retained.task_primitives if p.name in required)


@dataclass(frozen=True)
class ActiveLibrary:
    retained: DualLibrary
    visible_names: tuple
    def __post_init__(self):
        names = tuple(self.visible_names)
        if len(names) > 2 or len(set(names)) != len(names):
            raise ValueError('active library must have at most two distinct productions')
        object.__setattr__(self, 'visible_names', names)
        # Validate closure immediately, including when no macro is active.
        executable_dependency_closure(self.retained, names)

    @property
    def retained_items(self):
        return self.retained.task_primitives

    @property
    def task_primitives(self):
        # The size-bound calculation must see only grammar-visible macros.
        return tuple(p for p in self.retained_items if p.name in self.visible_names)

    @property
    def visible_productions(self):
        return tuple((p.name, (N,) * p.arity, N) for p in self.task_primitives)

    @property
    def task_extra_grammar(self):
        return self.visible_productions

    @property
    def executable_dependency_closure(self):
        return executable_dependency_closure(self.retained, self.visible_names)

    @property
    def task_extra_defs(self):
        return tuple((p.name, p.params, p.body) for p in self.executable_dependency_closure)

    @property
    def operator_codes(self):
        return dict(BASE_OPERATOR_CODES, **{p.name: (p.arity, p.code) for p in self.task_primitives})

    @property
    def task_algebra(self):
        return certify_task_algebra(self.operator_codes, self.task_extra_defs)

    @property
    def task_weights(self):
        return {name: self.retained.task_weights[name] for name in self.visible_names}

    def bind_policy(self, policy, compress=False):
        return self.retained.bind_policy(policy, compress=compress)

    def record(self):
        return dict(visible_productions=[p[0] for p in self.visible_productions],
                    executable_dependency_closure=[p.name for p in self.executable_dependency_closure])


def _observable_rows(sv):
    if 'expected' in sv:
        raise ValueError('context selector requires solver_view, not hidden truth')
    w = sv['width']; mask = sv['observed_mask']; vis = sv['visible_expected']
    if not 1 <= w <= 5 or len(vis) != 1 << w or not 0 < mask < (1 << (1 << w)):
        raise ValueError('invalid visible truth-table shape')
    if any(v not in (0, 1) or (not (mask >> i & 1) and v) for i, v in enumerate(vis)):
        raise ValueError('hidden labels or invalid visible bits')
    rows = tuple((i, int(vis[i])) for i in range(1 << w) if mask >> i & 1)
    charge('obs_ops', 1 << w)
    return w, rows


def _best_fit(prim, width, rows):
    """Best observable accuracy for variable projections; no labels beyond mask.

    This is a cheap relevance proxy, not a U-saving estimate or a proof that a
    macro is useful as a subterm. Each evaluated input/output bit lookup is metered.
    """
    best = 0
    for args in product(range(width), repeat=prim.arity):
        matched = 0
        for row, bit in rows:
            code_idx = 0
            for a in args:
                code_idx = (code_idx << 1) | ((row >> (width - 1 - a)) & 1)
            charge('obs_ops', prim.arity + 2)
            matched += ((prim.code >> code_idx) & 1) == bit
        best = max(best, matched)
    return best


def evidence_allows(prim, policy, evidence):
    """Evidence must belong to this exact definition and bound policy.

    This is a conservative A.3 diagnostic: no extrapolation across policy
    changes, no updating from bridge/held/transfer, and no fabricated prior.
    """
    rec = evidence.get(prim.name)
    charge('obs_ops')
    if not rec or rec.get('policy_key') != policy.key or not rec.get('admitted'):
        return False
    definition = rec.get('definition', {})
    if (definition.get('name'), tuple(definition.get('params', ())), tuples(definition.get('body')), definition.get('arity'), definition.get('code')) != (prim.name, prim.params, prim.body, prim.arity, prim.code):
        return False
    episodes = rec.get('episodes', ())
    charge('obs_ops', len(episodes))
    return bool(episodes and any(e['activated'] for e in episodes)
                and sum(e['saving_U'] for e in episodes) > 0)


def select_active_library(retained, policy, sv, *, limit=2, scheduler=None,
                          evidence=None, probe_names=None):
    """Score only retained, certified items through the existing library slot.

    New activation feature schema (distinct from historical Stitch admission):
    cost=macro body nodes; bound=arity; nodes=body nodes; holes=arity;
    depth=body depth; remaining=task width; refuted=0; undecided=unmatched
    observed ratio; matched=matched observed ratio; residual=unobserved ratio;
    gain=matching ratio minus literal baseline; ready_holes=body compression proxy.
    All ratios scaled by 1000; no discovery or transfer outcome is consulted.
    Positive score enables a macro; ties are broken by retained order.
    """
    if type(limit) is not int or not 0 <= limit <= 2:
        raise ValueError('active cap must be 0..2')
    w, rows = _observable_rows(sv)
    if not retained.task_primitives or limit == 0 or policy is None:
        return ActiveLibrary(retained, ()), []
    bound = retained.bind_policy(policy, compress=False)
    sched = scheduler if scheduler is not None else Scheduler(bound, domain='task')
    if sched.policy != bound:
        raise ValueError('selector scheduler does not match policy')
    if evidence is not None and probe_names is not None:
        raise ValueError('evidence and validation-only probes are exclusive')
    # Only validation probes may request an unproven macro. Production uses
    # evidence={} as abstention by default. None preserves the A.1 interface.
    eligible = None
    if evidence is not None or probe_names is not None:
        eligible = set()
        for p in retained.task_primitives:
            if p.arity <= 2 and (p.name in probe_names if probe_names is not None else evidence_allows(p,bound,evidence)):
                eligible.add(p.name)
        if not eligible:
            return ActiveLibrary(retained, ()), [dict(name=p.name,index=i,features=None,score=0,
                observed_matches=None,observed_rows=len(rows),selected=False,reason='no_positive_evidence' if p.arity<=2 else 'projection_arity_cap')
                for i,p in enumerate(retained.task_primitives)]
    n = len(rows)
    baseline = 0
    for j in range(w):
        charge('obs_ops', 2 * n)
        m = sum(((i >> (w - 1 - j)) & 1) == b for i, b in rows)
        baseline = max(baseline, m)
    ones = sum(b for _, b in rows)
    charge('obs_ops', n)
    baseline = max(baseline, ones, n-ones)
    decisions = []
    for idx, prim in enumerate(retained.task_primitives):
        # contextual_v1: bound projection enumeration to arity <= 2.
        # High-arity definitions remain retained and executable dependencies.
        charge('obs_ops')
        if prim.arity > 2:
            decisions.append(dict(name=prim.name, index=idx, features=None, score=0,
                                  observed_matches=None, observed_rows=n, selected=False,
                                  reason='projection_arity_cap'))
            continue
        if eligible is not None and prim.name not in eligible:
            decisions.append(dict(name=prim.name,index=idx,features=None,score=0,
                observed_matches=None,observed_rows=n,selected=False,reason='no_positive_evidence' if probe_names is None else 'not_in_probe'))
            continue
        best = _best_fit(prim, w, rows)
        body_nodes = ast_nodes(prim.body)
        features = clamp_features((body_nodes, prim.arity, body_nodes, prim.arity,
            ast_depth(prim.body), w, 0, (n-best)*1000//n, best*1000//n,
            ((1 << w)-n)*1000//(1 << w), (best-baseline)*1000//n,
            min(1000, max(0, body_nodes-(1+prim.arity)))), context='library')
        score = sched.score_abstraction_features(features)
        decisions.append(dict(name=prim.name, index=idx, features=features, score=score,
                              observed_matches=best, observed_rows=n, selected=False))
    selected = sorted((d for d in decisions if d['score'] > 0), key=lambda d: (-d['score'], d['index']))[:limit]
    for d in selected:
        d['selected'] = True
    return ActiveLibrary(retained, tuple(d['name'] for d in selected)), decisions
