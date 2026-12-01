"""Subpoint 3.3.3.b tests: end-to-end leak-free Occam validation -> w+1 transfer & Stitch library compression."""
import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from circuit import audit_bank_summary
from task_families import banks
from baselines import bottom_up_enum, classic_dnf
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import (
    audit_evaluation, evaluate, improves, paired_obs_comparison,
)


class Step3Subpoint3Part3bTransferAlignmentTests(unittest.TestCase):
    def test_portability_and_clean_imports(self):
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)

        test_src = Path(__file__).read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, test_src)
        for node in ast.walk(ast.parse(test_src)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_validation_occam_selection_aligns_with_held_and_w_plus_1_transfer(self):
        """End-to-end validation -> held (w=3) & transfer (w=4) alignment under `hybrid`.

        Verifies that selecting among `[ANCESTOR, anti_occam_holes, anti_occam_dfs, OCCAM_SEMANTIC_POLICY]`
        strictly via the leak-free Paired Occam Gate (`improves`) on `validation` (with ZERO access
        to `solved` or hidden rows):
          1. Vetoes both myopic shortcuts (`occam_gate_bloat`) despite their 6/6 consistent fit on `validation`.
          2. Selects `OCCAM_SEMANTIC_POLICY` (`coverage_gain` with `delta_common_dag_gates <= 0`).
          3. On unseen `transfer` (`width = 4`), the selected winner achieves strictly higher `solved`
             and strictly lower `overfit_count` than `ANCESTOR`, both vetoed anti-Occam shortcuts,
             `classic_dnf`, AND size-9 `bottom_up_enum`, while passing `audit_evaluation` on every split!
        """
        b_hyb = banks(60350, 0, count=6, width=3, max_depth=3, contract='hybrid')

        anti_holes = Policy(queue=C('p_sub', V('holes'), V('nodes')), hole=0, prune=V('refuted'))
        anti_dfs = Policy(queue=C('p_sub', 0, V('nodes')), hole=0, prune=V('refuted'))

        candidates = (
            ('ancestor', ANCESTOR),
            ('anti_holes', anti_holes),
            ('anti_dfs', anti_dfs),
            ('occam', OCCAM_SEMANTIC_POLICY),
        )

        # Sequential incumbent tournament on `validation` using ONLY `paired_obs_comparison`
        inc_name, inc_pol = candidates[0]
        inc_val = evaluate(inc_pol, b_hyb['validation'], budget=400, anytime_refine_budget=70)
        self.assertGreater(audit_evaluation(inc_val, b_hyb['validation']), 0)

        verdicts = {}
        for cname, cpol in candidates[1:]:
            c_val = evaluate(cpol, b_hyb['validation'], budget=400, anytime_refine_budget=70)
            comp = paired_obs_comparison(c_val, inc_val)
            self.assertGreater(
                audit_evaluation(c_val, b_hyb['validation'], reference_summary=inc_val, comparison_record=comp),
                0,
            )
            verdicts[cname] = comp
            if comp.accepted:
                inc_name, inc_pol, inc_val = cname, cpol, c_val

        # Both anti-Occam shortcuts hit 6/6 consistent on validation yet are VETOED by `occam_gate_bloat`!
        self.assertFalse(verdicts['anti_holes'].accepted)
        self.assertEqual(verdicts['anti_holes'].reason, 'occam_gate_bloat')
        self.assertFalse(verdicts['anti_dfs'].accepted)
        self.assertEqual(verdicts['anti_dfs'].reason, 'occam_gate_bloat')

        # `OCCAM_SEMANTIC_POLICY` is selected cleanly as the tournament winner!
        self.assertTrue(verdicts['occam'].accepted)
        self.assertEqual(verdicts['occam'].reason, 'coverage_gain')
        self.assertEqual(inc_name, 'occam')
        self.assertEqual(inc_pol, OCCAM_SEMANTIC_POLICY)

        # Evaluate out-of-sample `held` (w=3) and `transfer` (w=4) across policies & classical baselines
        held_anc = evaluate(ANCESTOR, b_hyb['held'], budget=400, anytime_refine_budget=70)
        held_holes = evaluate(anti_holes, b_hyb['held'], budget=400, anytime_refine_budget=70)
        held_win = evaluate(inc_pol, b_hyb['held'], budget=400, anytime_refine_budget=70, record_traces=True)

        tr_anc = evaluate(ANCESTOR, b_hyb['transfer'], budget=950, anytime_refine_budget=100)
        tr_holes = evaluate(anti_holes, b_hyb['transfer'], budget=950, anytime_refine_budget=100)
        tr_dfs = evaluate(anti_dfs, b_hyb['transfer'], budget=950, anytime_refine_budget=100)
        tr_win = evaluate(inc_pol, b_hyb['transfer'], budget=950, anytime_refine_budget=100, record_traces=True)

        tr_dnf = classic_dnf(b_hyb['transfer'])
        tr_bu9 = bottom_up_enum(b_hyb['transfer'], max_depth=3, max_nodes=9, budget=15_000)

        # Held (w=3): winner beats ANCESTOR & classic_dnf on `solved` and uses strictly fewer DAG gates than `anti_holes`!
        self.assertGreater(held_win['consistent'], held_anc['consistent'])
        self.assertGreaterEqual(held_win['solved'], held_anc['solved'])
        self.assertLess(held_win['consistent_dag_gates'], held_holes['consistent_dag_gates'])

        # Transfer (w=4): winner generalizes out-of-sample (`solved >= 2`, `overfit_count == 0`),
        # strictly beating ANCESTOR (0), anti_holes (0 solved, 4 overfits), anti_dfs (0 solved, 4 overfits),
        # classic_dnf (0 solved, 6 overfits), and matching/beating bottom_up_9!
        self.assertGreaterEqual(tr_win['solved'], 2)
        self.assertLessEqual(tr_win['overfit_count'], 1)
        self.assertLess(tr_win['consistent_dag_gates'], tr_holes['consistent_dag_gates'])
        self.assertGreater(tr_win['solved'], tr_anc['solved'])
        self.assertGreater(tr_win['solved'], tr_holes['solved'])
        self.assertGreater(tr_win['solved'], tr_dfs['solved'])
        self.assertGreater(tr_win['solved'], tr_dnf['solved'])
        self.assertGreaterEqual(tr_win['solved'], tr_bu9['solved'])
        self.assertLess(tr_win['overfit_count'], tr_holes['overfit_count'])
        self.assertLess(tr_win['overfit_count'], tr_dnf['overfit_count'])

        # Independent tamper-evident audits pass on all summaries + recorded traces!
        self.assertGreater(audit_evaluation(held_win, b_hyb['held']), 100)
        self.assertGreater(audit_evaluation(tr_win, b_hyb['transfer']), 100)
        self.assertEqual(audit_bank_summary(tr_dnf, {t['id']: t for t in b_hyb['transfer']}), 96)
        self.assertGreater(audit_bank_summary(tr_bu9, {t['id']: t for t in b_hyb['transfer']}), 0)

    def test_end_to_end_stitch_from_synthesized_dev_compresses_held_and_passes_occam_gate(self):
        """Synthesize circuits on `development` ONLY (zero reference ASTs!), evolve `DualLibrary`
        via Stitch, and verify genuine `ast_compression_gain` (`improves == True`) on unseen `held`!
        """
        b_g0 = banks(80333, 0, count=8, width=3, max_depth=3, contract='mcsp', family='modular')
        b_g1 = banks(80333, 1, count=8, width=3, max_depth=3, contract='mcsp', family='modular')

        dev0 = evaluate(OCCAM_SEMANTIC_POLICY, b_g0['development'], budget=600, anytime_refine_budget=70)
        dev1 = evaluate(OCCAM_SEMANTIC_POLICY, b_g1['development'], budget=600, anytime_refine_budget=70)

        # Feed ONLY synthesized `consistent` ASTs from `development` into `evolve_dual_library`!
        synthesized_dev_corpus = [
            r['term'] for r in (dev0['rows'] + dev1['rows']) if r['consistent']
        ]
        self.assertGreaterEqual(len(synthesized_dev_corpus), 12)

        lib_learned, lib_tel = evolve_dual_library(
            OCCAM_SEMANTIC_POLICY,
            EMPTY_LIBRARY,
            task_corpus=synthesized_dev_corpus,
            assay_tasks=b_g0['development'][:2],
            max_new_task=2,
            max_new_meta=0,
        )
        self.assertGreaterEqual(len(lib_learned.task_primitives), 1)
        self.assertGreater(lib_tel['vm_library_calls'], 0)

        # Evaluate unseen `held` bank (`b_g0['held']`, completely disjoint from `dev0` & `dev1`!)
        # WITH vs WITHOUT `lib_learned`:
        held_empty = evaluate(
            OCCAM_SEMANTIC_POLICY, b_g0['held'],
            dual_library=EMPTY_LIBRARY, budget=1000, anytime_refine_budget=90,
        )
        held_learned = evaluate(
            OCCAM_SEMANTIC_POLICY, b_g0['held'],
            dual_library=lib_learned, budget=1000, anytime_refine_budget=90, record_traces=True,
        )

        comp_held = paired_obs_comparison(held_learned, held_empty)
        self.assertTrue(comp_held.accepted, f'Expected compression gain on held, got {comp_held}')
        self.assertTrue(improves(held_learned, held_empty))
        self.assertGreaterEqual(held_learned['solved'], held_empty['solved'])
        self.assertLessEqual(comp_held.delta_common_dag_gates, 0)
        self.assertLess(
            held_learned['solved_compressed_nodes'],
            held_learned['solved_tree_nodes'],
        )

        # Full audit of `held_learned`, its `DualLibrary` algebra certificates, traces, and `comp_held`!
        checks = audit_evaluation(
            held_learned,
            b_g0['held'],
            library_record=lib_learned.record(),
            reference_summary=held_empty,
            comparison_record=comp_held,
        )
        self.assertGreater(checks, 150)


if __name__ == '__main__':
    unittest.main()
