"""Subpoint 4.3.1.c2 tests: `evolve_generation(..., evaluate_holdout=False)` learning phase."""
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

from core import C, V, ast_nodes
from task_families import banks, macro_mux, make_bank
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    are_policies_equivalent,
)
from stitch import EMPTY_LIBRARY, audit_dual_library
from tasks import audit_evaluation
from meta_search import audit_meta_search
from rsi import (
    LineageEntry, RSIConfig, evolve_generation, verify_lineage_chain,
)


def _strip_timing(obj):
    """Recursively zero out `cpu_ns` / `scheduler_cpu_ns` fields for deterministic equality checks."""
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


class Step4Subpoint3Part1c2LearningStepTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1c2_architecture(self):
        expected_rsi_deps = {
            'core', 'meta_cegar', 'task_families', 'circuit',
            'policy', 'stitch', 'tasks', 'meta_search',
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

    def test_learning_step_zero_leakage_holdout_free_and_lineage_chaining(self):
        cfg = RSIConfig(
            seed=60332,
            generations=2,
            bank_size=6,
            width=3,
            contract='hybrid',
            task_budget=450,
            anytime_refine_budget=70,
            meta_limit=20,
            meta_budget=350,
            max_evals=6,
            max_conflicts=12,
            min_resolve_ratio=0.35,
            verify_vm=False,
        )
        full_b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')

        # 1. Pass ONLY `{'development', 'validation'}` (physically omitting `'held'` and `'transfer'`)!
        holdout_free_banks = dict(
            development=full_b0['development'],
            validation=full_b0['validation'],
        )
        gen0 = evolve_generation(
            0,
            ANCESTOR,
            config=cfg,
            task_banks=holdout_free_banks,
            evaluate_holdout=False,
        )
        self.assertTrue(gen0.accepted)
        self.assertNotEqual(gen0.policy, ANCESTOR)
        self.assertFalse(gen0.holdout_evaluated)
        self.assertIsNone(gen0.held_summary)
        self.assertIsNone(gen0.transfer_summary)
        self.assertEqual(set(gen0.bank_ids), {'development', 'validation'})
        self.assertEqual(gen0.policy_archive[0], gen0.policy)
        self.assertGreater(len(gen0.dev_corpus), 0)

        # 2. Flip 100% of hidden rows in BOTH `development` and `validation` -> bit-for-bit identical output!
        dev_flip = copy.deepcopy(full_b0['development'])
        val_flip = copy.deepcopy(full_b0['validation'])
        for task in dev_flip + val_flip:
            obs_m = task['observed_mask']
            task['expected'] = tuple(
                bit if ((obs_m >> i) & 1) else (1 - bit)
                for i, bit in enumerate(task['expected'])
            )

        gen0_flip = evolve_generation(
            0,
            ANCESTOR,
            config=cfg,
            development_bank=dev_flip,
            validation_bank=val_flip,
            evaluate_holdout=False,
        )
        self.assertEqual(gen0_flip.policy, gen0.policy)
        self.assertEqual(gen0_flip.dual_library, gen0.dual_library)
        self.assertEqual(gen0_flip.policy_archive, gen0.policy_archive)
        self.assertEqual(gen0_flip.dev_corpus, gen0.dev_corpus)
        self.assertEqual(gen0_flip.lineage_entry, gen0.lineage_entry)
        self.assertEqual(gen0_flip.summary_metrics(), gen0.summary_metrics())
        self.assertEqual(_strip_timing(gen0_flip.record()), _strip_timing(gen0.record()))

        # 3. Chain Generation 1 from frozen `gen0` state (auto-resolving generation-1 banks from `cfg.seed`)
        gen1 = evolve_generation(
            1,
            gen0.policy,
            config=cfg.with_overrides(meta_limit=10, meta_budget=180, max_evals=2),
            dual_library=gen0.dual_library,
            policy_archive=gen0.policy_archive,
            dev_corpus=gen0.dev_corpus,
            evaluate_holdout=False,
        )
        root_entry = LineageEntry.root_for_policy(ANCESTOR)
        self.assertEqual(
            verify_lineage_chain((root_entry, gen0.lineage_entry, gen1.lineage_entry)),
            3,
        )
        self.assertNotEqual(gen0.bank_ids['development'], gen1.bank_ids['development'])

        # 4. Input & boundary guards
        with self.assertRaisesRegex(ValueError, 'generation must be >= 0'):
            evolve_generation(-1, ANCESTOR, config=cfg, evaluate_holdout=False)
        with self.assertRaisesRegex(ValueError, 'both be provided or both be None'):
            evolve_generation(0, ANCESTOR, config=cfg, development_bank=dev_flip, evaluate_holdout=False)
        with self.assertRaisesRegex(ValueError, 'evaluate_holdout must be a bool'):
            evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=1)

    def test_dual_library_admission_rollback_and_ablation_flags(self):
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )

        # 1. Case A: `abs_0` (`mux`) admitted & propagated into `dual_library`, `dev_corpus`, and summaries!
        mcsp_split = make_bank(43122, count=3, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        cfg_mcsp = RSIConfig(
            seed=43122,
            bank_size=2,
            width=3,
            family='mux_routing',
            contract='mcsp',
            task_budget=350,
            anytime_refine_budget=70,
            meta_limit=4,
            meta_budget=60,
            max_evals=1,
            verify_vm=True,
        )
        gen_adm = evolve_generation(
            0,
            OCCAM_SEMANTIC_POLICY,
            config=cfg_mcsp,
            dev_corpus=mux_corpus,
            development_bank=mcsp_split[:1],
            validation_bank=mcsp_split[1:],
            roots_override=(OCCAM_SEMANTIC_POLICY.body,),
            evaluate_holdout=False,
        )
        self.assertEqual(gen_adm.library_step.admitted_task, ('abs_0',))
        self.assertEqual(len(gen_adm.dual_library.task_primitives), 1)
        self.assertEqual(gen_adm.lineage_entry.task_primitives, ('abs_0',))
        self.assertEqual(gen_adm.development_summary['library_task_primitives'], ['abs_0'])
        self.assertEqual(gen_adm.validation_summary['library_task_primitives'], ['abs_0'])
        self.assertTrue(any('abs_0' in repr(t) for t in gen_adm.dev_corpus))

        # Independent audits pass on `dual_library`, `meta_search`, `development_summary`, and `validation_summary`!
        rec_adm = json.loads(json.dumps(gen_adm.record()))
        self.assertGreater(audit_dual_library(rec_adm['dual_library']), 10)
        self.assertGreater(
            audit_meta_search(rec_adm['meta_search'], mcsp_split[:1], mcsp_split[1:]),
            0,
        )
        self.assertGreater(
            audit_evaluation(
                gen_adm.development_summary, mcsp_split[:1],
                library_record=rec_adm['dual_library'],
            ),
            20,
        )
        self.assertGreater(
            audit_evaluation(
                gen_adm.validation_summary, mcsp_split[1:],
                library_record=rec_adm['dual_library'],
            ),
            20,
        )

        # 2. Case B: `abs_0` rolled back (`val_occam_gate_bloat`) while `mabs_0` compresses policy -> `'library_compressed'`!
        dev_43120 = make_bank(43120, count=2, width=3, family='mux_routing', max_depth=3, contract='hybrid')
        val_43129 = make_bank(
            43129, count=3, width=3,
            excluded=[t['expected'] for t in dev_43120],
            family='mux_routing', max_depth=3, contract='hybrid',
        )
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
        cfg_rev = RSIConfig(
            seed=43120,
            bank_size=3,
            width=3,
            family='mux_routing',
            contract='hybrid',
            task_budget=350,
            anytime_refine_budget=70,
            meta_limit=4,
            meta_budget=60,
            max_evals=1,
            verify_vm=True,
        )
        gen_rev = evolve_generation(
            0,
            hinge_active,
            config=cfg_rev,
            policy_archive=(hinge_active, hinge_peer),
            dev_corpus=mux_corpus,
            development_bank=dev_43120[:1],
            validation_bank=val_43129,
            roots_override=(hinge_active.body,),
            evaluate_holdout=False,
        )
        self.assertTrue(gen_rev.library_step.reverted_task)
        self.assertEqual(gen_rev.library_step.guard_reason, 'val_occam_gate_bloat')
        self.assertEqual(gen_rev.dual_library.task_primitives, ())
        self.assertEqual(gen_rev.library_step.admitted_meta, ('mabs_0',))
        self.assertTrue(gen_rev.accepted)
        self.assertEqual(gen_rev.promotion_kind, 'library_compressed')
        self.assertEqual(gen_rev.lineage_entry.changed_slots, ())
        self.assertEqual(gen_rev.lineage_entry.meta_primitives, ('mabs_0',))
        self.assertLess(ast_nodes(gen_rev.policy.body), ast_nodes(hinge_active.body))
        self.assertTrue(are_policies_equivalent(gen_rev.policy, hinge_active))
        self.assertEqual(gen_rev.development_summary['library_meta_primitives'], ['mabs_0'])
        self.assertEqual(gen_rev.validation_summary['library_meta_primitives'], ['mabs_0'])
        self.assertGreater(
            audit_evaluation(
                gen_rev.development_summary, dev_43120[:1],
                dual_library=gen_rev.dual_library,
            ),
            20,
        )

        # 3. Case C: Ablation flags (`first_order_only`, `no_cegar`, `no_hindsight`) respected end-to-end
        small_b = banks(43199, 0, count=2, width=3, max_depth=3, contract='hybrid')
        base_overrides = dict(
            seed=43199,
            bank_size=2,
            width=3,
            task_budget=180,
            anytime_refine_budget=40,
            meta_limit=8,
            meta_budget=120,
            max_evals=2,
            verify_vm=False,
        )

        g_fo = evolve_generation(
            0, ANCESTOR,
            config=RSIConfig.for_ablation('first_order_only', **base_overrides),
            dev_corpus=mux_corpus,
            task_banks=small_b,
            evaluate_holdout=False,
        )
        self.assertEqual(g_fo.library_step.guard_reason, 'stitch_disabled')
        self.assertEqual(g_fo.library_step.stitch_telemetry['vm_library_calls'], 0)
        self.assertEqual(g_fo.dual_library.task_primitives, ())
        self.assertEqual(g_fo.dual_library.meta_primitives, ())
        self.assertEqual(g_fo.policy.meta_queue, V('cost'))
        self.assertTrue(all(
            e['delta']['kind'] != 'meta_only' for e in g_fo.meta_search.evaluated_candidates
        ))

        g_no_cegar = evolve_generation(
            0, ANCESTOR,
            config=RSIConfig.for_ablation('no_cegar', **base_overrides),
            task_banks=small_b,
            evaluate_holdout=False,
        )
        self.assertIsNone(g_no_cegar.meta_search.cegar_stats)

        g_no_hs = evolve_generation(
            0, ANCESTOR,
            config=RSIConfig.for_ablation('no_hindsight', **base_overrides),
            task_banks=small_b,
            evaluate_holdout=False,
        )
        self.assertEqual(g_no_hs.meta_search.hindsight_filter_stats['total_conflicts'], 0)


if __name__ == '__main__':
    unittest.main()
