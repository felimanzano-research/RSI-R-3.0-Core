"""Subpoint 4.1.2 tests: VM `curate_conflicts` (`nonneg_rank` invariant) and `HindsightFilter`."""
import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from meta_cegar import BundleQuotientArena
from task_families import banks
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY,
    Policy, are_policies_equivalent,
)
from stitch import DualLibrary, MetaPrimitive
from tasks import evaluate
from hindsight import (
    HindsightFilter, TraceConflict, build_conflict_features,
    curate_conflicts, extract_bank_conflicts,
)


def _const_ast(n):
    if n in (0, 1):
        return n
    half = _const_ast(n // 2)
    doubled = C('p_add', half, half)
    return C('p_add', doubled, 1) if (n % 2 == 1) else doubled


def _eq_zero(expr, then_b, else_b):
    return C(
        'p_ifpos',
        expr,
        else_b,
        C('p_ifpos', C('p_sub', 0, expr), else_b, then_b),
    )


class Step4Subpoint1Part2CurationFilterTests(unittest.TestCase):
    def test_portability_and_layer_hygiene(self):
        layer_hindsight = {'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks'}
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10', 'MAX_CIRCUIT_PENALTY',
        )

        h_src = (ROOT / 'hindsight.py').read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, h_src)
        for tok in legacy_tokens:
            self.assertNotIn(tok, h_src)
        for node in ast.walk(ast.parse(h_src)):
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | layer_hindsight)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | layer_hindsight)

        test_src = Path(__file__).read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, test_src)
        for node in ast.walk(ast.parse(test_src)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_curate_conflicts_vm_scoring_veto_and_nonneg_rank_invariance(self):
        b_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        summary_anc = evaluate(
            ANCESTOR, b_hyb, budget=800, anytime_refine_budget=80, record_traces=True
        )
        raw_confs, _ = extract_bank_conflicts(summary_anc, max_per_task=12, max_total=30)
        self.assertGreaterEqual(len(raw_confs), 8)

        # Include one synthetic conflict with negative `gain` (ancestor larger than detour) so
        # `hindsight = gain` exercises both negative-score veto (`gain < 0`) and positive ranking (`gain >= 0`)!
        neg_gain_feats = build_conflict_features(
            (3000, 1000, 9, 2, 2, 1, 0, 500, 250, 500, 0, 0),
            (1000, 500, 3, 1, 1, 1, 0, 250, 500, 125, 250, 1000),
            ancestor_enq_pop=1,
            ancestor_pop_step=10,
            solution_pop_step=15,
            ancestor_tier=0,
            detour_tier=0,
            ancestor_priority=3.0,
            detour_priority=1.0,
            steps_to_goal=2,
        )
        self.assertLess(neg_gain_feats[10], 0)
        neg_conf = TraceConflict(
            task_id='synth_neg',
            ancestor_id=10,
            detour_id=11,
            ancestor_enq_pop=1,
            detour_pop_step=5,
            ancestor_pop_step=10,
            solution_pop_step=15,
            ancestor_tier=0,
            detour_tier=0,
            ancestor_priority=3.0,
            detour_priority=1.0,
            ancestor_features=(3000, 1000, 9, 2, 2, 1, 0, 500, 250, 500, 0, 0),
            detour_features=(1000, 500, 3, 1, 1, 1, 0, 250, 500, 125, 250, 1000),
            conflict_features=neg_gain_feats,
        )
        pool = raw_confs + (neg_conf,)

        # 1. Constant non-negative policies (`hindsight = 0` vs `hindsight = 1` vs `p_add(1, 1)`)
        #    are universally `nonneg_rank`-equivalent and MUST select the IDENTICAL curated tuple!
        pol_h0 = ANCESTOR
        pol_h1 = Policy(V('cost'), 0, 0, 0, 1, V('cost'))
        pol_h2 = Policy(V('cost'), 0, 0, 0, C('p_add', 1, 1), V('cost'))
        self.assertTrue(are_policies_equivalent(pol_h0, pol_h1))
        self.assertTrue(are_policies_equivalent(pol_h1, pol_h2))

        cur_0, rep_0 = curate_conflicts(pol_h0, pool, max_keep=6)
        cur_1, rep_1 = curate_conflicts(pol_h1, pool, max_keep=6)
        cur_2, rep_2 = curate_conflicts(pol_h2, pool, max_keep=6)
        self.assertEqual(cur_0, cur_1)
        self.assertEqual(cur_1, cur_2)
        self.assertEqual(len(cur_0), 6)
        self.assertEqual(rep_0['vetoed_count'], 0)
        self.assertEqual(rep_0['vm_hindsight_calls'], len(pool))

        # 2. Non-constant `nonneg_rank`-equivalent policies with learned `mabs_0`:
        #    `f(gain) = gain` vs `g(gain) = p_ifpos(gain, mabs_0(gain, 1), gain)` where `mabs_0(a, b) = p_add(a, b)`
        #    (Wait: at `gain = CAP`, `p_add(CAP, 1) == CAP == p_add(CAP-1, 1)`! Instead use `holes`-bounded `cost` (`0..1000`):
        #     `f = p_sub(gain, 0)` vs `g = p_ifpos(p_sub(1000, gain), gain, gain)` or `cost` vs `p_add(cost, 1)` (`cost <= 1000 < CAP`)!)
        lib_meta = DualLibrary(
            meta_primitives=(
                MetaPrimitive('mabs_0', ('a', 'b'), C('p_max', V('a'), V('b')), 2, uses=3),
            )
        )
        # On `hindsight` context (`cost in 0..1000 < CAP`), `p_ifpos(gain, p_add(cost, 1), p_sub(0, 1))`
        # and `p_ifpos(gain, mabs_0(cost, cost), p_sub(0, nodes))` are BOTH:
        #   - `< 0` iff `gain <= 0`,
        #   - strictly ordered by `cost` on `gain > 0`!
        p_rank_a = Policy(
            V('cost'), 0, 0, 0,
            C('p_ifpos', V('gain'), C('p_add', V('cost'), 1), C('p_sub', 0, 1)),
            V('cost'),
            extra_ops=lib_meta.meta_extra_ops,
        )
        p_rank_b = Policy(
            V('cost'), 0, 0, 0,
            C('p_ifpos', V('gain'), C('mabs_0', V('cost'), V('cost')), C('p_sub', 0, V('nodes'))),
            V('cost'),
            extra_ops=lib_meta.meta_extra_ops,
        )
        self.assertTrue(are_policies_equivalent(p_rank_a, p_rank_b))

        cur_ra, rep_ra = curate_conflicts(p_rank_a, pool, max_keep=5, dual_library=lib_meta)
        cur_rb, rep_rb = curate_conflicts(p_rank_b, pool, max_keep=5, dual_library=lib_meta)
        self.assertEqual(cur_ra, cur_rb)
        self.assertGreaterEqual(rep_ra['vetoed_count'], 1)
        self.assertNotIn(neg_conf, cur_ra)

        # 3. Global veto `hindsight = -1` rejects 100% of conflicts (`selected == 0`)
        pol_veto_all = Policy(V('cost'), 0, 0, 0, C('p_sub', 0, 1), V('cost'))
        cur_none, rep_none = curate_conflicts(pol_veto_all, pool, max_keep=10)
        self.assertEqual(cur_none, ())
        self.assertEqual(rep_none['vetoed_count'], len(pool))
        self.assertEqual(rep_none['eligible_count'], 0)

    def test_hindsight_filter_vm_agreement_cegar_invariance_and_meta_passthrough(self):
        b_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        summary_anc = evaluate(
            ANCESTOR, b_hyb, budget=800, anytime_refine_budget=80, record_traces=True
        )
        raw_confs, _ = extract_bank_conflicts(summary_anc, max_per_task=15, max_total=32)
        curated, _ = curate_conflicts(ANCESTOR, raw_confs, max_keep=24)
        self.assertGreaterEqual(len(curated), 8)

        hinge_op = ('mabs_0', ('a', 'b'), C('p_ifpos', C('p_sub', V('a'), V('b')), C('p_sub', V('a'), V('b')), 0))
        extra_ops = (hinge_op,)
        arena = BundleQuotientArena(extra_ops=extra_ops)

        h_filter = HindsightFilter(
            curated,
            extra_ops=extra_ops,
            incumbent=ANCESTOR,
            arena=arena,
            min_resolve_ratio=0.30,
            max_premature_deferrals=0,
            allow_unchanged_queue_prune=True,
        )

        # 1. `ANCESTOR` resolves 0 of its own trace conflicts, yet passes via `passthrough_non_queue_prune`
        #    when `allow_unchanged_queue_prune=True` (and is rejected when `False`)!
        v_anc = h_filter.evaluate_policy(ANCESTOR)
        self.assertEqual(v_anc.resolved_count, 0)
        self.assertFalse(v_anc.queue_or_prune_changed)
        self.assertTrue(v_anc.passed)
        self.assertEqual(v_anc.reason, 'passthrough_non_queue_prune')
        self.assertEqual(h_filter.verify_against_vm(ANCESTOR), len(curated))

        strict_filter = HindsightFilter(
            curated, extra_ops=extra_ops, incumbent=ANCESTOR,
            min_resolve_ratio=0.30, allow_unchanged_queue_prune=False,
        )
        v_anc_strict = strict_filter.evaluate_policy(ANCESTOR)
        self.assertFalse(v_anc_strict.passed)
        self.assertEqual(v_anc_strict.reason, 'insufficient_resolution')

        # 2. Pure second-order (`meta_only`) and pure `hole`-slot mutations pass through cleanly!
        meta_mut = Policy(V('cost'), 0, 0, MDL_REFERENCE_POLICY.library, 1, C('p_sub', V('cost'), V('gain')))
        hole_mut = Policy(V('cost'), C('p_sub', 0, V('remaining')), 0, 0, 0, V('cost'))
        self.assertTrue(h_filter(meta_mut))
        self.assertTrue(h_filter(hole_mut.body))
        self.assertEqual(h_filter.evaluate_policy(meta_mut).reason, 'passthrough_non_queue_prune')
        self.assertEqual(h_filter.evaluate_policy(hole_mut).reason, 'passthrough_non_queue_prune')

        # 3. Off-conflict `queue` change (needle `holes == 16`: agrees with `cost` on all `holes <= 6`
        #    in `curated`, so resolves 0 conflicts, YET is NOT universally `rank`-equivalent to `cost`!)
        #    MUST be detected as `queue_or_prune_changed == True` and REJECTED (`insufficient_resolution`)!
        needle_q = C('p_ifpos', C('p_sub', V('holes'), _const_ast(8)), 0, V('cost'))
        sneaky_pol = Policy(needle_q, 0, 0, 0, 0, V('cost'))
        v_sneaky = h_filter.evaluate_policy(sneaky_pol)
        self.assertTrue(v_sneaky.queue_or_prune_changed)
        self.assertEqual(v_sneaky.resolved_count, 0)
        self.assertFalse(v_sneaky.passed)
        self.assertEqual(v_sneaky.reason, 'insufficient_resolution')

        # 4. `OCCAM_SEMANTIC_POLICY` & `mabs_0`-compressed variant resolve conflicts via priority (`priority_resolved > 0`),
        #    pass `HindsightFilter`, and match `VM` bit-for-bit!
        occam_mabs = Policy(
            queue=C('p_add', V('cost'), C('mabs_0', V('residual'), V('matched'))),
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=V('refuted'),
            extra_ops=extra_ops,
        )
        for p_good in (OCCAM_SEMANTIC_POLICY, occam_mabs):
            vg = h_filter.evaluate_policy(p_good)
            self.assertTrue(vg.passed)
            self.assertEqual(vg.reason, 'resolved_threshold_met')
            self.assertGreaterEqual(vg.resolved_count, h_filter.required_resolved)
            self.assertGreater(vg.priority_resolved, 0)
            self.assertEqual(vg.premature_ancestor_deferrals, 0)
            self.assertEqual(h_filter.verify_against_vm(p_good), len(curated))

        # 5. Selective soft-deferral resolution (`tier_resolved > 0`) vs premature ancestor deferral rejection!
        #    Deferring high-residual states (`residual > 500`, or `residual > matched`) resolves detours via tier!
        selective_defer = Policy(
            queue=V('cost'),
            hole=0,
            prune=C('p_sub', V('residual'), V('matched')),
        )
        v_sel = h_filter.evaluate_policy(selective_defer)
        self.assertEqual(h_filter.verify_against_vm(selective_defer), len(curated))
        self.assertGreater(v_sel.tier_resolved + v_sel.priority_resolved, 0)

        # Deferring small/shallow states (`prune = 4 - nodes`) prematurely defers root/early ancestors (`tier_g=1 > tier_d=0`)!
        premature_defer = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=0,
            prune=C('p_sub', V('matched'), V('residual')),
        )
        v_prem = h_filter.evaluate_policy(premature_defer)
        self.assertEqual(h_filter.verify_against_vm(premature_defer), len(curated))
        self.assertGreater(v_prem.premature_ancestor_deferrals, 0)
        self.assertFalse(v_prem.passed)
        self.assertEqual(v_prem.reason, 'premature_ancestor_deferral')

        # 6. Exact `MetaCEGAR` equivalence-class invariance:
        #    `p_eq_1` and `p_eq_2` are universally equivalent (`are_policies_equivalent == True`)
        #    despite different ASTs (`holes + 1` vs `holes`, `0 - nodes` vs `0`) -> IDENTICAL verdict!
        p_eq_1 = Policy(V('holes'), 0, 0, 0, 0, V('cost'), extra_ops=extra_ops)
        p_eq_2 = Policy(C('p_add', V('holes'), 1), 0, C('p_sub', 0, V('nodes')), 0, 1, V('cost'), extra_ops=extra_ops)
        self.assertTrue(are_policies_equivalent(p_eq_1, p_eq_2, arena=arena))
        self.assertEqual(
            h_filter.evaluate_policy(p_eq_1, count_telemetry=False),
            h_filter.evaluate_policy(p_eq_2, count_telemetry=False),
        )

        # Empty filter edge case accepts cleanly
        empty_f = HindsightFilter(())
        self.assertTrue(empty_f(ANCESTOR))
        self.assertEqual(empty_f.evaluate_policy(ANCESTOR).reason, 'empty_filter')


if __name__ == '__main__':
    unittest.main()
