"""Dynamic feature probe banks, incremental delta caching, and CEGAR ValueQuotientTable (Point 1.4.1)."""
from resource_meter import charge
import random

from vm import VM
from core import (
    CAP, CONTEXT_FEATURE_BOUNDS, FEATURES, MAX_META_OP_NODES,
    POLICY_KERNEL_PROGRAM, SCORE, clamp_features, define,
    eval_policy_scalar, tuples, validate_feature_vector, validate_policy_ast,
)
from qf_lia import check_equivalence


def seed_probes(context='universal'):
    """Build a deterministic, context-validated seed bank of 12-int feature probes."""
    if context not in CONTEXT_FEATURE_BOUNDS:
        raise ValueError(f'Unknown feature context: {context!r}')

    bounds = CONTEXT_FEATURE_BOUNDS[context]
    raw_candidates = [
        tuple(bounds[name][0] for name in FEATURES),
        tuple(bounds[name][1] for name in FEATURES),
        (0, 0, 1, 0, 0, 0, 0, 0, 1000, 0, 0, 1000),
        (1000, 500, 3, 1, 1, 1, 0, 500, 500, 250, 250, 1000),
        (2500, 1000, 7, 4, 2, 2, 0, 750, 250, 500, -125, 500),
        (4200, 1800, 13, 6, 3, 3, 0, 875, 125, 625, 125, 0),
        (6000, 2400, 19, 12, 4, 4, 250, 500, 250, 750, -250, 0),
        (CAP - 1, 0, 5, 2, 1, 1, 0, 250, 750, 125, 500, 1000),
        (CAP, 500, 5, 2, 1, 1, 0, 250, 750, 125, 500, 1000),
        (720, 180, 7, 2, 2, 4, 0, 250, 750, 550, 280, 450),
        (1120, 320, 5, 2, 2, 2, 0, 333, 667, 480, -120, -200),
        (650, 1800, 7, 1, 2, 1, 1000, 250, 500, 500, 625, 1000),
        (300, 400, 5, 1, 2, 1, 0, 0, 0, 125, -250, 0),
    ]

    rng = random.Random(20260141)
    hole_choices = (0, 1, 2, 3, 4, 5, 6, 8, 16, 64, 256)
    cost_choices = (0, 1, 4, 42, 250, 1000, 5000, 50000, CAP - 1, CAP)
    for idx in range(20):
        refuted = 0 if idx % 3 != 0 else rng.choice((125, 500, 1000, 2000))
        undec = rng.choice((0, 125, 250, 500, 750, 1000))
        matched = max(0, 1000 - undec - min(1000, refuted))
        raw_candidates.append((
            rng.choice(cost_choices),
            rng.choice(cost_choices),
            rng.choice((1, 3, 5, 7, 15, 31, 63, 128)),
            rng.choice(hole_choices),
            rng.choice((0, 1, 2, 3, 5, 10, 32)),
            rng.choice((0, 1, 2, 3, 5, 10, 32)),
            refuted,
            undec,
            matched,
            rng.choice((0, 62, 125, 500, 1000, 5000)),
            rng.choice((-CAP, -1000, -250, -1, 0, 1, 250, 1000, CAP)),
            rng.choice((-500, 0, 250, 500, 1000)),
        ))

    out = []
    seen = set()
    for cand in raw_candidates:
        vec = clamp_features(cand, context=context)
        validate_feature_vector(vec, context=context)
        if vec not in seen:
            seen.add(vec)
            out.append(vec)
    return tuple(out)


class DynamicProbeBank:
    """Append-only context-validated probe bank with incremental delta AST evaluation."""

    def __init__(self, context='universal', extra_ops=(), initial_probes=None):
        if context not in CONTEXT_FEATURE_BOUNDS:
            raise ValueError(f'Unknown feature context: {context!r}')
        self.context = context
        norm_ops = []
        for name, params, body in extra_ops:
            p_tup = tuple(params)
            b_tup = tuples(body)
            validate_policy_ast(
                b_tup,
                limit=MAX_META_OP_NODES,
                extra_ops=tuple(norm_ops),
                allowed_vars=p_tup,
            )
            norm_ops.append((name, p_tup, b_tup))
        self.extra_ops = tuple(norm_ops)
        self._helper_map = {n: (ps, b) for n, ps, b in self.extra_ops}

        seeds = seed_probes(context) if initial_probes is None else initial_probes
        self._probes = []
        self._probe_set = set()
        self._col_arrays = {name: [] for name in FEATURES}
        for p in seeds:
            vec = self._coerce_probe(p)
            if vec not in self._probe_set:
                self._probe_set.add(vec)
                self._probes.append(vec)
                for idx, name in enumerate(FEATURES):
                    self._col_arrays[name].append(vec[idx])

        self.injected_count = 0
        self._cache = {}  # term -> list[int] evaluated up to len(cached_list)

    def _coerce_probe(self, env_or_tuple):
        if isinstance(env_or_tuple, dict):
            raw = tuple(int(env_or_tuple[name]) for name in FEATURES)
            vec = clamp_features(raw, context=self.context)
        else:
            vec = clamp_features(tuple(env_or_tuple), context=self.context)
        return validate_feature_vector(vec, context=self.context)

    @property
    def probes(self):
        return tuple(self._probes)

    def __len__(self):
        return len(self._probes)

    def add_probe(self, env_or_tuple):
        vec = self._coerce_probe(env_or_tuple)
        if vec in self._probe_set:
            return False
        self._probe_set.add(vec)
        self._probes.append(vec)
        for idx, name in enumerate(FEATURES):
            self._col_arrays[name].append(vec[idx])
        self.injected_count += 1
        return True

    def add_probes(self, probes):
        added = 0
        for p in probes:
            if self.add_probe(p):
                added += 1
        return added

    def _eval_slice(self, node, start, stop, local_cols=None):
        width = stop - start
        charge("obs_ops", 1 + width)
        if type(node) is int and node in (0, 1):
            return [node] * width
        if isinstance(node, tuple) and node:
            if node[0] == 'v':
                vname = node[1]
                if local_cols is not None and vname in local_cols:
                    return local_cols[vname]
                return self._col_arrays[vname][start:stop]
            if node[0] == 'call':
                op = node[1]
                args = [self._eval_slice(ch, start, stop, local_cols) for ch in node[2:]]
                if op == 'p_add':
                    a, b = args
                    return [
                        -CAP if (s := x + y) < -CAP else (CAP if s > CAP else s)
                        for x, y in zip(a, b)
                    ]
                if op == 'p_sub':
                    a, b = args
                    return [
                        -CAP if (s := x - y) < -CAP else (CAP if s > CAP else s)
                        for x, y in zip(a, b)
                    ]
                if op == 'p_min':
                    a, b = args
                    return [x if x < y else y for x, y in zip(a, b)]
                if op == 'p_max':
                    a, b = args
                    return [x if x > y else y for x, y in zip(a, b)]
                if op == 'p_ifpos':
                    c, t_br, e_br = args
                    return [t if cv > 0 else e for cv, t, e in zip(c, t_br, e_br)]
                if op in self._helper_map:
                    h_params, h_body = self._helper_map[op]
                    return self._eval_slice(h_body, start, stop, dict(zip(h_params, args)))
        raise ValueError(f'Invalid policy AST node in DynamicProbeBank: {node!r}')

    def eval_vector(self, term):
        charge("obs_ops")
        term = tuples(term)
        n_total = len(self._probes)
        cached = self._cache.get(term)
        if cached is None:
            vals = self._eval_slice(term, 0, n_total, None)
            self._cache[term] = vals
            return tuple(vals)
        n_done = len(cached)
        if n_done < n_total:
            cached.extend(self._eval_slice(term, n_done, n_total, None))
        return tuple(cached)

    def verify_term_against_vm(self, term):
        term = tuples(term)
        fast_vec = self.eval_vector(term)
        prog = dict(POLICY_KERNEL_PROGRAM)
        for name, params, body in self.extra_ops:
            define(prog, name, params, ((SCORE,) * len(params), SCORE), body)
        define(prog, '__probe_check__', FEATURES, ((SCORE,) * len(FEATURES), SCORE), term)
        vm = VM(compiled=True, profile=False, fuel=50_000)

        for probe, expected in zip(self._probes, fast_vec):
            vm.steps = 0
            got = vm.call(prog, '__probe_check__', *probe)
            if got != expected:
                raise AssertionError(f'DynamicProbeBank diverged from VM on {probe}: {got} != {expected}')
        return len(self._probes)


class ValueQuotientTable:
    """Exact pointwise (`value`) CEGAR quotient table with permanent integer class IDs."""

    def __init__(self, context='universal', extra_ops=(), probe_bank=None):
        self.context = context
        self.extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        self.probe_bank = (
            probe_bank if probe_bank is not None
            else DynamicProbeBank(context=context, extra_ops=self.extra_ops)
        )
        self.representatives = []     # cid -> canonical AST
        self.class_members = []       # cid -> list of merged ASTs
        self._term_to_cid = {}
        self._sig_to_cids = {}
        self._synced_len = len(self.probe_bank)
        self.qf_lia_queries = 0
        self.proven_merges = 0
        self.cegar_refinements = 0

    def _resync(self):
        cur_len = len(self.probe_bank)
        if cur_len == self._synced_len:
            return
        self._sig_to_cids.clear()
        for cid, rep in enumerate(self.representatives):
            sig = self.probe_bank.eval_vector(rep)
            self._sig_to_cids.setdefault(sig, []).append(cid)
        self._synced_len = cur_len

    def intern(self, term):
        term = tuples(term)
        hit = self._term_to_cid.get(term)
        if hit is not None:
            return hit

        while True:
            self._resync()
            sig = self.probe_bank.eval_vector(term)
            cand_cids = self._sig_to_cids.get(sig)
            if not cand_cids:
                cid = len(self.representatives)
                self.representatives.append(term)
                self.class_members.append([term])
                self._term_to_cid[term] = cid
                self._sig_to_cids.setdefault(sig, []).append(cid)
                return cid

            refined = False
            for cid in list(cand_cids):
                rep = self.representatives[cid]
                self.qf_lia_queries += 1
                res = check_equivalence(
                    term, rep, extra_ops=self.extra_ops, context=self.context
                )
                if res.valid:
                    self.proven_merges += 1
                    self._term_to_cid[term] = cid
                    self.class_members[cid].append(term)
                    return cid
                if self.probe_bank.add_probe(res.counterexample):
                    self.cegar_refinements += 1
                    refined = True
                    break

            if not refined:
                cid = len(self.representatives)
                self.representatives.append(term)
                self.class_members.append([term])
                self._term_to_cid[term] = cid
                self._sig_to_cids.setdefault(sig, []).append(cid)
                return cid

    def are_equivalent(self, term_a, term_b):
        return self.intern(term_a) == self.intern(term_b)

    def audit(self):
        self._resync()
        checks = 0
        sigs = set()
        for cid, rep in enumerate(self.representatives):
            checks += self.probe_bank.verify_term_against_vm(rep)
            sig = self.probe_bank.eval_vector(rep)
            if sig in sigs:
                raise ValueError(f'Distinct value classes share identical probe signature in {self.context!r}')
            sigs.add(sig)
            for member in self.class_members[cid][1:]:
                if not check_equivalence(member, rep, extra_ops=self.extra_ops, context=self.context).valid:
                    raise ValueError('Merged ValueQuotientTable member failed QF_LIA equivalence audit')
                checks += 1
        return checks

    def record(self):
        return dict(
            context=self.context,
            num_classes=len(self.representatives),
            num_probes=len(self.probe_bank),
            qf_lia_queries=self.qf_lia_queries,
            proven_merges=self.proven_merges,
            cegar_refinements=self.cegar_refinements,
        )
