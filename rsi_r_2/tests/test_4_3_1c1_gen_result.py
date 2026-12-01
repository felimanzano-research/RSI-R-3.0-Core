"""Subpoint 4.3.1.c1 tests: `resolve_generation_lineage` (4 regimes) and `GenerationResult` hygiene."""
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
from meta_cegar import BundleQuotientArena
from task_families import make_bank
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    are_policies_equivalent, classify_policy_delta,
)
from stitch import DualLibrary, EMPTY_LIBRARY, MetaPrimitive
from tasks import evaluate
from meta_search import MetaSearchResult
from rsi import (
    GenerationResult, LibraryStepResult, LineageEntry, RSIConfig,
    resolve_generation_lineage, verify_lineage_chain,
)


def _hinge(a, b):
    return C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)


def _mock_meta_result(incumbent, promoted, accepted, kind, reason, dev_sum, val_sum, arena=None):
    delta = classify_policy_delta(promoted, incumbent, arena=arena)
    return MetaSearchResult(
        incumbent=incumbent,
        promoted=promoted,
        accepted=accepted,
        promotion_kind=kind,
        promotion_reason=reason,
        delta=delta,
        incumbent_dev=dev_sum,
        incumbent_val=val_sum,
        promoted_dev=dev_sum,
        promoted_val=val_sum,
        raw_conflicts=(),
        curated_conflicts=(),
        conflict_stats=dict(total_tasks=len(dev_sum['rows']), retained=0),
        curation_report=dict(total_input=0, selected_count=0, decisions=[]),
        hindsight_filter_stats=dict(total_conflicts=0, evaluations=0),
        search_stats=dict(expanded=4, pops=4, status='exhausted'),
        cegar_stats=None,
        evaluated_candidates=(),
        cpu_ns=1000,
    )


def _mock_lib_result(
    policy,
    dual_library,
    *,
    archive=None,
    admitted_task=(),
    admitted_meta=(),
    compressed_policy=False,
    val_summary=None,
):
    arch = (policy,) if archive is None else tuple(archive)
    return LibraryStepResult(
        policy=policy,
        dual_library=dual_library,
        policy_archive=arch,
        dev_corpus=(),
        admitted_task=tuple(admitted_task),
        admitted_meta=tuple(admitted_meta),
        proposed_task=tuple(admitted_task),
        reverted_task=False,
        compressed_policy=compressed_policy,
        guard_passed=True,
        guard_reason='val_non_regressing',
        validation_summary=val_summary,
        validation_comparison=None,
        stitch_telemetry=dict(
            added_task=list(admitted_task),
            added_meta=list(admitted_meta),
            vm_library_calls=0,
        ),
        cpu_ns=500,
    )


class Step4Subpoint3Part1c1GenResultTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_3_1c1_architecture(self):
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

    def test_resolve_generation_lineage_across_all_four_regimes_and_inconsistency_guards(self):
        lib_meta = DualLibrary(
            meta_primitives=(
                MetaPrimitive('mabs_0', ('a', 'b'), _hinge(V('a'), V('b')), 2, uses=4),
            )
        )
        arena_base = BundleQuotientArena()
        arena_meta = BundleQuotientArena(extra_ops=lib_meta.meta_extra_ops)

        dummy_sum = dict(
            contract='hybrid', total=1, consistent=1, solved=1, unsolved=0, overfit_count=0,
            solved_rate=1.0, solved_dag_gates=3, solved_dag_nodes=6, solved_shared_gates=0,
            solved_tree_gates=3, solved_tree_nodes=7, solved_compressed_nodes=7,
            mean_dag_gates_solved=3.0, mean_dag_nodes_solved=6.0, mean_tree_nodes_solved=7.0,
            consistent_dag_gates=3, consistent_dag_nodes=6, consistent_compressed_nodes=7,
            total_expansions=12, solved_expansions=12, total_pops=14, policy_calls=20, cpu_ns=100,
            rows=[dict(
                id='t0', width=3, family='mux_routing', term=C('op_xor', V('x0'), V('x1')),
                consistent=True, solved=True, dag_gates=3, dag_nodes=6, shared_gates=0, depth=2,
                tree_gates=3, tree_nodes=7, compressed_gates=3, compressed_nodes=7,
                stats=dict(expanded=12, pops=14),
            )],
        )

        # Build a continuous 4-generation lineage chain exercising ALL 4 regimes in sequence!
        # Seed (gen = -1): ANCESTOR
        root_entry = LineageEntry.root_for_policy(ANCESTOR, dual_library=EMPTY_LIBRARY, arena=arena_base)

        # Gen 0 (Regime 1: False x False -> `accepted=False, promotion_kind='none', changed_slots=()`)
        m0 = _mock_meta_result(
            ANCESTOR, ANCESTOR, False, 'none', 'no_improving_candidate', dummy_sum, dummy_sum, arena=arena_base
        )
        l0 = _mock_lib_result(ANCESTOR, EMPTY_LIBRARY, compressed_policy=False, val_summary=dummy_sum)
        e0 = resolve_generation_lineage(0, ANCESTOR, m0, l0, arena=arena_base)
        self.assertFalse(e0.accepted)
        self.assertEqual(e0.promotion_kind, 'none')
        self.assertEqual(e0.changed_slots, ())
        self.assertEqual(e0.parent_id, root_entry.policy_id)

        # Gen 1 (Regime 3: True x False -> `accepted=True, promotion_kind='joint', changed_slots=(0, 3)`)
        pol_uncomp = Policy(
            queue=C('p_add', V('cost'), _hinge(V('residual'), V('matched'))),
            hole=0,
            prune=0,
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=V('cost'),
        )
        m1 = _mock_meta_result(
            ANCESTOR, pol_uncomp, True, 'joint', 'val_accepted:coverage_gain', dummy_sum, dummy_sum, arena=arena_base
        )
        l1 = _mock_lib_result(pol_uncomp, EMPTY_LIBRARY, compressed_policy=False, val_summary=dummy_sum)
        e1 = resolve_generation_lineage(1, ANCESTOR, m1, l1, arena=arena_base)
        self.assertTrue(e1.accepted)
        self.assertEqual(e1.promotion_kind, 'joint')
        self.assertEqual(e1.changed_slot_names, ('queue', 'library'))
        self.assertEqual(e1.parent_id, e0.policy_id)

        # Gen 2 (Regime 2: False x True -> meta_search rejects all, Stitch admits `mabs_0` & compresses `pol_uncomp`!)
        pol_comp = lib_meta.bind_policy(pol_uncomp, compress=True)
        self.assertLess(ast_nodes(pol_comp.body), ast_nodes(pol_uncomp.body))
        self.assertTrue(are_policies_equivalent(pol_comp, pol_uncomp))

        m2 = _mock_meta_result(
            pol_uncomp, pol_uncomp, False, 'none', 'no_improving_candidate', dummy_sum, dummy_sum
        )
        l2 = _mock_lib_result(
            pol_comp, lib_meta, admitted_meta=('mabs_0',), compressed_policy=True, val_summary=dummy_sum
        )
        e2 = resolve_generation_lineage(2, pol_uncomp, m2, l2, arena=arena_meta)
        self.assertTrue(e2.accepted)
        self.assertEqual(e2.promotion_kind, 'library_compressed')
        self.assertEqual(e2.changed_slots, ())
        self.assertIn('mabs_0', e2.promotion_reason)
        self.assertEqual(e2.meta_primitives, ('mabs_0',))
        self.assertEqual(e2.parent_id, e1.policy_id)

        # Gen 3 (Regime 4: True x True -> meta_search promotes uncompressed `meta_queue` hinge + Stitch compresses!)
        pol_mq_uncomp = Policy(
            queue=pol_comp.queue,
            hole=0,
            prune=0,
            library=pol_comp.library,
            hindsight=0,
            meta_queue=C('p_sub', V('cost'), _hinge(V('gain'), V('refuted'))),
            extra_ops=lib_meta.meta_extra_ops,
        )
        pol_mq_comp = lib_meta.bind_policy(pol_mq_uncomp, compress=True)
        self.assertLess(ast_nodes(pol_mq_comp.body), ast_nodes(pol_mq_uncomp.body))

        m3 = _mock_meta_result(
            pol_comp, pol_mq_uncomp, True, 'meta_only', 'second_order_gain:meta_queue',
            dummy_sum, dummy_sum, arena=arena_meta,
        )
        l3 = _mock_lib_result(
            pol_mq_comp, lib_meta, compressed_policy=True, val_summary=dummy_sum
        )
        e3 = resolve_generation_lineage(3, pol_comp, m3, l3, arena=arena_meta)
        self.assertTrue(e3.accepted)
        self.assertEqual(e3.promotion_kind, 'meta_only')
        self.assertEqual(e3.changed_slot_names, ('meta_queue',))
        self.assertTrue(e3.promotion_reason.endswith('+mabs_compressed'))
        self.assertEqual(e3.parent_id, e2.policy_id)

        # Verify unbroken 5-node lineage chain `(root, e0, e1, e2, e3)` after JSON serialization!
        chain_json = json.loads(json.dumps([x.record() for x in (root_entry, e0, e1, e2, e3)]))
        self.assertEqual(verify_lineage_chain(chain_json), 5)

        # Guard checks against inconsistent inputs:
        # a) `meta_result.accepted=True` on an identical clone -> rejected!
        bad_m_clone = _mock_meta_result(ANCESTOR, ANCESTOR, True, 'object_only', 'fake', dummy_sum, dummy_sum)
        with self.assertRaisesRegex(ValueError, 'universally identical'):
            resolve_generation_lineage(0, ANCESTOR, bad_m_clone, l0)

        # b) `compressed_policy=True` when AST did NOT shrink -> rejected!
        bad_l_comp = _mock_lib_result(ANCESTOR, EMPTY_LIBRARY, compressed_policy=True, val_summary=dummy_sum)
        with self.assertRaisesRegex(ValueError, 'compressed_policy disagrees with AST node counts'):
            resolve_generation_lineage(0, ANCESTOR, m0, bad_l_comp)

        # c) `library_result.policy` not equivalent to `meta_result.promoted` -> rejected!
        bad_l_div = _mock_lib_result(OCCAM_SEMANTIC_POLICY, EMPTY_LIBRARY, compressed_policy=False, val_summary=dummy_sum)
        with self.assertRaisesRegex(ValueError, 'not universally equivalent to meta_result.promoted'):
            resolve_generation_lineage(0, ANCESTOR, m0, bad_l_div)

        # d) Contradictory `LineageEntry` slot-vs-kind (`object_only` claiming slot 5 `meta_queue`) -> rejected!
        with self.assertRaisesRegex(ValueError, 'object_only'):
            LineageEntry(
                generation=0, policy_id='abc', parent_id='def',
                accepted=True, promotion_kind='object_only', promotion_reason='bad',
                changed_slots=(5,), policy_nodes=8,
            )

    def test_generation_result_observational_hygiene_holdout_modes_and_validation(self):
        cfg = RSIConfig(seed=431, generations=2, bank_size=2, width=3, contract='hybrid', verify_vm=False)
        dev_bank = make_bank(4310, count=2, width=3, family='modular', max_depth=3, contract='hybrid')
        val_bank = make_bank(
            4311, count=2, width=3,
            excluded=[t['expected'] for t in dev_bank],
            family='modular', max_depth=3, contract='hybrid',
        )
        held_bank = make_bank(
            4312, count=2, width=3,
            excluded=[t['expected'] for t in dev_bank + val_bank],
            family='modular', max_depth=3, contract='hybrid',
        )
        trans_bank = make_bank(4313, count=2, width=4, family='modular', max_depth=3, contract='hybrid')

        dev_sum = evaluate(OCCAM_SEMANTIC_POLICY, dev_bank, budget=250, anytime_refine_budget=50, verify_vm=False)
        val_sum = evaluate(OCCAM_SEMANTIC_POLICY, val_bank, budget=250, anytime_refine_budget=50, verify_vm=False)

        m_res = _mock_meta_result(
            ANCESTOR, OCCAM_SEMANTIC_POLICY, True, 'joint', 'val_accepted:coverage_gain', dev_sum, val_sum
        )
        l_res = _mock_lib_result(
            OCCAM_SEMANTIC_POLICY, EMPTY_LIBRARY,
            archive=(OCCAM_SEMANTIC_POLICY, ANCESTOR),
            val_summary=val_sum,
        )
        lin = resolve_generation_lineage(0, ANCESTOR, m_res, l_res)

        # 1. Pure observational mode (`held_summary=None, transfer_summary=None`):
        gen_no_holdout = GenerationResult(
            generation=0,
            config=cfg,
            incumbent_policy=ANCESTOR,
            policy=OCCAM_SEMANTIC_POLICY,
            initial_library=EMPTY_LIBRARY,
            dual_library=EMPTY_LIBRARY,
            policy_archive=(OCCAM_SEMANTIC_POLICY, ANCESTOR),
            dev_corpus=(),
            lineage_entry=lin,
            meta_search=m_res,
            library_step=l_res,
            development_summary=dev_sum,
            validation_summary=val_sum,
            held_summary=None,
            transfer_summary=None,
            bank_ids=dict(
                development=[t['id'] for t in dev_bank],
                validation=[t['id'] for t in val_bank],
            ),
            cpu_ns=2500,
        )
        self.assertFalse(gen_no_holdout.holdout_evaluated)
        self.assertTrue(gen_no_holdout.accepted)
        self.assertEqual(gen_no_holdout.promotion_kind, 'joint')

        rec_obs = json.loads(json.dumps(gen_no_holdout.record()))
        self.assertIsNone(rec_obs['held'])
        self.assertIsNone(rec_obs['transfer'])
        self.assertIsNone(rec_obs['metrics']['held_solved'])
        self.assertIsNone(rec_obs['metrics']['transfer_solved'])

        # Verify ZERO hidden-row truth fields leak into `development_obs`, `validation_obs`, or `metrics`!
        for obs_block in (rec_obs['development_obs'], rec_obs['validation_obs']):
            self.assertNotIn('solved', obs_block)
            self.assertNotIn('overfit_count', obs_block)
            self.assertNotIn('solved_dag_gates', obs_block)
            for row in obs_block['rows']:
                self.assertNotIn('solved', row)

        # Corrupting `solved` & `overfit_count` on `dev_sum` and `val_sum` leaves `record()` IDENTICAL!
        corrupt_dev = copy.deepcopy(dev_sum)
        corrupt_val = copy.deepcopy(val_sum)
        corrupt_dev['solved'] = 999
        corrupt_val['overfit_count'] = 888
        for r in corrupt_dev['rows'] + corrupt_val['rows']:
            r['solved'] = not r['solved']
        gen_corrupt = GenerationResult(
            generation=0, config=cfg, incumbent_policy=ANCESTOR, policy=OCCAM_SEMANTIC_POLICY,
            initial_library=EMPTY_LIBRARY, dual_library=EMPTY_LIBRARY,
            policy_archive=(OCCAM_SEMANTIC_POLICY, ANCESTOR), dev_corpus=(),
            lineage_entry=lin, meta_search=m_res, library_step=l_res,
            development_summary=corrupt_dev, validation_summary=corrupt_val,
            bank_ids=gen_no_holdout.bank_ids, cpu_ns=2500,
        )
        self.assertEqual(gen_corrupt.record(), gen_no_holdout.record())

        # 2. Ex-post holdout mode (`held_summary` and `transfer_summary` both populated):
        held_sum = evaluate(OCCAM_SEMANTIC_POLICY, held_bank, budget=250, anytime_refine_budget=50, verify_vm=False)
        trans_sum = evaluate(OCCAM_SEMANTIC_POLICY, trans_bank, budget=300, anytime_refine_budget=50, verify_vm=False)
        gen_with_holdout = GenerationResult(
            generation=0, config=cfg, incumbent_policy=ANCESTOR, policy=OCCAM_SEMANTIC_POLICY,
            initial_library=EMPTY_LIBRARY, dual_library=EMPTY_LIBRARY,
            policy_archive=(OCCAM_SEMANTIC_POLICY, ANCESTOR), dev_corpus=(),
            lineage_entry=lin, meta_search=m_res, library_step=l_res,
            development_summary=dev_sum, validation_summary=val_sum,
            held_summary=held_sum, transfer_summary=trans_sum,
            bank_ids=dict(
                development=[t['id'] for t in dev_bank],
                validation=[t['id'] for t in val_bank],
                held=[t['id'] for t in held_bank],
                transfer=[t['id'] for t in trans_bank],
            ),
            cpu_ns=4000,
        )
        self.assertTrue(gen_with_holdout.holdout_evaluated)
        rec_full = json.loads(json.dumps(gen_with_holdout.record()))
        self.assertEqual(rec_full['metrics']['held_solved'], held_sum['solved'])
        self.assertEqual(rec_full['metrics']['transfer_solved'], trans_sum['solved'])

        # 3. Structural contract violations caught by `GenerationResult.__post_init__`:
        #    a) Half-populated holdouts (`held_summary` set while `transfer_summary` is None)
        with self.assertRaisesRegex(ValueError, 'both be dicts or both be None'):
            GenerationResult(
                generation=0, config=cfg, incumbent_policy=ANCESTOR, policy=OCCAM_SEMANTIC_POLICY,
                initial_library=EMPTY_LIBRARY, dual_library=EMPTY_LIBRARY,
                policy_archive=(OCCAM_SEMANTIC_POLICY, ANCESTOR), dev_corpus=(),
                lineage_entry=lin, meta_search=m_res, library_step=l_res,
                development_summary=dev_sum, validation_summary=val_sum,
                held_summary=held_sum, transfer_summary=None,
            )

        #    b) Active policy not at `policy_archive[0]`
        with self.assertRaisesRegex(ValueError, 'active policy at index 0'):
            GenerationResult(
                generation=0, config=cfg, incumbent_policy=ANCESTOR, policy=OCCAM_SEMANTIC_POLICY,
                initial_library=EMPTY_LIBRARY, dual_library=EMPTY_LIBRARY,
                policy_archive=(ANCESTOR, OCCAM_SEMANTIC_POLICY), dev_corpus=(),
                lineage_entry=lin, meta_search=m_res, library_step=l_res,
                development_summary=dev_sum, validation_summary=val_sum,
            )


if __name__ == '__main__':
    unittest.main()
