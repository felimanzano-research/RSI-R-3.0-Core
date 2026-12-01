"""Subpoint 3.3.2 tests: leak-free Paired Occam Parsimony Gate (`paired_obs_comparison` & `improves`)."""
import copy
from pathlib import Path
import random
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from task_families import banks, macro_mux, make_bank
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import (
    evaluate, improves, observational_projection, paired_obs_comparison,
)


class Step3Subpoint3Part2OccamGateTests(unittest.TestCase):
    def test_zero_leakage_invariance_under_hidden_truth_corruption(self):
        b_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        r_anc = evaluate(ANCESTOR, b_hyb, budget=800, anytime_refine_budget=80, verify_vm=False)
        r_occ = evaluate(OCCAM_SEMANTIC_POLICY, b_hyb, budget=800, anytime_refine_budget=80, verify_vm=False)

        comp_clean = paired_obs_comparison(r_occ, r_anc)
        self.assertTrue(comp_clean.accepted)
        self.assertEqual(comp_clean.reason, 'coverage_gain')
        self.assertTrue(improves(r_occ, r_anc))

        # Corrupt ALL ex-post ground-truth fields (`solved`, `overfit_count`, `solved_dag_gates`, etc.)
        # in BOTH summaries and verify `paired_obs_comparison` & `improves` return the IDENTICAL object!
        corrupt_occ = copy.deepcopy(r_occ)
        corrupt_anc = copy.deepcopy(r_anc)
        corrupt_occ['solved'] = 0
        corrupt_occ['overfit_count'] = 999
        corrupt_occ['solved_dag_gates'] = 99999
        corrupt_anc['solved'] = 6
        corrupt_anc['overfit_count'] = 0
        corrupt_anc['solved_dag_gates'] = 1
        for row in corrupt_occ['rows']:
            row['solved'] = False
        for row in corrupt_anc['rows']:
            row['solved'] = True

        self.assertEqual(observational_projection(corrupt_occ), observational_projection(r_occ))
        self.assertEqual(paired_obs_comparison(corrupt_occ, corrupt_anc), comp_clean)
        self.assertTrue(improves(corrupt_occ, corrupt_anc))

        # Also verify explicit validation errors on mismatched bank IDs or sizes
        truncated_ref = copy.deepcopy(r_anc)
        truncated_ref['rows'] = truncated_ref['rows'][:-1]
        with self.assertRaisesRegex(ValueError, 'equal bank size'):
            improves(r_occ, truncated_ref)

        renamed_ref = copy.deepcopy(r_anc)
        renamed_ref['rows'][0]['id'] = 'mismatched_id'
        with self.assertRaisesRegex(ValueError, 'matching, unique task IDs'):
            improves(r_occ, renamed_ref)

    def test_paired_occam_vetoes_myopic_anti_occam_shortcuts_and_accepts_genuine_gains(self):
        # Reproduce the exact RSI-R 1.0 pathology on `banks(60332)` under `inductive` and `hybrid`:
        # `anti_occam_holes` (`queue = holes - nodes`) finishes in FEWER expansions than `OCCAM_SEMANTIC_POLICY`
        # (`256 < 317` on `inductive`) AND hits `6/6` consistent vs `ANCESTOR`'s `3/6`,
        # YET bloats circuit DAG gates (`30` vs `15`) and gets `0/6` on `transfer (w=4)`!
        anti_occam_holes = Policy(
            queue=C('p_sub', V('holes'), V('nodes')),
            hole=0,
            prune=V('refuted'),
        )
        anti_occam_dfs = Policy(
            queue=C('p_sub', 0, V('nodes')),
            hole=0,
            prune=V('refuted'),
        )

        for contract in ('inductive', 'hybrid'):
            b = banks(60332, 0, count=6, width=3, max_depth=3, contract=contract)
            r_anc = evaluate(ANCESTOR, b['development'], contract=contract, budget=800, anytime_refine_budget=80, verify_vm=False)
            r_occ = evaluate(OCCAM_SEMANTIC_POLICY, b['development'], contract=contract, budget=800, anytime_refine_budget=80, verify_vm=False)
            r_holes = evaluate(anti_occam_holes, b['development'], contract=contract, budget=800, anytime_refine_budget=80, verify_vm=False)
            r_dfs = evaluate(anti_occam_dfs, b['development'], contract=contract, budget=800, anytime_refine_budget=80, verify_vm=False)

            # 1. `OCCAM_SEMANTIC_POLICY` beats `ANCESTOR` cleanly (`delta_common_dag_gates <= 0`, `6 > 3`)
            c_occ_anc = paired_obs_comparison(r_occ, r_anc)
            self.assertTrue(c_occ_anc.accepted)
            self.assertEqual(c_occ_anc.reason, 'coverage_gain')
            self.assertLessEqual(c_occ_anc.delta_common_dag_gates, 0)

            # 2. `anti_occam_holes` is VETOED against BOTH `ANCESTOR` (despite `6 > 3` consistent!)
            #    AND `OCCAM_SEMANTIC_POLICY` (despite fewer expansions `256 < 317` on `inductive`!)
            c_holes_anc = paired_obs_comparison(r_holes, r_anc)
            self.assertFalse(c_holes_anc.accepted)
            self.assertEqual(c_holes_anc.reason, 'occam_gate_bloat')
            self.assertGreater(c_holes_anc.delta_common_dag_gates, 0)

            c_holes_occ = paired_obs_comparison(r_holes, r_occ)
            self.assertFalse(c_holes_occ.accepted)
            self.assertEqual(c_holes_occ.reason, 'occam_gate_bloat')

            c_dfs_occ = paired_obs_comparison(r_dfs, r_occ)
            self.assertFalse(c_dfs_occ.accepted)
            self.assertEqual(c_dfs_occ.reason, 'occam_gate_bloat')

            # 3. Conversely, `OCCAM_SEMANTIC_POLICY` DOES strictly improve over `anti_occam_holes`
            #    via `dag_parsimony_gain` (`15 < 30` / `15 < 28` DAG gates at `6 == 6` consistent)!
            c_occ_over_holes = paired_obs_comparison(r_occ, r_holes)
            self.assertTrue(c_occ_over_holes.accepted)
            self.assertEqual(c_occ_over_holes.reason, 'dag_parsimony_gain')

    def test_ast_compression_gain_effort_gain_irreflexivity_and_universal_asymmetry(self):
        # 1. `ast_compression_gain`: Stitch `lib_mux` compresses `mux_routing` ASTs (`compressed_nodes` drops!)
        #    at equal `consistent` and equal/non-worse `dag_gates` -> accepted!
        mux_tasks = make_bank(60335, count=3, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        mux_corpus = tuple(
            macro_mux(C('op_xor', V('x0'), V('x1')), V(a), V(b))
            for a, b in (('x2', 'x3'), ('x3', 'x2'), ('x1', 'x3'))
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        r_base_lib = evaluate(OCCAM_SEMANTIC_POLICY, mux_tasks, dual_library=EMPTY_LIBRARY, budget=1200, verify_vm=False)
        r_with_lib = evaluate(OCCAM_SEMANTIC_POLICY, mux_tasks, dual_library=lib_mux, budget=1200, verify_vm=False)
        comp_lib = paired_obs_comparison(r_with_lib, r_base_lib)
        self.assertTrue(comp_lib.accepted)
        self.assertIn(comp_lib.reason, ('ast_compression_gain', 'dag_parsimony_gain'))
        self.assertFalse(improves(r_base_lib, r_with_lib))

        # 2. `effort_gain` vs `insufficient_gain`: same coverage, same `dag_gates`, same `compressed_nodes`,
        #    better hole ordering (`hole = -remaining` vs `hole = 0`) saves > 2% expansions -> accepted!
        pol_hole0 = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=0,
            prune=V('refuted'),
            library=OCCAM_SEMANTIC_POLICY.library,
        )
        r_h0 = evaluate(pol_hole0, mux_tasks, budget=1200, anytime_refine_budget=None, verify_vm=False)
        r_hbest = evaluate(OCCAM_SEMANTIC_POLICY, mux_tasks, budget=1200, anytime_refine_budget=None, verify_vm=False)
        if (r_hbest['consistent'] == r_h0['consistent']
                and r_hbest['consistent_dag_gates'] == r_h0['consistent_dag_gates']
                and r_hbest['consistent_compressed_nodes'] == r_h0['consistent_compressed_nodes']
                and r_hbest['total_expansions'] < r_h0['total_expansions']):
            comp_eff = paired_obs_comparison(r_hbest, r_h0, min_effort_gain_ratio=0.01)
            self.assertTrue(comp_eff.accepted)
            self.assertEqual(comp_eff.reason, 'effort_gain')

        # Sub-threshold expansion saving (`1` expansion out of `1000`, < 2% = 20) is rejected as noise!
        synth_ref = dict(
            consistent=2,
            total_expansions=1000,
            rows=[
                dict(id='a', consistent=True, dag_gates=3, compressed_nodes=7, tree_nodes=7),
                dict(id='b', consistent=True, dag_gates=4, compressed_nodes=9, tree_nodes=9),
            ],
        )
        synth_tiny = copy.deepcopy(synth_ref)
        synth_tiny['total_expansions'] = 995
        c_tiny = paired_obs_comparison(synth_tiny, synth_ref, min_effort_gain_ratio=0.02)
        self.assertFalse(c_tiny.accepted)
        self.assertEqual(c_tiny.reason, 'insufficient_gain')

        # AST node bloat at equal `dag_gates` (`delta_common_dag_gates == 0`, `delta_common_compressed_nodes > 0`) rejected!
        synth_node_bloat = copy.deepcopy(synth_ref)
        synth_node_bloat['total_expansions'] = 200
        synth_node_bloat['rows'][0]['compressed_nodes'] = 9
        c_nb = paired_obs_comparison(synth_node_bloat, synth_ref)
        self.assertFalse(c_nb.accepted)
        self.assertEqual(c_nb.reason, 'occam_node_bloat')

        # 3. Universal irreflexivity & universal asymmetry fuzz check across 200 random synthetic bank summaries!
        rng = random.Random(20260332)
        pool = []
        for _ in range(40):
            rows = []
            cons_cnt = 0
            for tid in ('t0', 't1', 't2', 't3'):
                is_c = rng.choice((True, False))
                if is_c:
                    cons_cnt += 1
                    g = rng.randint(2, 6)
                    cn = 2 * g + 1 - rng.choice((0, 2))
                    rows.append(dict(id=tid, consistent=True, dag_gates=g, compressed_nodes=cn, tree_nodes=2 * g + 1))
                else:
                    rows.append(dict(id=tid, consistent=False, dag_gates=None, compressed_nodes=None, tree_nodes=None))
            pool.append(dict(consistent=cons_cnt, total_expansions=rng.randint(50, 2000), rows=rows))

        for s in pool:
            self.assertFalse(improves(s, s))
        for _ in range(200):
            sa = rng.choice(pool)
            sb = rng.choice(pool)
            if improves(sa, sb):
                self.assertFalse(improves(sb, sa), 'Asymmetry violated in improves()!')


if __name__ == '__main__':
    unittest.main()
