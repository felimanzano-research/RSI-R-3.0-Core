"""Subpoint 4.3.1.a tests: `RSIConfig`, `LineageEntry`, `update_dev_corpus`, and `update_policy_archive`."""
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

from core import C, HOLE, N, V, ast_nodes
from meta_cegar import BundleQuotientArena
from task_families import macro_mux, make_bank
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    are_policies_equivalent, classify_policy_delta, universal_signature,
)
from stitch import DualLibrary, EMPTY_LIBRARY, MetaPrimitive, evolve_dual_library
from tasks import evaluate
from rsi import (
    ABLATION_PRESETS, LineageEntry, RSIConfig,
    update_dev_corpus, update_policy_archive, verify_lineage_chain,
)


class Step4Subpoint3Part1aStateContractsTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1a_architecture(self):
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

    def test_rsi_config_ablation_presets_json_roundtrip_and_strict_bounds(self):
        cfg = RSIConfig(seed=42, generations=4, bank_size=6, width=3)
        self.assertEqual(RSIConfig.from_record(json.loads(json.dumps(cfg.record()))), cfg)

        empty_lib = cfg.with_overrides(max_task_primitives=3, max_meta_primitives=2).make_empty_library()
        self.assertEqual((empty_lib.max_task, empty_lib.max_meta), (3, 2))
        self.assertEqual((empty_lib.task_slots_remaining, empty_lib.meta_slots_remaining), (3, 2))

        # Verify all 7 canonical ablation presets round-trip and toggle the exact target flags!
        for preset in ABLATION_PRESETS:
            acfg = RSIConfig.for_ablation(preset, seed=99, generations=2)
            self.assertEqual(acfg.ablation_name, preset)
            self.assertEqual(RSIConfig.from_record(json.loads(json.dumps(acfg.record()))), acfg)

        self.assertFalse(RSIConfig.for_ablation('no_cegar').use_cegar)
        self.assertFalse(RSIConfig.for_ablation('no_stitch').use_stitch)
        self.assertFalse(RSIConfig.for_ablation('no_hindsight').use_hindsight)
        self.assertFalse(RSIConfig.for_ablation('no_occam_gate').use_occam_gate)
        self.assertFalse(RSIConfig.for_ablation('no_meta_queue').allow_meta_queue)
        fo = RSIConfig.for_ablation('first_order_only')
        self.assertFalse(fo.use_stitch or fo.allow_meta_queue or fo.allow_second_order)

        # Reject invalid parameters (including Python `bool`-is-subclass-of-`int` traps!)
        bad_kwargs_list = (
            dict(seed=True),
            dict(generations=0),
            dict(bank_size=0),
            dict(bank_size=9),
            dict(width=2),
            dict(width=5),
            dict(family='read_once_trees'),
            dict(contract='invalid_contract'),
            dict(task_max_depth=0),
            dict(task_budget=0),
            dict(transfer_budget=0),
            dict(anytime_refine_budget=0),
            dict(mutation_depth=4),
            dict(min_resolve_ratio=1.2),
            dict(min_effort_gain_ratio=-0.1),
            dict(max_archive_size=0),
            dict(max_corpus_size=0),
            dict(use_cegar=1),
            dict(ablation_name='   '),
        )
        for bad_kw in bad_kwargs_list:
            with self.assertRaises(ValueError, msg=f'Failed to reject {bad_kw}'):
                RSIConfig(**bad_kw)

        with self.assertRaisesRegex(ValueError, 'Unknown ablation preset'):
            RSIConfig.for_ablation('magic_oracle')

    def test_lineage_entry_and_verify_lineage_chain_tamper_detection(self):
        arena = BundleQuotientArena()
        root = LineageEntry.root_for_policy(ANCESTOR, arena=arena)
        self.assertEqual(root.generation, -1)
        self.assertIsNone(root.parent_id)
        self.assertEqual(root.promotion_kind, 'seed')

        # Generation 0: promote `OCCAM_SEMANTIC_POLICY` (`joint` change on queue, hole, prune, library)
        delta_0 = classify_policy_delta(OCCAM_SEMANTIC_POLICY, ANCESTOR, arena=arena)
        step_0 = LineageEntry.from_step(
            generation=0,
            policy=OCCAM_SEMANTIC_POLICY,
            parent_policy=ANCESTOR,
            accepted=True,
            promotion_kind=delta_0.kind,
            promotion_reason='val_accepted:coverage_gain',
            changed_slots=tuple(reversed(delta_0.changed_slots)),  # unsorted input sorted automatically!
            arena=arena,
        )
        self.assertEqual(step_0.changed_slots, delta_0.changed_slots)
        self.assertEqual(step_0.changed_slot_names, delta_0.changed_slot_names)

        # Generation 1: no improvement (`accepted=False`, `policy == OCCAM_SEMANTIC_POLICY`)
        step_1 = LineageEntry.from_step(
            generation=1,
            policy=OCCAM_SEMANTIC_POLICY,
            parent_policy=OCCAM_SEMANTIC_POLICY,
            accepted=False,
            promotion_kind='none',
            promotion_reason='no_improving_candidate',
            changed_slots=(),
            arena=arena,
        )

        chain = (root, step_0, step_1)
        json_chain = json.loads(json.dumps([e.record() for e in chain]))
        self.assertEqual(verify_lineage_chain(json_chain), 3)
        self.assertEqual(tuple(LineageEntry.from_record(r) for r in json_chain), chain)

        # Tamper 1: Broken `parent_id` in generation 1
        bad_parent = copy.deepcopy(json_chain)
        bad_parent[2]['parent_id'] = 'deadbeef00000000'
        with self.assertRaisesRegex(ValueError, 'unknown parent_id'):
            verify_lineage_chain(bad_parent)

        # Tamper 2: Skipped generation index (`0 -> 2`)
        bad_gen = copy.deepcopy(json_chain)
        bad_gen[2]['generation'] = 2
        with self.assertRaisesRegex(ValueError, 'Expected lineage generation 1'):
            verify_lineage_chain(bad_gen)

        # Tamper 3: `accepted=False` claiming non-empty `changed_slots`
        bad_acc = copy.deepcopy(json_chain)
        bad_acc[2]['changed_slots'] = [0]
        bad_acc[2]['changed_slot_names'] = ['queue']
        with self.assertRaisesRegex(ValueError, 'accepted=False with non-empty changed_slots'):
            verify_lineage_chain(bad_acc)

    def test_update_dev_corpus_zero_leakage_validation_and_recency_cap(self):
        dev_bank = make_bank(43101, count=4, width=3, family='modular', max_depth=3, contract='hybrid')
        summary = evaluate(
            OCCAM_SEMANTIC_POLICY, dev_bank, budget=400, anytime_refine_budget=70, verify_vm=False
        )
        self.assertGreaterEqual(summary['consistent'], 3)

        # Corrupt all hidden-row truth fields (`solved`, `overfit_count`) AND inject a fake
        # `consistent=False` term + size-1 leaf term to ensure both are strictly ignored!
        tampered_hidden = copy.deepcopy(summary)
        tampered_hidden['solved'] = 0
        tampered_hidden['overfit_count'] = 99
        for r in tampered_hidden['rows']:
            r['solved'] = False
        tampered_hidden['rows'].append(dict(
            id='inconsistent_fake',
            consistent=False,
            solved=True,
            term=C('op_xor', V('x0'), V('x1')),
        ))
        tampered_hidden['rows'].append(dict(
            id='trivial_leaf',
            consistent=True,
            solved=True,
            term=V('x0'),
        ))

        c_clean = update_dev_corpus((), summary, max_corpus_size=10)
        c_tamp = update_dev_corpus((), tampered_hidden, max_corpus_size=10)
        self.assertEqual(c_clean, c_tamp)
        self.assertNotIn(C('op_xor', V('x0'), V('x1')), c_tamp)
        self.assertNotIn(V('x0'), c_tamp)

        # Recency refresh & cap enforcement (`max_corpus_size=2`)
        t_a = macro_mux(V('x0'), V('x1'), V('x2'))
        t_b = macro_mux(V('x1'), V('x2'), V('x0'))
        t_c = macro_mux(V('x2'), V('x0'), V('x1'))
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=(t_a, t_b, t_c), max_new_task=1, max_new_meta=0,
        )
        t_compressed = C('abs_0', V('x0'), V('x1'), V('x2'))

        capped = update_dev_corpus(
            (t_a, t_b),
            dict(consistent=2, rows=[
                dict(id='refresh_a', consistent=True, term=t_a),
                dict(id='new_comp', consistent=True, term=t_compressed),
            ]),
            dual_library=lib_mux,
            max_corpus_size=2,
        )
        # `t_a` was refreshed after `t_b`, followed by `t_compressed`, so `(t_a, t_compressed)` are kept!
        self.assertEqual(capped, (t_a, t_compressed))

        # Holey or unknown-operator ASTs in corpus are strictly rejected!
        with self.assertRaisesRegex(ValueError, 'unfilled holes'):
            update_dev_corpus(((HOLE, N, 1),))
        with self.assertRaises(Exception):
            update_dev_corpus((C('abs_99', V('x0'), V('x1')),))

    def test_update_policy_archive_cegar_dedup_compression_and_incumbent_priority(self):
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        lib_meta = DualLibrary(
            meta_primitives=(
                MetaPrimitive('mabs_0', ('a', 'b'), hinge(V('a'), V('b')), 2, uses=4),
            )
        )
        arena = BundleQuotientArena(extra_ops=lib_meta.meta_extra_ops)

        # Uncompressed candidate using `hinge(...)` explicitly (larger AST)
        prom_uncompressed = Policy(
            queue=C('p_add', V('cost'), hinge(V('residual'), V('matched'))),
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=V('refuted'),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=V('gain'),
            meta_queue=V('cost'),
        )
        # Verbose universal clone of `ANCESTOR` (`cost + 0`, `prune = 0 - nodes`, `hindsight = 1`)
        anc_verbose = Policy(
            queue=C('p_add', V('cost'), 0),
            hole=0,
            prune=C('p_sub', 0, V('nodes')),
            library=0,
            hindsight=1,
            meta_queue=V('cost'),
        )
        self.assertTrue(are_policies_equivalent(anc_verbose, ANCESTOR))

        # Archive initially holds `(anc_verbose, OCCAM_SEMANTIC_POLICY)`; promote `prom_uncompressed`!
        updated = update_policy_archive(
            archive=(anc_verbose, OCCAM_SEMANTIC_POLICY, ANCESTOR),
            candidate_policies=(prom_uncompressed,),
            dual_library=lib_meta,
            compress=True,
            max_archive_size=3,
            arena=arena,
        )

        # 1. `updated` has 3 universally distinct policies (`prom_compressed`, `anc_compact`, `OCCAM`)
        self.assertEqual(len(updated), 3)
        sigs = [universal_signature(p, arena=arena) for p in updated]
        self.assertEqual(len(set(sigs)), 3)

        # 2. Index `0` is universally equivalent to `prom_uncompressed` AND rewritten to use `mabs_0`!
        self.assertTrue(are_policies_equivalent(updated[0], prom_uncompressed, arena=arena))
        self.assertIn('mabs_0', repr(updated[0].queue))
        self.assertLess(ast_nodes(updated[0].body), ast_nodes(prom_uncompressed.body))

        # 3. `anc_verbose` and `ANCESTOR` merged into the smaller-AST `ANCESTOR` while keeping slot index 1!
        self.assertTrue(are_policies_equivalent(updated[1], ANCESTOR, arena=arena))
        self.assertEqual(ast_nodes(updated[1].body), ast_nodes(ANCESTOR.body))


if __name__ == '__main__':
    unittest.main()
