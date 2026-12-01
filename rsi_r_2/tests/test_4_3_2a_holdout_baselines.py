"""Subpoint 4.3.2.a tests: `HoldoutBaselineSuite`, `evaluate_holdout_baselines`, and `audit_holdout_baselines`."""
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

from core import C, V, scalar_bool_truth
from circuit import verify_task_mask_hygiene
from task_families import (
    banks, macro_mux, stratified_inductive_mask,
)
from baselines import (
    BASELINE_NAMES, HoldoutBaselineSuite, audit_holdout_baselines,
    coerce_task_extra_defs, evaluate_holdout_baselines,
)
from policy import MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import evaluate


class Step4Subpoint3Part2aHoldoutBaselinesTests(unittest.TestCase):
    def test_portability_and_acyclic_18_module_hygiene(self):
        expected_baselines_deps = {'core', 'circuit', 'task_families'}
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
            self.assertNotIn(hardcoded_home, src, f'Hardcoded path in {fname}')
            for tok in legacy_tokens:
                self.assertNotIn(tok, src, f'Legacy token {tok!r} in {fname}')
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
            if fname == 'baselines.py':
                self.assertEqual(deps, expected_baselines_deps)
            if fname in (
                'reachability.py', 'search.py', 'policy.py', 'stitch.py',
                'tasks.py', 'hindsight.py', 'meta_search.py', 'rsi.py',
            ):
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

    def test_aligned_suite_vocabulary_vs_policy_isolation_and_zero_leakage(self):
        # 1. Empty-library baseline suite (`library_shared_with_base == True`)
        b_hyb = banks(60332, 0, count=3, width=3, max_depth=3, contract='hybrid')
        held_b = b_hyb['held']

        # Build a 3-task `transfer` (w=4) bank including a depth-4 nested MUX `mux(x0, mux(x1, x2, x3), x0)`
        # so `bottom_up_library` (`abs_0 = mux`, compressed depth 2 <= 3, compressed nodes 7 <= 8)
        # strictly outperforms `bottom_up_base` (expanded depth 4 > 3, tree nodes 13 > 8)!
        nested_mux_ast = macro_mux(V('x0'), macro_mux(V('x1'), V('x2'), V('x3')), V('x0'))
        nested_tt = scalar_bool_truth(nested_mux_ast, 4)
        omask_n, vis_n = stratified_inductive_mask(nested_tt, 4, 'nested_mux_432a', hidden_pairs=1)
        nested_task = dict(
            id='nested_mux_w4_01',
            width=4,
            family='mux_routing',
            contract='hybrid',
            expected=nested_tt,
            observed_mask=omask_n,
            visible_expected=vis_n,
        )
        verify_task_mask_hygiene(nested_task)
        trans_b = [nested_task] + [
            t for t in b_hyb['transfer'] if t['expected'] != nested_tt
        ][:2]

        suite_empty = evaluate_holdout_baselines(
            held_b,
            trans_b,
            dual_library=EMPTY_LIBRARY,
            max_depth=3,
            max_nodes=8,
            max_gates=4,
            held_bu_budget=2_500,
            transfer_bu_budget=3_500,
            held_dag_budget=4_000,
            transfer_dag_budget=5_000,
            verify_vm=False,
        )
        self.assertTrue(suite_empty.library_shared_with_base)
        self.assertEqual(suite_empty.library_task_primitives, ())
        self.assertEqual(
            [r['term'] for r in suite_empty.transfer['bottom_up_base']['rows']],
            [r['term'] for r in suite_empty.transfer['bottom_up_library']['rows']],
        )

        # 2. Learned Stitch `abs_0 = mux` DualLibrary (`library_shared_with_base == False`)
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        self.assertEqual(len(lib_mux.task_primitives), 1)

        held_before = copy.deepcopy(held_b)
        trans_before = copy.deepcopy(trans_b)

        suite_lib = evaluate_holdout_baselines(
            held_b,
            trans_b,
            dual_library=lib_mux,
            max_depth=3,
            max_nodes=8,
            max_gates=4,
            held_bu_budget=2_500,
            transfer_bu_budget=3_500,
            held_dag_budget=4_000,
            transfer_dag_budget=5_000,
            verify_vm=True,
        )
        # Input holdout banks remain 100% unmutated
        self.assertEqual(held_b, held_before)
        self.assertEqual(trans_b, trans_before)
        self.assertFalse(suite_lib.library_shared_with_base)
        self.assertEqual(suite_lib.library_task_primitives, ('abs_0',))

        # Verify `classic_dnf` fits 100% of observed rows yet overfits hidden rows on `hybrid`!
        self.assertEqual(suite_lib.transfer['classic_dnf']['consistent'], 3)
        self.assertGreater(suite_lib.transfer['classic_dnf']['overfit_count'], 0)

        # Verify `bottom_up_library` unlocks `nested_mux_w4_01` using `abs_0`, beating `bottom_up_base`!
        base_nested_row = suite_lib.transfer['bottom_up_base']['rows'][0]
        lib_nested_row = suite_lib.transfer['bottom_up_library']['rows'][0]
        self.assertFalse(base_nested_row['solved'])
        self.assertTrue(lib_nested_row['solved'])
        self.assertIn('abs_0', repr(lib_nested_row['term']))
        self.assertLess(lib_nested_row['compressed_nodes'], lib_nested_row['tree_nodes'])

        # Compare an RSI policy evaluation against all 4 baselines via `compare_against`
        rsi_held = evaluate(
            OCCAM_SEMANTIC_POLICY, held_b,
            dual_library=lib_mux, budget=350, anytime_refine_budget=60, verify_vm=False,
        )
        rsi_trans = evaluate(
            OCCAM_SEMANTIC_POLICY, trans_b,
            dual_library=lib_mux, budget=600, anytime_refine_budget=80, verify_vm=False,
        )
        cmp_rep = suite_lib.compare_against(rsi_held, rsi_trans)
        self.assertGreater(cmp_rep['vocabulary_effect']['transfer']['delta_solved'], 0)
        self.assertEqual(set(cmp_rep['held_vs_baselines']), set(BASELINE_NAMES))
        self.assertEqual(set(cmp_rep['transfer_vs_baselines']), set(BASELINE_NAMES))

        # 3. Physical Zero-Leakage Invariance: flip 100% of hidden rows in `held_b` and `trans_b`!
        held_flip = copy.deepcopy(held_b)
        trans_flip = copy.deepcopy(trans_b)
        for t in held_flip + trans_flip:
            om = t['observed_mask']
            t['expected'] = tuple(
                bit if ((om >> idx) & 1) else (1 - bit)
                for idx, bit in enumerate(t['expected'])
            )
            verify_task_mask_hygiene(t)

        suite_flip = evaluate_holdout_baselines(
            held_flip,
            trans_flip,
            dual_library=lib_mux,
            max_depth=3,
            max_nodes=8,
            max_gates=4,
            held_bu_budget=2_500,
            transfer_bu_budget=3_500,
            held_dag_budget=4_000,
            transfer_dag_budget=5_000,
            verify_vm=False,
        )
        for split_attr in ('held', 'transfer'):
            orig_s = getattr(suite_lib, split_attr)
            flip_s = getattr(suite_flip, split_attr)
            for bname in BASELINE_NAMES:
                self.assertEqual(
                    [r['term'] for r in orig_s[bname]['rows']],
                    [r['term'] for r in flip_s[bname]['rows']],
                    f'Hidden-row leak in {split_attr}[{bname!r}] terms!',
                )
                self.assertEqual(
                    orig_s[bname]['consistent'],
                    flip_s[bname]['consistent'],
                )
                self.assertEqual(
                    orig_s[bname]['consistent_dag_gates'],
                    flip_s[bname]['consistent_dag_gates'],
                )
                self.assertEqual(
                    orig_s[bname]['total_expansions'],
                    flip_s[bname]['total_expansions'],
                )

    def test_json_roundtrip_audit_and_tamper_detection(self):
        b_hyb = banks(43201, 0, count=2, width=3, max_depth=3, contract='hybrid')
        held_b = b_hyb['held']
        trans_b = b_hyb['transfer']

        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        lib_rec = json.loads(json.dumps(lib_mux.record()))

        suite = evaluate_holdout_baselines(
            held_b,
            trans_b,
            dual_library=lib_rec,
            max_depth=3,
            max_nodes=7,
            max_gates=3,
            held_bu_budget=1_200,
            transfer_bu_budget=1_800,
            held_dag_budget=2_000,
            transfer_dag_budget=3_000,
            verify_vm=True,
        )
        suite_json = json.loads(json.dumps(suite.record()))
        reloaded = HoldoutBaselineSuite.from_record(suite_json)
        self.assertEqual(reloaded.summary_table(), suite.summary_table())

        checks = audit_holdout_baselines(
            suite_json, held_b, trans_b, dual_library=lib_rec
        )
        self.assertGreater(checks, 80)

        # Input validation guards
        with self.assertRaisesRegex(ValueError, 'Conflicting extra_defs and dual_library'):
            coerce_task_extra_defs(
                extra_defs=(('abs_0', ('h0',), C('op_diff', 1, V('h0'))),),
                dual_library=lib_rec,
            )
        with self.assertRaisesRegex(ValueError, 'expected 4'):
            evaluate_holdout_baselines(held_b, held_b)

        # Tamper 1: Inflate `solved` count in `transfer['classic_dnf']` -> caught!
        bad_solved = copy.deepcopy(suite_json)
        bad_solved['transfer']['classic_dnf']['solved'] += 1
        with self.assertRaisesRegex(ValueError, 'Summary metric solved'):
            audit_holdout_baselines(bad_solved, held_b, trans_b, dual_library=lib_rec)

        # Tamper 2: Smuggle `abs_0(...)` into base-vocabulary `bottom_up_base` -> caught!
        bad_smuggle = copy.deepcopy(suite_json)
        smuggled_term = C('abs_0', V('x0'), V('x1'), V('x2'))
        bad_smuggle['held']['bottom_up_base']['rows'][0]['term'] = smuggled_term
        with self.assertRaisesRegex(ValueError, 'illegally used non-base helper'):
            audit_holdout_baselines(bad_smuggle, held_b, trans_b, dual_library=lib_rec)

        # Tamper 3: Corrupt `total_expansions` counter -> caught!
        bad_exp = copy.deepcopy(suite_json)
        bad_exp['held']['exact_dag_synth']['total_expansions'] += 55
        with self.assertRaisesRegex(ValueError, 'total_expansions'):
            audit_holdout_baselines(bad_exp, held_b, trans_b, dual_library=lib_rec)

        # Tamper 4: Corrupt `summary_table` without touching raw summaries -> caught!
        bad_table = copy.deepcopy(suite_json)
        bad_table['summary_table']['held']['classic_dnf']['solved'] = 99
        with self.assertRaisesRegex(ValueError, 'Tampered summary_table'):
            audit_holdout_baselines(bad_table, held_b, trans_b, dual_library=lib_rec)


if __name__ == '__main__':
    unittest.main()
