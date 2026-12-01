"""Subpoint 4.3.3.a tests: isolated `audit_generation` across all 4 regimes, JSON round-trip, and tamper detection."""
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
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY
from rsi import RSIConfig, evolve_generation
from campaign import audit_generation


EXPECTED_19_MODULE_DAG = {
    '__init__.py': set(), 'vm.py': {'resource_meter'}, 'core.py': {'resource_meter', 'vm'}, 'qf_lia.py': {'resource_meter', 'core'},
    'algebra.py': {'resource_meter', 'vm', 'core', 'qf_lia'}, 'probe_bank.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'meta_cegar.py': {'resource_meter', 'core', 'qf_lia', 'probe_bank'}, 'circuit.py': {'resource_meter', 'vm', 'core'},
    'task_families.py': {'core', 'circuit'}, 'baselines.py': {'core', 'circuit', 'task_families'},
    'reachability.py': {'resource_meter', 'core'}, 'search.py': {'resource_meter', 'core', 'meta_frontier'}, 'policy.py': {'vm', 'core', 'meta_cegar'},
    'stitch.py': {'resource_meter', 'vm', 'core', 'qf_lia', 'algebra', 'meta_cegar', 'circuit', 'task_families', 'reachability', 'search', 'policy'},
    'tasks.py': {'resource_meter', 'core', 'circuit', 'task_families', 'reachability', 'search', 'policy', 'stitch', 'contextual_memory'},
    'hindsight.py': {'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks'},
    'meta_search.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'task_families', 'search', 'policy', 'stitch', 'tasks', 'hindsight', 'meta_frontier', 'meta_selection'},
    'rsi.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'task_families', 'circuit', 'policy', 'stitch', 'tasks', 'meta_search'},
    'campaign.py': {'productivity_assay', 'resource_meter', 'core', 'meta_cegar', 'circuit', 'baselines', 'policy', 'stitch', 'tasks', 'meta_search', 'rsi'},
}


class Step4Subpoint3Part3aGenerationAuditTests(unittest.TestCase):
    def test_portability_and_acyclic_19_module_dag_with_audit_generation(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertTrue(set(EXPECTED_19_MODULE_DAG).issubset(set(pkg_files)))
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}
        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            deps = set()
            for node in ast.walk(ast.parse(src)):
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
            if fname in EXPECTED_19_MODULE_DAG and fname != 'campaign.py':
                self.assertEqual(deps, EXPECTED_19_MODULE_DAG[fname])
            elif fname == 'campaign.py':
                self.assertTrue(EXPECTED_19_MODULE_DAG['campaign.py'].issubset(deps))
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

    def test_authentic_audit_generation_across_regimes_ablations_and_json_roundtrip(self):
        cfg = RSIConfig(
            seed=60332, generations=2, bank_size=3, width=3, contract='hybrid',
            task_budget=300, transfer_budget=450, anytime_refine_budget=55,
            meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        g0_obs = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=False)
        g0_full = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=True)
        g1_full = evolve_generation(
            1, g0_full.policy, config=cfg, dual_library=g0_full.dual_library,
            policy_archive=g0_full.policy_archive, dev_corpus=g0_full.dev_corpus,
            evaluate_holdout=True,
        )

        g0_obs_json = json.loads(json.dumps(g0_obs.record()))
        g0_full_json = json.loads(json.dumps(g0_full.record()))
        g1_full_json = json.loads(json.dumps(g1_full.record()))

        c_obs = audit_generation(
            g0_obs_json, expected_generation=0, expected_config=cfg.record(),
            expected_incumbent=ANCESTOR.record(), expected_initial_library=EMPTY_LIBRARY.record(),
        )
        c_full0 = audit_generation(
            g0_full_json, expected_generation=0, expected_config=cfg,
            expected_incumbent=ANCESTOR, expected_initial_library=EMPTY_LIBRARY,
        )
        c_full1 = audit_generation(
            g1_full_json, expected_generation=1, expected_config=cfg,
            expected_incumbent=g0_full.policy, expected_initial_library=g0_full.dual_library,
        )
        self.assertGreater(c_obs, 100)
        self.assertGreater(c_full0, c_obs)
        self.assertGreater(c_full1, 100)
        self.assertEqual(
            audit_generation(
                g0_full, expected_generation=0, expected_config=cfg,
                expected_incumbent=ANCESTOR, expected_initial_library=EMPTY_LIBRARY,
            ),
            c_full0,
        )

        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        w3_pool = make_bank(43122, count=5, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        dev_m, val_m, held_m = w3_pool[:1], w3_pool[1:3], w3_pool[3:5]
        trans_m = make_bank(43123, count=2, width=4, family='mux_routing', max_depth=3, contract='mcsp')
        cfg_adm = RSIConfig(
            seed=43122, bank_size=2, width=3, family='mux_routing', contract='mcsp',
            task_budget=350, transfer_budget=550, anytime_refine_budget=70,
            meta_limit=4, meta_budget=60, max_evals=1, verify_vm=True,
        )
        gen_adm = evolve_generation(
            0, OCCAM_SEMANTIC_POLICY, config=cfg_adm, dev_corpus=mux_corpus,
            development_bank=dev_m, validation_bank=val_m,
            held_bank=held_m, transfer_bank=trans_m,
            roots_override=(OCCAM_SEMANTIC_POLICY.body,), evaluate_holdout=True,
        )
        self.assertEqual(gen_adm.library_step.admitted_task, ('abs_0',))
        adm_json = json.loads(json.dumps(gen_adm.record()))
        self.assertGreater(
            audit_generation(
                adm_json, development_bank=dev_m, validation_bank=val_m,
                held_bank=held_m, transfer_bank=trans_m,
            ),
            80,
        )

        dev_43120 = make_bank(43120, count=2, width=3, family='mux_routing', max_depth=3, contract='hybrid')
        val_43129 = make_bank(
            43129, count=3, width=3,
            excluded=[t['expected'] for t in dev_43120],
            family='mux_routing', max_depth=3, contract='hybrid',
        )
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        hinge_active = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue, hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=hinge(V('refuted'), 0), library=MDL_REFERENCE_POLICY.library,
            hindsight=0, meta_queue=C('p_sub', V('cost'), hinge(V('gain'), V('refuted'))),
        )
        hinge_peer = Policy(
            queue=C('p_add', V('cost'), hinge(V('residual'), V('matched'))),
            hole=0, prune=V('refuted'), library=MDL_REFERENCE_POLICY.library,
            hindsight=0, meta_queue=V('cost'),
        )
        cfg_rev = RSIConfig(
            seed=43120, bank_size=3, width=3, family='mux_routing', contract='hybrid',
            task_budget=350, anytime_refine_budget=70, meta_limit=4, meta_budget=60,
            max_evals=1, verify_vm=True,
        )
        gen_rev = evolve_generation(
            0, hinge_active, config=cfg_rev,
            policy_archive=(hinge_active, hinge_peer), dev_corpus=mux_corpus,
            development_bank=dev_43120[:1], validation_bank=val_43129,
            roots_override=(hinge_active.body,), evaluate_holdout=False,
        )
        self.assertTrue(gen_rev.library_step.reverted_task)
        self.assertEqual(gen_rev.promotion_kind, 'library_compressed')
        rev_json = json.loads(json.dumps(gen_rev.record()))
        self.assertGreater(
            audit_generation(rev_json, development_bank=dev_43120[:1], validation_bank=val_43129),
            60,
        )

        small_b = banks(43199, 0, count=2, width=3, max_depth=3, contract='hybrid')
        for preset in ('first_order_only', 'no_cegar', 'no_hindsight', 'no_occam_gate'):
            acfg = RSIConfig.for_ablation(
                preset, seed=43199, bank_size=2, width=3,
                task_budget=180, anytime_refine_budget=40,
                meta_limit=8, meta_budget=120, max_evals=2, verify_vm=False,
            )
            g_ab = evolve_generation(0, ANCESTOR, config=acfg, task_banks=small_b, evaluate_holdout=False)
            self.assertGreater(
                audit_generation(json.loads(json.dumps(g_ab.record())), task_banks=small_b),
                30,
            )

    def test_comprehensive_tamper_detection_in_audit_generation(self):
        cfg = RSIConfig(
            seed=60332, generations=1, bank_size=3, width=3, contract='hybrid',
            task_budget=300, transfer_budget=450, anytime_refine_budget=55,
            meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        gen = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=True)
        base_json = json.loads(json.dumps(gen.record()))
        self.assertGreater(audit_generation(base_json), 100)

        with self.assertRaisesRegex(ValueError, 'incumbent_policy disagrees'):
            audit_generation(base_json, expected_incumbent=OCCAM_SEMANTIC_POLICY)

        bad_seed = copy.deepcopy(base_json)
        bad_seed['config']['seed'] = 999999
        with self.assertRaisesRegex(ValueError, 'development bank_ids'):
            audit_generation(bad_seed)

        no_traces = copy.deepcopy(base_json)
        no_traces['development_obs'].pop('traces', None)
        with self.assertRaisesRegex(ValueError, 'missing required search traces'):
            audit_generation(no_traces)

        bad_cids = copy.deepcopy(base_json)
        bad_cids['lineage_entry']['universal_cids'] = [9, 9, 9, 9, 9, 9]
        with self.assertRaisesRegex(ValueError, 'tampered lineage_entry.universal_cids'):
            audit_generation(bad_cids)

        bad_reason = copy.deepcopy(base_json)
        bad_reason['lineage_entry']['promotion_reason'] = 'forged_reason'
        bad_reason['metrics']['promotion_reason'] = 'forged_reason'
        with self.assertRaisesRegex(ValueError, 'tampered lineage_entry'):
            audit_generation(bad_reason)

        dup_arch = copy.deepcopy(base_json)
        clone_pol = Policy(C('p_add', V('cost'), 0), 0, C('p_sub', 0, V('nodes')), 0, 1, V('cost'))
        dup_arch['policy_archive'] = [base_json['policy'], ANCESTOR.record(), clone_pol.record()]
        dup_arch['library_step']['archive_ids'] = [base_json['policy']['id'], ANCESTOR.key, clone_pol.key]
        dup_arch['metrics']['archive_size'] = 3
        with self.assertRaisesRegex(ValueError, 'duplicate universal CEGAR clones'):
            audit_generation(dup_arch)

        bad_corp = copy.deepcopy(base_json)
        bad_corp['dev_corpus'].append(['v', 'x0'])
        bad_corp['library_step']['dev_corpus_size'] = len(bad_corp['dev_corpus'])
        bad_corp['metrics']['dev_corpus_size'] = len(bad_corp['dev_corpus'])
        with self.assertRaisesRegex(ValueError, 'Invalid AST in generation 0 dev_corpus'):
            audit_generation(bad_corp)

        bad_tr = copy.deepcopy(base_json)
        bad_tr['transfer']['solved'] += 1
        bad_tr['metrics']['transfer_solved'] += 1
        with self.assertRaisesRegex(ValueError, 'Summary metric solved'):
            audit_generation(bad_tr)

        cfg_fo = RSIConfig.for_ablation(
            'first_order_only', seed=43199, bank_size=2, width=3,
            task_budget=180, anytime_refine_budget=40, meta_limit=6, meta_budget=90,
            max_evals=2, verify_vm=False,
        )
        g_fo = evolve_generation(0, ANCESTOR, config=cfg_fo, evaluate_holdout=False)
        bad_fo = json.loads(json.dumps(g_fo.record()))
        bad_fo['library_step']['stitch_telemetry']['vm_library_calls'] = 5
        with self.assertRaisesRegex(ValueError, 'stitch_disabled'):
            audit_generation(bad_fo)

        forged_rb = copy.deepcopy(base_json)
        p_val = forged_rb['meta_search']['promoted_val_obs']
        c_ids = [r['id'] for r in p_val['rows'] if r['consistent']]
        c_gates = sum(r['dag_gates'] for r in p_val['rows'] if r['consistent'])
        c_comp = sum(r['compressed_nodes'] for r in p_val['rows'] if r['consistent'])
        forged_rb['library_step']['proposed_task'] = ['abs_0']
        forged_rb['library_step']['stitch_telemetry']['added_task'] = ['abs_0']
        forged_rb['library_step']['reverted_task'] = True
        forged_rb['library_step']['guard_passed'] = False
        forged_rb['library_step']['guard_reason'] = 'val_occam_gate_bloat'
        forged_rb['library_step']['validation_comparison'] = dict(
            accepted=False, reason='insufficient_gain', total_tasks=p_val['total'],
            cand_consistent=p_val['consistent'], ref_consistent=p_val['consistent'],
            gained_ids=[], lost_ids=[], common_ids=c_ids,
            common_cand_dag_gates=c_gates, common_ref_dag_gates=c_gates, delta_common_dag_gates=0,
            common_cand_compressed_nodes=c_comp, common_ref_compressed_nodes=c_comp, delta_common_compressed_nodes=0,
            common_cand_tree_nodes=c_comp, common_ref_tree_nodes=c_comp,
            cand_expansions=p_val['total_expansions'], ref_expansions=p_val['total_expansions'],
            delta_expansions=0, required_expansion_saving=5,
        )
        with self.assertRaisesRegex(ValueError, 'tampered library rollback reason'):
            audit_generation(forged_rb)


if __name__ == '__main__':
    unittest.main()
