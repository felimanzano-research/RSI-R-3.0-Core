"""Slot-specific behavioral CEGAR quotient arena and MetaCEGARObserver (Points 1.4.2-1.4.3)."""
from resource_meter import charge
from core import (
    BUNDLE, HOLE, MAX_COMPONENT_NODES, SCORE, TermObservation, V,
    ast_nodes, holes, is_ground_term, tuples,
)
from qf_lia import check_slot_equivalence
from probe_bank import DynamicProbeBank, ValueQuotientTable

BUNDLE_SLOT_SPECS = (
    ('queue', 'rank', 'search'),
    ('hole', 'rank', 'hole'),
    ('prune', 'bool_pos', 'search'),
    ('library', 'bool_pos', 'library'),
    ('hindsight', 'nonneg_rank', 'hindsight'),
    ('meta_queue', 'rank', 'search'),
)

ANCESTOR_COMPONENTS = (V('cost'), 0, 0, 0, 0, V('cost'))


def canonical_slot_signature(kind, raw_vec):
    """Project raw probe values onto the canonical behavioral signature for `kind`."""
    if kind == 'value':
        return tuple(raw_vec)
    if kind == 'bool_pos':
        return tuple(v > 0 for v in raw_vec)
    if kind == 'rank':
        uniq = sorted(set(raw_vec))
        rmap = {v: idx for idx, v in enumerate(uniq)}
        return tuple(rmap[v] for v in raw_vec)
    if kind == 'nonneg_rank':
        nonneg_uniq = sorted({v for v in raw_vec if v >= 0})
        rmap = {v: idx for idx, v in enumerate(nonneg_uniq)}
        return tuple(-1 if v < 0 else rmap[v] for v in raw_vec)
    raise ValueError(f'Unknown slot equivalence kind: {kind!r}')


class SlotQuotientTable:
    """Behavioral CEGAR quotient table for one policy slot (`value`, `bool_pos`, `rank`, `nonneg_rank`)."""

    def __init__(self, slot_name, kind, context, extra_ops=(), probe_bank=None):
        self.slot_name = slot_name
        self.kind = kind
        self.context = context
        self.extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        self.probe_bank = (
            probe_bank if probe_bank is not None
            else DynamicProbeBank(context=context, extra_ops=self.extra_ops)
        )
        self.representatives = []
        self.class_members = []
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
            sig = canonical_slot_signature(self.kind, self.probe_bank.eval_vector(rep))
            self._sig_to_cids.setdefault(sig, []).append(cid)
        self._synced_len = cur_len

    def intern(self, term):
        charge("obs_ops")
        term = tuples(term)
        hit = self._term_to_cid.get(term)
        if hit is not None:
            return hit

        while True:
            self._resync()
            sig = canonical_slot_signature(self.kind, self.probe_bank.eval_vector(term))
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
                res = check_slot_equivalence(
                    self.kind, term, rep, extra_ops=self.extra_ops, context=self.context
                )
                if res.equivalent:
                    self.proven_merges += 1
                    self._term_to_cid[term] = cid
                    self.class_members[cid].append(term)
                    return cid

                wits = res.witness if isinstance(res.witness, tuple) else (res.witness,)
                if self.probe_bank.add_probes(wits) > 0:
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

    def is_constant_on_probes(self, term):
        vec = self.probe_bank.eval_vector(term)
        return len(set(vec)) <= 1

    def audit(self):
        self._resync()
        checks = 0
        sigs = set()
        for cid, rep in enumerate(self.representatives):
            checks += self.probe_bank.verify_term_against_vm(rep)
            sig = canonical_slot_signature(self.kind, self.probe_bank.eval_vector(rep))
            if sig in sigs:
                raise ValueError(
                    f'Distinct classes in slot {self.slot_name!r} share identical {self.kind!r} signature'
                )
            sigs.add(sig)
            for member in self.class_members[cid][1:]:
                if not check_slot_equivalence(
                    self.kind, member, rep, extra_ops=self.extra_ops, context=self.context
                ).equivalent:
                    raise ValueError(f'Merged member in slot {self.slot_name!r} failed QF_LIA audit')
                checks += 1
        return checks

    def record(self):
        return dict(
            slot_name=self.slot_name,
            kind=self.kind,
            context=self.context,
            num_classes=len(self.representatives),
            num_probes=len(self.probe_bank),
            qf_lia_queries=self.qf_lia_queries,
            proven_merges=self.proven_merges,
            cegar_refinements=self.cegar_refinements,
        )


class BundleQuotientArena:
    """Shared multi-context probe & CEGAR quotient arena across all 6 `policy_bundle` slots."""

    def __init__(
        self,
        extra_ops=(),
        initial_probes_by_context=None,
        max_component_nodes=MAX_COMPONENT_NODES,
    ):
        self.extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        self.max_component_nodes = int(max_component_nodes)
        init_map = dict(initial_probes_by_context or {})

        self.probe_banks = {}
        self.value_tables = {}
        for _sname, _kind, ctx in BUNDLE_SLOT_SPECS:
            self._ensure_context(ctx, init_map.get(ctx))

        self.slot_tables = tuple(
            SlotQuotientTable(
                sname, kind, ctx,
                extra_ops=self.extra_ops,
                probe_bank=self.probe_banks[ctx],
            )
            for sname, kind, ctx in BUNDLE_SLOT_SPECS
        )

    def _ensure_context(self, ctx, init_probes=None):
        if ctx not in self.probe_banks:
            self.probe_banks[ctx] = DynamicProbeBank(
                context=ctx,
                extra_ops=self.extra_ops,
                initial_probes=init_probes,
            )
            self.value_tables[ctx] = ValueQuotientTable(
                context=ctx,
                extra_ops=self.extra_ops,
                probe_bank=self.probe_banks[ctx],
            )

    def intern_slot(self, slot_idx, term):
        term = tuples(term)
        if ast_nodes(term) > self.max_component_nodes:
            return ('oversize_slot', slot_idx, term)
        return self.slot_tables[slot_idx].intern(term)

    def intern_interior_value(self, context, term):
        term = tuples(term)
        self._ensure_context(context)
        if ast_nodes(term) > self.max_component_nodes:
            return ('oversize_interior', context, term)
        return self.value_tables[context].intern(term)

    def intern_bundle(self, components):
        if len(components) != len(BUNDLE_SLOT_SPECS):
            raise ValueError(f'Expected {len(BUNDLE_SLOT_SPECS)} bundle components, got {len(components)}')
        return tuple(self.intern_slot(idx, comp) for idx, comp in enumerate(components))

    def are_bundles_equivalent(self, comps_a, comps_b):
        return self.intern_bundle(comps_a) == self.intern_bundle(comps_b)

    def audit(self):
        checks = 0
        for st in self.slot_tables:
            checks += st.audit()
        for vt in self.value_tables.values():
            if vt.representatives:
                checks += vt.audit()
        return checks

    def record(self):
        return dict(
            max_component_nodes=self.max_component_nodes,
            slots=[st.record() for st in self.slot_tables],
            value_tables={ctx: vt.record() for ctx, vt in self.value_tables.items()},
        )


class MetaCEGARObserver:
    """Universal CEGAR meta-search observer for `policy_bundle` and standalone `Score` ASTs."""

    has_goal_semantics = True
    certifies_refutation = True

    def __init__(
        self,
        extra_ops=(),
        algebra=None,
        incumbent=None,
        use_quotient=True,
        initial_probes_by_context=None,
        max_component_nodes=MAX_COMPONENT_NODES,
        standalone_kind='rank',
        standalone_context='search',
    ):
        self.extra_ops = tuple((n, tuple(ps), tuples(b)) for n, ps, b in extra_ops)
        self.algebra = algebra
        self.use_quotient = bool(use_quotient)
        self.max_component_nodes = int(max_component_nodes)
        self.standalone_kind = standalone_kind
        self.standalone_context = standalone_context

        self.arena = BundleQuotientArena(
            extra_ops=self.extra_ops,
            initial_probes_by_context=initial_probes_by_context,
            max_component_nodes=self.max_component_nodes,
        )
        self.arena._ensure_context(standalone_context)
        self.standalone_table = SlotQuotientTable(
            'standalone',
            standalone_kind,
            standalone_context,
            extra_ops=self.extra_ops,
            probe_bank=self.arena.probe_banks[standalone_context],
        )

        if incumbent is not None:
            inc_comps = (
                incumbent.components if hasattr(incumbent, 'components')
                else tuple(incumbent)
            )
            self.incumbent_cids = self.arena.intern_bundle(inc_comps)
        else:
            self.incumbent_cids = None

        self.bundles_observed = 0
        self.standalone_observed = 0
        self.incumbent_clones_flagged = 0
        self.oversize_rejected = 0

    def are_bundles_equivalent(self, comps_a, comps_b):
        return self.arena.are_bundles_equivalent(comps_a, comps_b)

    def _ground_interior_key(self, context, node):
        if ast_nodes(node) > self.max_component_nodes:
            return ('oversize_interior', context, node), True
        cid = self.arena.intern_interior_value(context, node)
        return ('val_cid', context, cid), False

    def _partial_score_key(self, context, node):
        charge("obs_ops")
        if is_ground_term(node):
            return self._ground_interior_key(context, node)
        if isinstance(node, tuple) and node:
            if node[0] == HOLE:
                return node, False
            if node[0] == 'call':
                op = node[1]
                ch_keys = []
                any_over = False
                for ch in node[2:]:
                    ck, ov = self._partial_score_key(context, ch)
                    ch_keys.append(ck)
                    if ov:
                        any_over = True
                ck_tup = tuple(ch_keys)
                if self.algebra is not None:
                    ck_tup = self.algebra.canonicalize_child_keys(op, ck_tup)
                return ('call', op, *ck_tup), any_over
        return ('raw', node), False

    def _observe_bundle(self, term, parent_obs):
        charge("obs_ops")
        self.bundles_observed += 1
        size = ast_nodes(term)
        pending = holes(term)
        slots = term[2:]

        if not pending:
            # Ground 6-slot bundle
            oversize_slots = [
                idx for idx, comp in enumerate(slots)
                if ast_nodes(comp) > self.max_component_nodes
            ]
            if oversize_slots:
                self.oversize_rejected += 1
                skey = (
                    ('oversize_bundle', *(
                        ('oversize_slot', idx, comp) if idx in oversize_slots else comp
                        for idx, comp in enumerate(slots)
                    ))
                    if self.use_quotient else None
                )
                return TermObservation(
                    size=size,
                    pending=(),
                    state_key=skey,
                    can0=0,
                    can1=0,
                    refuted=1000 * len(oversize_slots),
                    undecided=0,
                    matched=0,
                    residual=1000,
                    gain=-1000,
                    ready_holes=0,
                    hole_metrics=(),
                )

            cids = self.arena.intern_bundle(slots)
            skey = ('policy_bundle_cid', *cids) if self.use_quotient else None

            if self.incumbent_cids is not None and cids == self.incumbent_cids:
                self.incumbent_clones_flagged += 1
                refuted = 1000
                matched = 1000
                residual = 1000
            else:
                refuted = 0
                matched = 1000
                if self.incumbent_cids is not None:
                    novel_slots = sum(
                        1 for c_id, i_id in zip(cids, self.incumbent_cids) if c_id != i_id
                    )
                    residual = max(0, 150 - 25 * novel_slots)
                else:
                    non_const = sum(
                        0 if self.arena.slot_tables[i].is_constant_on_probes(slots[i]) else 1
                        for i in range(len(slots))
                    )
                    residual = max(0, 150 - 25 * non_const)

            p_matched = parent_obs.matched if parent_obs is not None else 0
            p_res = parent_obs.residual if parent_obs is not None else 1000
            gain = (matched - p_matched) + (p_res - residual)
            return TermObservation(
                size=size,
                pending=(),
                state_key=skey,
                can0=0,
                can1=0,
                refuted=refuted,
                undecided=0,
                matched=matched,
                residual=residual,
                gain=gain,
                ready_holes=1000 if refuted == 0 else 0,
                hole_metrics=(),
            )

        # Partial 6-slot bundle
        slot_keys = []
        oversize_count = 0
        closed_slots = 0
        for idx, comp in enumerate(slots):
            ctx = BUNDLE_SLOT_SPECS[idx][2]
            if ast_nodes(comp) > self.max_component_nodes:
                oversize_count += 1
                slot_keys.append(('oversize_slot', idx, comp))
            elif is_ground_term(comp):
                closed_slots += 1
                cid = self.arena.intern_slot(idx, comp)
                slot_keys.append(('slot_cid', idx, cid))
            else:
                pk, child_over = self._partial_score_key(ctx, comp)
                if child_over:
                    oversize_count += 1
                    slot_keys.append(('oversize_slot', idx, pk))
                else:
                    slot_keys.append(('partial_slot', idx, pk))

        if oversize_count > 0:
            self.oversize_rejected += 1

        skey = ('partial_bundle', *slot_keys) if self.use_quotient else None
        refuted = 1000 * oversize_count
        matched = round(1000 * closed_slots / len(slots))
        undecided = max(0, 1000 - matched)
        residual = undecided if oversize_count == 0 else 1000
        p_matched = parent_obs.matched if parent_obs is not None else 0
        p_res = parent_obs.residual if parent_obs is not None else 1000
        gain = (matched - p_matched) + (p_res - residual)
        h_metrics = tuple(
            (0, undecided, 1000, residual, 2, 1000) for _ in pending
        )
        return TermObservation(
            size=size,
            pending=pending,
            state_key=skey,
            can0=0,
            can1=0,
            refuted=refuted,
            undecided=undecided,
            matched=matched,
            residual=residual,
            gain=gain,
            ready_holes=1000 if refuted == 0 else 0,
            hole_metrics=h_metrics,
        )

    def observe(self, term, parent_obs=None):
        charge("obs_ops")
        term = tuples(term)
        # 1. Root PolicyBundle hole `(HOLE, BUNDLE, rem)`
        if isinstance(term, tuple) and len(term) == 3 and term[0] == HOLE and term[1] == BUNDLE:
            skey = term if self.use_quotient else None
            return TermObservation(
                size=1,
                pending=(((), term[1], term[2]),),
                state_key=skey,
                can0=0,
                can1=0,
                refuted=0,
                undecided=1000,
                matched=0,
                residual=1000,
                gain=0,
                ready_holes=1000,
                hole_metrics=((0, 1000, 1000, 1000, 1, 1000),),
            )

        # 2. `policy_bundle` AST (ground or partial)
        if (isinstance(term, tuple)
                and len(term) == len(BUNDLE_SLOT_SPECS) + 2
                and term[:2] == ('call', 'policy_bundle')):
            return self._observe_bundle(term, parent_obs)

        # 3. Standalone `Score` AST (ground or partial)
        self.standalone_observed += 1
        size = ast_nodes(term)
        pending = holes(term)

        if size > self.max_component_nodes:
            self.oversize_rejected += 1
            skey = ('oversize_score', term) if self.use_quotient else None
            return TermObservation(
                size=size,
                pending=pending,
                state_key=skey,
                can0=0,
                can1=0,
                refuted=1000,
                undecided=0,
                matched=0,
                residual=1000,
                gain=-1000,
                ready_holes=0,
                hole_metrics=tuple((1000, 0, 1000, 1000, 0, 0) for _ in pending),
            )

        if not pending:
            cid = self.standalone_table.intern(term)
            skey = (
                ('score_cid', self.standalone_kind, self.standalone_context, cid)
                if self.use_quotient else None
            )
            is_const = self.standalone_table.is_constant_on_probes(term)
            residual = 500 if is_const else 0
            matched = 1000
            p_matched = parent_obs.matched if parent_obs is not None else 0
            p_res = parent_obs.residual if parent_obs is not None else 1000
            gain = (matched - p_matched) + (p_res - residual)
            return TermObservation(
                size=size,
                pending=(),
                state_key=skey,
                can0=0,
                can1=0,
                refuted=0,
                undecided=0,
                matched=matched,
                residual=residual,
                gain=gain,
                ready_holes=1000,
                hole_metrics=(),
            )

        pk, child_over = self._partial_score_key(self.standalone_context, term)
        if child_over:
            self.oversize_rejected += 1
            skey = ('oversize_score', pk) if self.use_quotient else None
            refuted = 1000
        else:
            skey = ('partial_score', self.standalone_context, pk) if self.use_quotient else None
            refuted = 0
        matched = max(0, 1000 - min(900, 200 * len(pending)))
        undecided = 1000 - matched
        residual = undecided if refuted == 0 else 1000
        p_matched = parent_obs.matched if parent_obs is not None else 0
        p_res = parent_obs.residual if parent_obs is not None else 1000
        gain = (matched - p_matched) + (p_res - residual)
        return TermObservation(
            size=size,
            pending=pending,
            state_key=skey,
            can0=0,
            can1=0,
            refuted=refuted,
            undecided=undecided,
            matched=matched,
            residual=residual,
            gain=gain,
            ready_holes=1000 if refuted == 0 else 0,
            hole_metrics=tuple((0, undecided, 1000, residual, 2, 1000) for _ in pending),
        )

    def audit(self):
        checks = self.arena.audit()
        if self.standalone_table.representatives:
            checks += self.standalone_table.audit()
        return checks

    def record(self):
        return dict(
            bundles_observed=self.bundles_observed,
            standalone_observed=self.standalone_observed,
            incumbent_clones_flagged=self.incumbent_clones_flagged,
            oversize_rejected=self.oversize_rejected,
            arena=self.arena.record(),
            standalone=self.standalone_table.record(),
        )
