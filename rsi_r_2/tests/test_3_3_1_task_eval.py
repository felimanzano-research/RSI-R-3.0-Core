"""Subpoint 3.3.1 tests: zero-leakage solve_task, anytime (dag_gates, compressed_nodes) B&B, and evaluate."""
import ast
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V, scalar_bool_truth
from circuit import CircuitDAG, audit_bank_summary
from task_families import CONTRACTS, macro_mux, make_bank
from baselines import exact_dag_synth
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import evaluate, solve_task


class Step3Subpoint3Part1TaskEvalTests(unittest.TestCase):
    def test_portability_clean_layer_imports_and_zero_penalty_constants(self):
        layer_tasks = {'contextual_memory', 
            'core', 'circuit', 'task_families', 'reachability',
            'search', 'policy', 'stitch', 'resource_meter',
        }
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10', 'MAX_CIRCUIT_PENALTY',
        )

        t_src = (ROOT / 'tasks.py').read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, t_src)
        for tok in legacy_tokens:
            self.assertNotIn(tok, t_src)
        tree = ast.parse(t_src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | layer_tasks)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | layer_tasks)

        test_src = Path(__file__).read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, test_src)
        for node in ast.walk(ast.parse(test_src)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_leakage_guard_and_hidden_row_flip_invariance(self):
        hyb_bank = make_bank(60331, count=4, width=3, family='modular', max_depth=3, contract='hybrid')

        # 1. Passing raw `task` (with `'expected'`) to `solve_task` is strictly rejected!
        with self.assertRaisesRegex(ValueError, 'Leakage guard'):
            solve_task(hyb_bank[0], policy=OCCAM_SEMANTIC_POLICY)

        # 2. Evaluate on `hyb_bank`, then construct two hidden-row counterfactual banks with
        #    IDENTICAL `observed_mask` and `visible_expected`:
        #      - `matched_hidden_bank`: hidden bits match the synthesized circuit (so `solved == consistent`)
        #      - `opposed_hidden_bank`: hidden bits oppose the synthesized circuit (so `solved == 0`)
        #    Verify `evaluate` produces the EXACT same ASTs, expansion counts, and observational metrics!
        res_orig = evaluate(
            OCCAM_SEMANTIC_POLICY, hyb_bank,
            budget=800, anytime_refine_budget=150, record_traces=True,
        )
        self.assertGreaterEqual(res_orig['consistent'], 3)
        self.assertEqual(set(res_orig['traces']), {t['id'] for t in hyb_bank})

        matched_hidden_bank = copy.deepcopy(hyb_bank)
        opposed_hidden_bank = copy.deepcopy(hyb_bank)
        for t_match, t_opp, row in zip(matched_hidden_bank, opposed_hidden_bank, res_orig['rows']):
            self.assertNotIn('trace', row['stats'])
            obs_m = t_match['observed_mask']
            if row['term'] is not None:
                pred_tt = CircuitDAG.from_ast(row['term']).eval_truth_table(t_match['width'])
                t_match['expected'] = tuple(
                    t_match['expected'][i] if ((obs_m >> i) & 1) else pred_tt[i]
                    for i in range(len(pred_tt))
                )
                t_opp['expected'] = tuple(
                    t_opp['expected'][i] if ((obs_m >> i) & 1) else (1 - pred_tt[i])
                    for i in range(len(pred_tt))
                )

        res_match = evaluate(OCCAM_SEMANTIC_POLICY, matched_hidden_bank, budget=800, anytime_refine_budget=150)
        res_opp = evaluate(OCCAM_SEMANTIC_POLICY, opposed_hidden_bank, budget=800, anytime_refine_budget=150)

        self.assertEqual(res_match['consistent'], res_orig['consistent'])
        self.assertEqual(res_opp['consistent'], res_orig['consistent'])
        self.assertEqual(res_match['consistent_dag_gates'], res_orig['consistent_dag_gates'])
        self.assertEqual(res_opp['consistent_dag_gates'], res_orig['consistent_dag_gates'])
        self.assertEqual(res_match['total_expansions'], res_orig['total_expansions'])
        self.assertEqual(res_opp['total_expansions'], res_orig['total_expansions'])

        # Ex-post `solved` goes from `consistent` on `matched_hidden_bank` to `0` on `opposed_hidden_bank`!
        self.assertEqual(res_match['solved'], res_orig['consistent'])
        self.assertEqual(res_opp['solved'], 0)
        for r0, rm, ro in zip(res_orig['rows'], res_match['rows'], res_opp['rows']):
            self.assertEqual(r0['term'], rm['term'])
            self.assertEqual(r0['term'], ro['term'])

        self.assertGreater(audit_bank_summary(res_orig, {t['id']: t for t in hyb_bank}), 0)
        self.assertGreater(audit_bank_summary(res_match, {t['id']: t for t in matched_hidden_bank}), 0)
        self.assertGreater(audit_bank_summary(res_opp, {t['id']: t for t in opposed_hidden_bank}), 0)

    def test_anytime_dag_and_library_compression_across_all_contracts(self):
        # 1. All 4 contracts (`extensional`, `mcsp`, `inductive`, `hybrid`) pass `audit_bank_summary`
        #    with ZERO penalty mixing on both unsolved (`budget=2`) and solved (`budget=800`) runs!
        for contract in CONTRACTS:
            bk = make_bank(60333, count=3, width=3, family='modular', max_depth=3, contract=contract)
            res_tight = evaluate(ANCESTOR, bk, contract=contract, budget=2)
            self.assertEqual(res_tight['solved'], 0)
            self.assertEqual(res_tight['solved_dag_gates'], 0)
            self.assertIsNone(res_tight['mean_dag_gates_solved'])
            self.assertEqual(audit_bank_summary(res_tight, {t['id']: t for t in bk}), 0)

            res_full = evaluate(
                OCCAM_SEMANTIC_POLICY, bk, contract=contract,
                budget=800, anytime_refine_budget=200,
            )
            self.assertEqual(res_full['consistent'], 3)
            self.assertGreater(audit_bank_summary(res_full, {t['id']: t for t in bk}), 0)

        # 2. Exact `dag_gates` agreement with `exact_dag_synth` on `w = 3` MCSP modular tasks
        mcsp_tasks = make_bank(60333, count=4, width=3, family='modular', max_depth=3, contract='mcsp')
        ref_exact = exact_dag_synth(mcsp_tasks, max_gates=5, max_depth=3)
        res_occam = evaluate(
            OCCAM_SEMANTIC_POLICY, mcsp_tasks,
            budget=2000, anytime_refine_budget=None,
        )
        self.assertEqual(res_occam['solved'], 4)
        self.assertEqual(res_occam['solved_dag_gates'], ref_exact['solved_dag_gates'])

        # 3. Lexicographic `(dag_gates, compressed_nodes)` upgrade with learned `DualLibrary`:
        mux_corpus = tuple(
            macro_mux(C('op_xor', V('x0'), V('x1')), V(a), V(b))
            for a, b in (('x2', 'x3'), ('x3', 'x2'), ('x1', 'x3'))
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        self.assertEqual(len(lib_mux.task_primitives), 1)

        nested_5 = [
            dict(
                id='nested_mux5',
                width=5,
                family='mux_routing',
                contract='mcsp',
                expected=scalar_bool_truth(
                    macro_mux(V('x0'), macro_mux(V('x1'), V('x2'), V('x3')), V('x4')), 5
                ),
            )
        ]
        r_no_lib = evaluate(OCCAM_SEMANTIC_POLICY, nested_5, dual_library=EMPTY_LIBRARY, max_depth=2, budget=600)
        r_with_lib = evaluate(OCCAM_SEMANTIC_POLICY, nested_5, dual_library=lib_mux, max_depth=2, budget=600)

        self.assertEqual(r_no_lib['solved'], 0)
        self.assertEqual(r_with_lib['solved'], 1)
        self.assertLess(r_with_lib['solved_compressed_nodes'], r_with_lib['solved_tree_nodes'])
        self.assertEqual(
            audit_bank_summary(r_with_lib, {'nested_mux5': nested_5[0]}, extra_defs=lib_mux.task_extra_defs),
            32,
        )

        # 4. Adversarial `Policy.prune = 1` (prunes 100% of nodes) STILL solves tasks via two-tier deferral!
        adv_prune_pol = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=1,
        )
        r_adv = evaluate(adv_prune_pol, mcsp_tasks[:2], budget=1500, anytime_refine_budget=250)
        self.assertEqual(r_adv['solved'], 2)
        self.assertGreater(r_adv['total_policy_deferred'], 0)
        self.assertGreater(r_adv['total_deferred_reactivated'], 0)


if __name__ == '__main__':
    unittest.main()
