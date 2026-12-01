"""Subpoint 4.3.1.b tests: `guarded_library_step`, Occam rollback, `mabs_k` compression, and ablations."""
import ast
from collections import deque
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V, ast_nodes, scalar_bool_truth
from task_families import macro_mux, make_bank
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    are_policies_equivalent,
)
from stitch import EMPTY_LIBRARY, audit_dual_library
from tasks import evaluate
from rsi import (
    LibraryStepResult, RSIConfig, check_library_val_guard,
    guarded_library_step,
)


class Step4Subpoint3Part1bGuardedStitchTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1b_architecture(self):
        expected_rsi_deps = {
            'core', 'meta_cegar', 'task_families', 'circuit',
            'policy', 'stitch', 'tasks',
        }
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10',
        )

        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}

        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            for tok in legacy_tokens:
                self.assertNotIn(tok, src)
            deps = set()
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split('.')[0]
                        self.assertIn(top, stdlib | local_stems)
                        if top in local_stems and top != stem:
                            deps.add(top)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split('.')[0]
                    self.assertIn(top, stdlib | local_stems)
                    if top in local_stems and top != stem:
                        deps.add(top)
            if fname == 'rsi.py':
                self.assertTrue(expected_rsi_deps.issubset(deps))
                self.assertNotIn('baselines', deps)
            for d in deps:
                adj[d].add(stem)
                in_deg[stem] += 1

        q = deque(sorted(s for s, d in in_deg.items() if d == 0))
        topo = []
        while q:
            u = q.popleft()
            topo.append(u)
            for v in sorted(adj[u]):
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)
        self.assertEqual(len(topo), len(local_stems))

    def test_compressive_admission_corpus_rewrite_and_zero_leakage_invariance(self):
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )

        # 1. Strict improvement on MCSP modular validation (`val_improved:coverage_gain`)
        mcsp_split = make_bank(43122, count=3, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        res_mcsp = guarded_library_step(
            OCCAM_SEMANTIC_POLICY,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            development_bank=mcsp_split[:1],
            validation_bank=mcsp_split[1:],
            policy_archive=(ANCESTOR, OCCAM_SEMANTIC_POLICY),
            contract='mcsp',
            task_budget=350,
            anytime_refine_budget=70,
            verify_vm=False,
        )
        self.assertIsInstance(res_mcsp, LibraryStepResult)
        self.assertEqual(res_mcsp.proposed_task, ('abs_0',))
        self.assertEqual(res_mcsp.admitted_task, ('abs_0',))
        self.assertFalse(res_mcsp.reverted_task)
        self.assertTrue(res_mcsp.guard_passed)
        self.assertEqual(res_mcsp.guard_reason, 'val_improved:coverage_gain')
        self.assertTrue(any('abs_0' in repr(t) for t in res_mcsp.dev_corpus))
        self.assertGreater(audit_dual_library(json.loads(json.dumps(res_mcsp.dual_library.record()))), 10)

        # 2. Non-regressing admission on Hybrid modular validation + zero-leakage hidden-row flip invariance!
        hyb_split = make_bank(43125, count=3, width=3, family='mux_routing', max_depth=3, contract='hybrid')
        dev_bank = hyb_split[:1]
        val_bank = hyb_split[1:]

        res_hyb = guarded_library_step(
            OCCAM_SEMANTIC_POLICY,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            development_bank=dev_bank,
            validation_bank=val_bank,
            policy_archive=(ANCESTOR, OCCAM_SEMANTIC_POLICY),
            contract='hybrid',
            task_budget=350,
            anytime_refine_budget=70,
            verify_vm=False,
        )
        self.assertEqual(res_hyb.admitted_task, ('abs_0',))
        self.assertFalse(res_hyb.reverted_task)
        self.assertTrue(res_hyb.guard_passed)
        self.assertEqual(res_hyb.guard_reason, 'val_non_regressing')

        # Record strips all hidden-row ground-truth fields (`solved`, `overfit_count`)!
        rec = json.loads(json.dumps(res_hyb.record()))
        self.assertNotIn('solved', rec['validation_obs'])
        self.assertNotIn('overfit_count', rec['validation_obs'])
        for row in rec['validation_obs']['rows']:
            self.assertNotIn('solved', row)

        # Flip 100% of hidden rows in BOTH `dev_bank` and `val_bank` -> bit-for-bit identical Stitch decision!
        dev_flip = copy.deepcopy(dev_bank)
        val_flip = copy.deepcopy(val_bank)
        for task in dev_flip + val_flip:
            obs_m = task['observed_mask']
            task['expected'] = tuple(
                bit if ((obs_m >> i) & 1) else (1 - bit)
                for i, bit in enumerate(task['expected'])
            )

        res_flip = guarded_library_step(
            OCCAM_SEMANTIC_POLICY,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            development_bank=dev_flip,
            validation_bank=val_flip,
            policy_archive=(ANCESTOR, OCCAM_SEMANTIC_POLICY),
            contract='hybrid',
            task_budget=350,
            anytime_refine_budget=70,
            verify_vm=False,
        )
        self.assertEqual(res_flip.dual_library, res_hyb.dual_library)
        self.assertEqual(res_flip.policy, res_hyb.policy)
        self.assertEqual(res_flip.admitted_task, res_hyb.admitted_task)
        self.assertEqual(res_flip.guard_reason, res_hyb.guard_reason)
        self.assertEqual(res_flip.validation_comparison, res_hyb.validation_comparison)

    def test_automatic_rollback_on_coverage_loss_and_gate_bloat_while_preserving_mabs_compression(self):
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )

        # 1. Rollback Mode A (`val_coverage_regression`):
        #    On `xor3_task`, `pol_lib` solves at `exact_exp + 1` without `abs_0`,
        #    whereas adding arity-3 `abs_0` pushes the 2-gate XOR tree past the tight budget (`1 -> 0`)!
        pol_lib = Policy(V('cost'), 0, 0, V('gain'), 0, V('cost'))
        xor3_task = dict(
            id='xor3_tight',
            width=3,
            family='arith_carry',
            contract='extensional',
            expected=scalar_bool_truth(C('op_xor', C('op_xor', V('x0'), V('x1')), V('x2')), 3),
        )
        base_probe = evaluate(
            pol_lib, [xor3_task], dual_library=EMPTY_LIBRARY,
            contract='extensional', budget=200, verify_vm=False,
        )
        tight_budget = base_probe['total_expansions'] + 1

        res_cov_loss = guarded_library_step(
            pol_lib,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            validation_bank=[xor3_task],
            contract='extensional',
            task_budget=tight_budget,
            verify_vm=False,
        )
        self.assertEqual(res_cov_loss.proposed_task, ('abs_0',))
        self.assertEqual(res_cov_loss.admitted_task, ())
        self.assertTrue(res_cov_loss.reverted_task)
        self.assertFalse(res_cov_loss.guard_passed)
        self.assertEqual(res_cov_loss.guard_reason, 'val_coverage_regression')
        self.assertEqual(res_cov_loss.dual_library.task_primitives, ())
        self.assertEqual(res_cov_loss.validation_summary['consistent'], 1)

        # 2. Rollback Mode B (`val_occam_gate_bloat`) + simultaneous `mabs_0` preservation & compression!
        #    On authentic modular `hybrid` bank `43129`, `abs_0` shrinks AST nodes (`7 -> 6`) and expansions
        #    (`981 -> 593`), YET inflates physical `dag_gates` (`3 -> 4`, `delta_common_dag_gates == +1`)!
        dev_43120 = make_bank(43120, count=2, width=3, family='mux_routing', max_depth=3, contract='hybrid')
        val_43129 = make_bank(
            43129, count=3, width=3,
            excluded=[t['expected'] for t in dev_43120],
            family='mux_routing', max_depth=3, contract='hybrid',
        )

        # Active policy is universally equivalent to `OCCAM_SEMANTIC_POLICY` (`prune = max(0, refuted)`)
        # and shares the clamped-hinge motif `p_ifpos(p_sub(a, b), p_sub(a, b), 0)` with `hinge_peer`!
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        hinge_active = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=hinge(V('refuted'), 0),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=C('p_sub', V('cost'), hinge(V('gain'), V('refuted'))),
        )
        hinge_peer = Policy(
            queue=C('p_add', V('cost'), hinge(V('residual'), V('matched'))),
            hole=0,
            prune=V('refuted'),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=V('cost'),
        )

        res_bloat = guarded_library_step(
            hinge_active,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            development_bank=dev_43120[:1],
            validation_bank=val_43129,
            policy_archive=(hinge_active, hinge_peer),
            contract='hybrid',
            task_budget=350,
            anytime_refine_budget=70,
            use_occam_gate=True,
            verify_vm=False,
        )
        # `abs_0` bloated validation DAG gates (`3 -> 4`) and was AUTOMATICALLY ROLLED BACK!
        self.assertEqual(res_bloat.proposed_task, ('abs_0',))
        self.assertEqual(res_bloat.admitted_task, ())
        self.assertTrue(res_bloat.reverted_task)
        self.assertFalse(res_bloat.guard_passed)
        self.assertEqual(res_bloat.guard_reason, 'val_occam_gate_bloat')
        self.assertEqual(res_bloat.dual_library.task_primitives, ())
        self.assertGreater(res_bloat.validation_comparison.delta_common_dag_gates, 0)

        # Meanwhile, `mabs_0` WAS kept and compressed BOTH `res_bloat.policy` and `res_bloat.policy_archive`
        # while preserving 100% universal CEGAR equivalence!
        self.assertEqual(res_bloat.admitted_meta, ('mabs_0',))
        self.assertEqual(len(res_bloat.dual_library.meta_primitives), 1)
        self.assertTrue(res_bloat.compressed_policy)
        self.assertIn('mabs_0', repr(res_bloat.policy.body))
        self.assertLess(ast_nodes(res_bloat.policy.body), ast_nodes(hinge_active.body))
        self.assertTrue(are_policies_equivalent(res_bloat.policy, hinge_active))
        self.assertEqual(len(res_bloat.policy_archive), 2)
        self.assertEqual(res_bloat.policy_archive[0], res_bloat.policy)
        self.assertGreaterEqual(audit_dual_library(res_bloat.dual_library.record()), 10)

        # Contrast: when `use_occam_gate=False` (`no_occam_gate` ablation), `abs_0` is NOT reverted!
        cfg_no_occam = RSIConfig.for_ablation(
            'no_occam_gate', contract='hybrid', task_budget=350, anytime_refine_budget=70, verify_vm=False
        )
        res_unoccam = guarded_library_step(
            hinge_active,
            EMPTY_LIBRARY,
            dev_corpus=mux_corpus,
            development_bank=dev_43120[:1],
            validation_bank=val_43129,
            policy_archive=(hinge_active, hinge_peer),
            config=cfg_no_occam,
        )
        self.assertFalse(res_unoccam.reverted_task)
        self.assertEqual(res_unoccam.admitted_task, ('abs_0',))
        self.assertEqual(res_unoccam.guard_reason, 'val_non_regressing_unoccam')

        # Direct unit check of `val_occam_node_bloat` at equal `consistent` & equal `dag_gates`
        ref_synth = dict(
            consistent=1, total_expansions=50,
            rows=[dict(id='t0', consistent=True, dag_gates=3, compressed_nodes=4, tree_nodes=7)],
        )
        cand_node_bloat = dict(
            consistent=1, total_expansions=30,
            rows=[dict(id='t0', consistent=True, dag_gates=3, compressed_nodes=7, tree_nodes=7)],
        )
        ok_nb, reason_nb, _ = check_library_val_guard(cand_node_bloat, ref_synth, use_occam_gate=True)
        self.assertFalse(ok_nb)
        self.assertEqual(reason_nb, 'val_occam_node_bloat')

    def test_exact_short_circuit_under_no_stitch_and_first_order_only_ablations(self):
        mux_corpus = (
            macro_mux(V('x0'), V('x1'), V('x2')),
            macro_mux(V('x1'), V('x2'), V('x0')),
            macro_mux(V('x2'), V('x0'), V('x1')),
        )
        sentinel_val = dict(
            consistent=2, solved=2, overfit_count=0,
            total_expansions=88,
            rows=[
                dict(id='s0', consistent=True, solved=True, dag_gates=3, compressed_nodes=7, tree_nodes=7),
                dict(id='s1', consistent=True, solved=True, dag_gates=3, compressed_nodes=7, tree_nodes=7),
            ],
        )

        for preset in ('no_stitch', 'first_order_only'):
            cfg = RSIConfig.for_ablation(preset, seed=7)
            res = guarded_library_step(
                OCCAM_SEMANTIC_POLICY,
                EMPTY_LIBRARY,
                dev_corpus=mux_corpus,
                baseline_val_summary=sentinel_val,
                policy_archive=(ANCESTOR, OCCAM_SEMANTIC_POLICY),
                config=cfg,
            )
            self.assertEqual(res.guard_reason, 'stitch_disabled')
            self.assertTrue(res.guard_passed)
            self.assertFalse(res.reverted_task)
            self.assertFalse(res.compressed_policy)
            self.assertEqual(res.admitted_task, ())
            self.assertEqual(res.admitted_meta, ())
            self.assertEqual(res.stitch_telemetry['vm_library_calls'], 0)
            self.assertIs(res.validation_summary, sentinel_val)
            self.assertIsNone(res.validation_comparison)
            self.assertEqual(res.policy_archive[0], OCCAM_SEMANTIC_POLICY)


if __name__ == '__main__':
    unittest.main()
