"""Subpoint 4.3.1.c3b tests: post-freeze `evaluate_holdout=True` wiring in `evolve_generation`."""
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
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY
from stitch import audit_dual_library
from tasks import audit_evaluation
from meta_search import audit_meta_search
from rsi import RSIConfig, evolve_generation


def _strip_timing(obj):
    if isinstance(obj, dict):
        return {
            k: (0 if k in ('cpu_ns', 'scheduler_cpu_ns') else _strip_timing(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_strip_timing(x) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_strip_timing(x) for x in obj)
    return obj


class Step4Subpoint3Part1c3bHoldoutWiringTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1c3b_architecture(self):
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

    def test_frozen_state_parity_between_holdout_false_and_holdout_true(self):
        cfg = RSIConfig(
            seed=60332,
            generations=2,
            bank_size=4,
            width=3,
            contract='hybrid',
            task_budget=350,
            transfer_budget=600,
            anytime_refine_budget=60,
            meta_limit=16,
            meta_budget=250,
            max_evals=4,
            max_conflicts=10,
            min_resolve_ratio=0.35,
            verify_vm=False,
        )

        # Run Generation 0 WITHOUT holdout evaluation vs WITH holdout evaluation
        gen_false = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=False)
        gen_true = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=True)

        self.assertFalse(gen_false.holdout_evaluated)
        self.assertTrue(gen_true.holdout_evaluated)
        self.assertTrue(gen_true.accepted)
        self.assertNotEqual(gen_true.policy, ANCESTOR)

        # 1. Bit-for-bit equality of ALL frozen learning outputs!
        self.assertEqual(gen_true.policy, gen_false.policy)
        self.assertEqual(gen_true.dual_library, gen_false.dual_library)
        self.assertEqual(gen_true.policy_archive, gen_false.policy_archive)
        self.assertEqual(gen_true.dev_corpus, gen_false.dev_corpus)
        self.assertEqual(gen_true.lineage_entry, gen_false.lineage_entry)
        self.assertEqual(
            _strip_timing(gen_true.meta_search.record()),
            _strip_timing(gen_false.meta_search.record()),
        )
        self.assertEqual(
            _strip_timing(gen_true.library_step.record()),
            _strip_timing(gen_false.library_step.record()),
        )

        rec_f = _strip_timing(gen_false.record())
        rec_t = _strip_timing(gen_true.record())
        self.assertEqual(rec_t['development_obs'], rec_f['development_obs'])
        self.assertEqual(rec_t['validation_obs'], rec_f['validation_obs'])

        # 2. Holdout bank_ids, trace hygiene, and orthogonal metrics populated cleanly
        self.assertEqual(set(gen_false.bank_ids), {'development', 'validation'})
        self.assertEqual(set(gen_true.bank_ids), {'development', 'validation', 'held', 'transfer'})
        self.assertEqual(len(gen_true.bank_ids['held']), 4)
        self.assertEqual(len(gen_true.bank_ids['transfer']), 4)
        self.assertNotIn('traces', gen_true.held_summary)
        self.assertNotIn('traces', gen_true.transfer_summary)

        m_t = gen_true.summary_metrics()
        self.assertTrue(m_t['holdout_evaluated'])
        self.assertIsNotNone(m_t['held_solved'])
        self.assertIsNotNone(m_t['held_consistent'])
        self.assertIsNotNone(m_t['held_overfit_count'])
        self.assertIsNotNone(m_t['transfer_solved'])
        self.assertIsNotNone(m_t['transfer_consistent'])
        self.assertIsNotNone(m_t['transfer_overfit_count'])

        # Observational metrics inside `summary_metrics()` are identical between False and True!
        m_f = gen_false.summary_metrics()
        for k in (
            'policy_id', 'parent_id', 'accepted', 'promotion_kind', 'changed_slots',
            'dev_consistent', 'dev_consistent_dag_gates', 'dev_expansions',
            'val_consistent', 'val_consistent_dag_gates', 'val_expansions',
        ):
            self.assertEqual(m_t[k], m_f[k])

    def test_explicit_holdouts_four_split_json_audits_and_contamination_guards(self):
        # Explicit 4-split setup with Stitch `abs_0` (`mux`) admission & `verify_vm=True`
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        w3_pool = make_bank(43122, count=5, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        dev_b = w3_pool[:1]
        val_b = w3_pool[1:3]
        held_b = w3_pool[3:5]
        trans_b = make_bank(43123, count=2, width=4, family='mux_routing', max_depth=3, contract='mcsp')

        cfg = RSIConfig(
            seed=43122,
            bank_size=2,
            width=3,
            family='mux_routing',
            contract='mcsp',
            task_budget=350,
            transfer_budget=550,
            anytime_refine_budget=70,
            meta_limit=4,
            meta_budget=60,
            max_evals=1,
            verify_vm=True,
        )

        gen = evolve_generation(
            0,
            OCCAM_SEMANTIC_POLICY,
            config=cfg,
            dev_corpus=mux_corpus,
            development_bank=dev_b,
            validation_bank=val_b,
            held_bank=held_b,
            transfer_bank=trans_b,
            roots_override=(OCCAM_SEMANTIC_POLICY.body,),
            evaluate_holdout=True,
        )
        self.assertTrue(gen.holdout_evaluated)
        self.assertEqual(gen.library_step.admitted_task, ('abs_0',))
        self.assertEqual(gen.held_summary['library_task_primitives'], ['abs_0'])
        self.assertEqual(gen.transfer_summary['library_task_primitives'], ['abs_0'])

        # Full JSON round-trip audit across ALL 4 splits (`development`, `validation`, `held`, `transfer`)!
        rec_json = json.loads(json.dumps(gen.record()))
        lib_rec = rec_json['dual_library']
        self.assertGreater(audit_dual_library(lib_rec), 10)
        self.assertGreater(audit_meta_search(rec_json['meta_search'], dev_b, val_b), 0)
        self.assertGreater(
            audit_evaluation(gen.development_summary, dev_b, library_record=lib_rec), 15
        )
        self.assertGreater(
            audit_evaluation(gen.validation_summary, val_b, library_record=lib_rec), 15
        )
        self.assertGreater(
            audit_evaluation(rec_json['held'], held_b, library_record=lib_rec), 15
        )
        self.assertGreater(
            audit_evaluation(rec_json['transfer'], trans_b, library_record=lib_rec), 30
        )

        # Guards:
        # 1. Half-specified `held_bank` without `transfer_bank` rejected immediately
        with self.assertRaisesRegex(ValueError, 'both be provided or both be None'):
            evolve_generation(
                0, OCCAM_SEMANTIC_POLICY, config=cfg,
                development_bank=dev_b, validation_bank=val_b,
                held_bank=held_b, evaluate_holdout=True,
            )

        # 2. Contaminated `held_bank` sharing `expected` with `dev_b` rejected when `evaluate_holdout=True`...
        contaminated_held = copy.deepcopy(held_b)
        contaminated_held[0] = copy.deepcopy(dev_b[0])
        contaminated_held[0]['id'] = 'fresh_noncolliding_id'
        with self.assertRaisesRegex(ValueError, 'Truth-table contamination'):
            evolve_generation(
                0, OCCAM_SEMANTIC_POLICY, config=cfg,
                development_bank=dev_b, validation_bank=val_b,
                held_bank=contaminated_held, transfer_bank=trans_b,
                roots_override=(OCCAM_SEMANTIC_POLICY.body,),
                evaluate_holdout=True,
            )

        # 3. ...while `evaluate_holdout=False` NEVER inspects `task_banks['held']`!
        noisy_banks = dict(
            development=dev_b,
            validation=val_b,
            held=contaminated_held,
            transfer=trans_b,
        )
        gen_ignored = evolve_generation(
            0, OCCAM_SEMANTIC_POLICY, config=cfg,
            dev_corpus=mux_corpus,
            task_banks=noisy_banks,
            roots_override=(OCCAM_SEMANTIC_POLICY.body,),
            evaluate_holdout=False,
        )
        self.assertFalse(gen_ignored.holdout_evaluated)
        self.assertEqual(gen_ignored.policy, gen.policy)
        self.assertEqual(gen_ignored.dual_library, gen.dual_library)


if __name__ == '__main__':
    unittest.main()
