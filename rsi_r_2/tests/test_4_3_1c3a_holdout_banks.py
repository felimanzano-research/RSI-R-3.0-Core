"""Subpoint 4.3.1.c3a tests: `_resolve_holdout_banks` anti-contamination & `evaluate_frozen_holdouts`."""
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

from core import C, V
from task_families import banks, macro_mux, make_bank
from policy import MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import audit_evaluation
from rsi import (
    RSIConfig, _resolve_holdout_banks, _resolve_learning_banks,
    evaluate_frozen_holdouts,
)


class Step4Subpoint3Part1c3aHoldoutBanksTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1c3a_architecture(self):
        expected_rsi_deps = {'productivity_assay', 
            'core', 'meta_cegar', 'task_families', 'circuit',
            'policy', 'stitch', 'tasks', 'meta_search', 'resource_meter',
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
                self.assertEqual(deps, expected_rsi_deps)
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

    def test_resolve_holdout_banks_generation_invariance_and_contamination_rejection(self):
        cfg = RSIConfig(seed=43130, generations=3, bank_size=3, width=3, contract='hybrid')

        # 1. Auto-resolved holdouts from `(seed, generation)` are fixed across `g = 0, 1` and disjoint from dev/val!
        dev0, val0 = _resolve_learning_banks(0, cfg)
        dev1, val1 = _resolve_learning_banks(1, cfg)
        held0, trans0 = _resolve_holdout_banks(0, cfg, dev_bank=dev0, val_bank=val0)
        held1, trans1 = _resolve_holdout_banks(1, cfg, dev_bank=dev1, val_bank=val1)

        self.assertEqual(held0, held1)
        self.assertEqual(trans0, trans1)
        self.assertTrue(all(t['width'] == 3 for t in held0))
        self.assertTrue(all(t['width'] == 4 for t in trans0))

        # Explicit `task_banks` and explicit `(held_bank, transfer_bank)` paths resolve identically
        full_b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        h_tb, tr_tb = _resolve_holdout_banks(0, cfg, dev_bank=dev0, val_bank=val0, task_banks=full_b0)
        h_ex, tr_ex = _resolve_holdout_banks(
            0, cfg, dev_bank=dev0, val_bank=val0,
            held_bank=full_b0['held'], transfer_bank=full_b0['transfer'],
        )
        self.assertEqual((h_tb, tr_tb), (held0, trans0))
        self.assertEqual((h_ex, tr_ex), (held0, trans0))

        # 2. Reject half-specified holdout arguments
        with self.assertRaisesRegex(ValueError, 'both be provided or both be None'):
            _resolve_holdout_banks(0, cfg, dev_bank=dev0, val_bank=val0, held_bank=held0)

        with self.assertRaisesRegex(ValueError, 'both "held" and "transfer"'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                task_banks=dict(development=dev0, validation=val0, held=held0),
            )

        # 3. Reject truth-table (`expected`) contamination even with a brand-new task ID!
        leaked_held = copy.deepcopy(held0)
        leaked_held[0] = copy.deepcopy(dev0[0])
        leaked_held[0]['id'] = 'brand_new_uncolliding_id'
        with self.assertRaisesRegex(ValueError, 'Truth-table contamination'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=leaked_held, transfer_bank=trans0,
            )

        val_leaked_held = copy.deepcopy(held0)
        val_leaked_held[1] = copy.deepcopy(val0[0])
        val_leaked_held[1]['id'] = 'another_fresh_id'
        with self.assertRaisesRegex(ValueError, 'Truth-table contamination'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=val_leaked_held, transfer_bank=trans0,
            )

        # 4. Reject duplicate truth tables inside `held_bank` or `transfer_bank`
        dup_tt_held = copy.deepcopy(held0)
        dup_tt_held[1] = copy.deepcopy(dup_tt_held[0])
        dup_tt_held[1]['id'] = 'distinct_id_same_tt'
        with self.assertRaisesRegex(ValueError, 'Duplicate truth table inside held_bank'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=dup_tt_held, transfer_bank=trans0,
            )

        # 5. Reject wrong width on `held_bank` (`w != 3`) or `transfer_bank` (`w != 4`)
        wrong_w_trans = make_bank(43131, count=3, width=3, family='modular', max_depth=3, contract='hybrid')
        with self.assertRaisesRegex(ValueError, 'transfer_bank.*width 3, expected 4'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=held0, transfer_bank=wrong_w_trans,
            )

        # 6. Reject task ID collisions & mask-hygiene hidden-bit leaks
        colliding_trans = copy.deepcopy(trans0)
        colliding_trans[0]['id'] = held0[0]['id']
        with self.assertRaisesRegex(ValueError, 'Task ID collision'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=held0, transfer_bank=colliding_trans,
            )

        dirty_mask_held = copy.deepcopy(held0)
        om = dirty_mask_held[0]['observed_mask']
        hidden_idx = next(i for i in range(8) if not ((om >> i) & 1))
        vis_list = list(dirty_mask_held[0]['visible_expected'])
        vis_list[hidden_idx] = 1
        dirty_mask_held[0]['visible_expected'] = tuple(vis_list)
        with self.assertRaisesRegex(ValueError, 'Hidden label leaked'):
            _resolve_holdout_banks(
                0, cfg, dev_bank=dev0, val_bank=val0,
                held_bank=dirty_mask_held, transfer_bank=trans0,
            )

    def test_evaluate_frozen_holdouts_read_only_budgets_and_audit(self):
        cfg = RSIConfig(
            seed=43135,
            bank_size=2,
            width=3,
            contract='hybrid',
            task_budget=220,
            transfer_budget=480,
            anytime_refine_budget=60,
            verify_vm=True,
        )
        b = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        dev_b, val_b = _resolve_learning_banks(0, cfg, task_banks=b)
        held_b, trans_b = _resolve_holdout_banks(0, cfg, dev_bank=dev_b, val_bank=val_b, task_banks=b)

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

        held_sum, trans_sum = evaluate_frozen_holdouts(
            OCCAM_SEMANTIC_POLICY,
            lib_mux,
            cfg=cfg,
            held_bank=held_b,
            transfer_bank=trans_b,
        )

        # 1. Input banks & library remain 100% unmutated; zero trace retention (`'traces'` absent)
        self.assertEqual(held_b, held_before)
        self.assertEqual(trans_b, trans_before)
        self.assertNotIn('traces', held_sum)
        self.assertNotIn('traces', trans_sum)

        # 2. Separate `task_budget` (`<= 220 * 2`) vs `transfer_budget` (`<= 480 * 2`) respected!
        self.assertLessEqual(held_sum['total_expansions'], cfg.task_budget * len(held_b))
        self.assertLessEqual(trans_sum['total_expansions'], cfg.transfer_budget * len(trans_b))
        self.assertEqual(held_sum['library_task_primitives'], ['abs_0'])
        self.assertEqual(trans_sum['library_task_primitives'], ['abs_0'])

        # 3. Full JSON-roundtrip `audit_evaluation` passes on BOTH `held` and `transfer`!
        lib_json = json.loads(json.dumps(lib_mux.record()))
        held_json = json.loads(json.dumps(held_sum))
        trans_json = json.loads(json.dumps(trans_sum))
        self.assertGreater(
            audit_evaluation(held_json, held_b, library_record=lib_json),
            15,
        )
        self.assertGreater(
            audit_evaluation(trans_json, trans_b, library_record=lib_json),
            15,
        )


if __name__ == '__main__':
    unittest.main()
