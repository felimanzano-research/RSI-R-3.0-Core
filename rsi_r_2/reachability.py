"""Exact 4-valued bitwise reachability observer with zero false-positive refutations (Point 3.1)."""
from resource_meter import charge
from core import BASE_OPERATOR_CODES, HOLE, TermObservation, tuples


class SemanticObserver:
    """Leak-free partial Boolean circuit semantic observer over observed truth-table rows."""

    has_goal_semantics = True

    def __init__(
        self,
        width,
        visible_expected,
        observed_mask=None,
        *,
        operator_codes=None,
        expose_semantics=True,
        use_quotient=True,
        algebra=None,
    ):
        self.width = int(width)
        self.rows = 1 << self.width
        self.all_rows = (1 << self.rows) - 1
        self.active_mask = (
            self.all_rows if observed_mask is None else (int(observed_mask) & self.all_rows)
        )
        if len(visible_expected) != self.rows:
            raise ValueError('visible_expected length mismatch')

        t1 = 0
        for r in range(self.rows):
            if ((self.active_mask >> r) & 1) and int(visible_expected[r]):
                t1 |= (1 << r)
        self.target1 = t1
        self.target0 = self.active_mask & (self.all_rows ^ t1)
        self.active_count = max(1, self.active_mask.bit_count())

        self.expose_semantics = bool(expose_semantics)
        self.certifies_refutation = bool(expose_semantics)
        self.use_quotient = bool(use_quotient)
        self.algebra = algebra

        codes = dict(BASE_OPERATOR_CODES if operator_codes is None else operator_codes)
        self.op_specs = {}
        for name, spec in codes.items():
            arity, code = spec if isinstance(spec, tuple) else (2, int(spec))
            # Precompute truth-table patterns `(assign_bits_tuple, out_bit)`
            assigns = []
            for a in range(1 << arity):
                bits = tuple((a >> (arity - 1 - j)) & 1 for j in range(arity))
                assigns.append((bits, (code >> a) & 1))
            self.op_specs[name] = (arity, code, tuple(assigns))

        self.var_masks = []
        for k in range(self.width):
            bit_pos = self.width - 1 - k
            m = 0
            for r in range(self.rows):
                if (r >> bit_pos) & 1:
                    m |= (1 << r)
            self.var_masks.append(m)
        self.leaf_masks = (0, self.all_rows, *self.var_masks)

    @classmethod
    def from_solver_view(
        cls,
        sv,
        *,
        operator_codes=None,
        expose_semantics=True,
        use_quotient=True,
        algebra=None,
    ):
        if 'expected' in sv:
            raise ValueError('Leakage guard: SemanticObserver must receive solver_view(task), never raw task')
        return cls(
            sv['width'],
            sv['visible_expected'],
            sv.get('observed_mask'),
            operator_codes=operator_codes,
            expose_semantics=expose_semantics,
            use_quotient=use_quotient,
            algebra=algebra,
        )

    def matches_goal(self, obs):
        return (
            not obs.pending
            and ((obs.can1 & self.active_mask) == self.target1)
            and ((obs.can0 & self.active_mask) == self.target0)
        )

    def _bottom_up(self, term, path):
        charge("obs_ops")
        if type(term) in (int, bool):
            c1 = self.all_rows if int(term) else 0
            c0 = self.all_rows ^ c1
            skey = ('tt', c1) if self.use_quotient else None
            return (1, (), c0, c1, skey, ())

        tag = term[0]
        if tag == HOLE:
            return (1, ((path, term[1], term[2]),), self.all_rows, self.all_rows, term, ())
        if tag == 'v':
            v_idx = int(term[1][1:])
            c1 = self.var_masks[v_idx]
            c0 = self.all_rows ^ c1
            skey = ('tt', c1) if self.use_quotient else None
            return (1, (), c0, c1, skey, ())
        if tag == 'call':
            op_name = term[1]
            arity, _code, assigns = self.op_specs[op_name]
            children = [self._bottom_up(term[2 + j], path + (2 + j,)) for j in range(arity)]
            sz = 1 + sum(ch[0] for ch in children)
            pend = []
            for ch in children:
                if ch[1]:
                    pend.extend(ch[1])

            c0 = 0
            c1 = 0
            all_r = self.all_rows
            for bits, out_b in assigns:
                charge("obs_ops", 1 + arity)
                reach = all_r
                for j, b in enumerate(bits):
                    reach &= (children[j][3] if b else children[j][2])
                    if not reach:
                        break
                if reach:
                    if out_b:
                        c1 |= reach
                    else:
                        c0 |= reach

            if not pend:
                skey = ('tt', c1 & all_r) if self.use_quotient else None
            elif self.use_quotient:
                ck = tuple(ch[4] for ch in children)
                if self.algebra is not None:
                    ck = self.algebra.canonicalize_child_keys(op_name, ck)
                skey = ('call', op_name, *ck)
            else:
                skey = None
            return (sz, tuple(pend), c0, c1, skey, tuple(children))
        raise ValueError(f'Unsupported term node in SemanticObserver: {term!r}')

    def _top_down(self, term, bu_node, req0, req1, hole_out):
        charge("obs_ops")
        if not isinstance(term, tuple) or not term or term[0] == 'v':
            return False
        tag = term[0]
        if tag == HOLE:
            rem = term[2]
            conflict = req0 & req1
            care = (req0 | req1) & self.all_rows
            care_ratio = round(1000.0 * care.bit_count() / self.active_count)
            care_ratio = min(1000, max(0, care_ratio))

            compat_leaves = 0
            for lm in self.leaf_masks:
                charge("obs_ops")
                if (lm & req0) == 0 and ((self.all_rows ^ lm) & req1) == 0:
                    compat_leaves += 1

            dead = bool(conflict != 0 or (rem == 0 and compat_leaves == 0))
            h_dead = 1000 if dead else 0
            h_undec = care_ratio
            h_res = 1000 if dead else max(0, care_ratio - (100 if compat_leaves > 0 else 0))
            h_compat = compat_leaves
            h_ready = 1000 if (not dead and compat_leaves > 0) else (0 if dead else 500)
            hole_out.append((h_dead, h_undec, care_ratio, h_res, h_compat, h_ready))
            return dead

        if tag == 'call':
            op_name = term[1]
            arity, _code, assigns = self.op_specs[op_name]
            children = bu_node[5]
            all_r = self.all_rows

            # Forced child requirements where ALL feasible input assignments agree on bit `j`
            valid1_any = 0
            valid1_force0 = [all_r] * arity
            valid1_force1 = [all_r] * arity

            valid0_any = 0
            valid0_force0 = [all_r] * arity
            valid0_force1 = [all_r] * arity

            for bits, out_b in assigns:
                charge("obs_ops", 1 + arity)
                reach = all_r
                for j, b in enumerate(bits):
                    reach &= (children[j][3] if b else children[j][2])
                    if not reach:
                        break
                if not reach:
                    continue
                if out_b:
                    valid1_any |= reach
                    for j, b in enumerate(bits):
                        if b:
                            valid1_force0[j] &= (all_r ^ reach)
                        else:
                            valid1_force1[j] &= (all_r ^ reach)
                else:
                    valid0_any |= reach
                    for j, b in enumerate(bits):
                        if b:
                            valid0_force0[j] &= (all_r ^ reach)
                        else:
                            valid0_force1[j] &= (all_r ^ reach)

            any_dead = bool((req1 & (all_r ^ valid1_any)) or (req0 & (all_r ^ valid0_any)))
            for j in range(arity):
                if children[j][1]:
                    ch_req0 = (req1 & valid1_force0[j]) | (req0 & valid0_force0[j])
                    ch_req1 = (req1 & valid1_force1[j]) | (req0 & valid0_force1[j])
                    if self._top_down(term[2 + j], children[j], ch_req0, ch_req1, hole_out):
                        any_dead = True
            return any_dead
        return False

    def observe(self, term, parent_obs=None):
        term = tuples(term)
        bu = self._bottom_up(term, ())
        sz, pend, c0, c1, skey, _ = bu

        if not self.expose_semantics:
            return TermObservation(
                size=sz,
                pending=pend,
                state_key=skey,
                can0=c0,
                can1=c1,
                refuted=0,
                undecided=1000 if pend else 0,
                matched=0 if pend else 1000,
                residual=1000 if pend else 0,
                gain=0,
                ready_holes=1000 if pend else 0,
                hole_metrics=tuple((0, 1000, 1000, 1000, 2, 1000) for _ in pend),
            )

        bad_rows = ((self.target1 & (self.all_rows ^ c1)) | (self.target0 & (self.all_rows ^ c0))) & self.active_mask
        def1 = self.target1 & c1 & (self.all_rows ^ c0)
        def0 = self.target0 & c0 & (self.all_rows ^ c1)
        matched_rows = (def1 | def0) & self.active_mask
        undec_rows = self.active_mask & (self.all_rows ^ bad_rows) & (self.all_rows ^ matched_rows)

        hole_metrics = []
        td_dead = False
        if pend:
            td_dead = self._top_down(term, bu, self.target0, self.target1, hole_metrics)

        bad_cnt = bad_rows.bit_count()
        refuted = round(1000.0 * bad_cnt / self.active_count)
        if td_dead and refuted == 0:
            refuted = 125

        matched = round(1000.0 * matched_rows.bit_count() / self.active_count)
        undecided = round(1000.0 * undec_rows.bit_count() / self.active_count)
        residual = undecided + 2 * refuted

        p_matched = parent_obs.matched if parent_obs is not None else 0
        p_res = parent_obs.residual if parent_obs is not None else 1000
        gain = (matched - p_matched) + (p_res - residual)

        if not pend:
            ready_holes = 1000 if refuted == 0 else 0
        else:
            ready_cnt = sum(1 for hm in hole_metrics if hm[0] == 0 and hm[4] > 0)
            ready_holes = round(1000.0 * ready_cnt / len(pend)) if refuted == 0 else 0

        return TermObservation(
            size=sz,
            pending=pend,
            state_key=skey,
            can0=c0,
            can1=c1,
            refuted=refuted,
            undecided=undecided,
            matched=matched,
            residual=residual,
            gain=gain,
            ready_holes=ready_holes,
            hole_metrics=tuple(hole_metrics),
        )
