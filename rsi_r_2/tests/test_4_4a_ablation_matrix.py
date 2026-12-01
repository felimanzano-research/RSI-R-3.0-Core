"""Subpoint 4.4.a tests: `AblationMatrixResult`, `compute_ablation_digest`, `run_ablation_matrix`, and `audit_ablation_matrix`."""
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
from task_families import macro_mux, make_bank
from policy import OCCAM_SEMANTIC_POLICY, Policy
from rsi import ABLATION_PRESETS, RSIConfig
from campaign import compute_lineage_digest, strip_timing_fields
from cli import (
    AblationMatrixResult, audit_ablation_matrix, compute_ablation_digest,
    is_ablation_matrix_record, run_ablation_matrix,
)

EXPECTED_20_MODULE_DAG = {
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
    'cli.py': {'policy', 'stitch', 'rsi', 'campaign'},
}


def _inflate_all_clocks(obj, delta_ns=5_555_555):
    if isinstance(obj, dict):
        return {
            k: (v + delta_ns if k in ('cpu_ns', 'scheduler_cpu_ns') and isinstance(v, int) else _inflate_all_clocks(v, delta_ns))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_inflate_all_clocks(x, delta_ns) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_inflate_all_clocks(x, delta_ns) for x in obj)
    return obj


class Step4Subpoint4PartAAblationMatrixTests(unittest.TestCase):
    def test_portability_and_acyclic_20_module_dag_with_cli_core(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py') if p.name != '__main__.py'}
        self.assertTrue(set(EXPECTED_20_MODULE_DAG).issubset(set(pkg_files)))
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}
        deps_by_file = {}
        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            deps = set()
            for node in ast.walk(ast.parse(fpath.read_text(encoding='utf-8'))):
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
            deps_by_file[fname] = deps
            if fname in EXPECTED_20_MODULE_DAG:
                self.assertEqual(deps, EXPECTED_20_MODULE_DAG[fname])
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
        self.assertNotIn('cli', deps_by_file['campaign.py'])
        for synth_mod in ('reachability.py', 'search.py', 'policy.py', 'stitch.py', 'tasks.py', 'hindsight.py', 'meta_search.py', 'rsi.py'):
            self.assertNotIn('baselines', deps_by_file[synth_mod])
            self.assertNotIn('campaign', deps_by_file[synth_mod])
            self.assertNotIn('cli', deps_by_file[synth_mod])

    def test_all_seven_presets_ceteris_paribus_digest_determinism_and_json_audit(self):
        cfg = RSIConfig(
            seed=44001, generations=1, bank_size=2, width=3, contract='hybrid',
            task_budget=180, transfer_budget=260, anytime_refine_budget=40,
            meta_limit=8, meta_budget=120, max_evals=2, max_conflicts=6, verify_vm=False,
        )
        base_kw = dict(
            baseline_max_nodes=7, baseline_max_gates=3,
            held_bu_budget=600, transfer_bu_budget=800,
            held_dag_budget=800, transfer_dag_budget=1_000,
        )
        mat_1 = run_ablation_matrix(cfg, presets=ABLATION_PRESETS, **base_kw)
        mat_2 = run_ablation_matrix(cfg.record(), presets=ABLATION_PRESETS, **base_kw)

        self.assertEqual(mat_1.presets, ABLATION_PRESETS)
        self.assertEqual(mat_1.reference_preset, 'full')
        self.assertTrue(mat_1.holdout_evaluated)
        self.assertEqual(mat_1.matrix_digest, mat_2.matrix_digest)
        self.assertEqual(strip_timing_fields(mat_1.record()), strip_timing_fields(mat_2.record()))

        ref_cmp = mat_1.comparisons_vs_reference['full']
        self.assertTrue(ref_cmp['is_reference'])
        self.assertEqual(ref_cmp['held_vs_reference']['delta_solved'], 0)
        self.assertEqual(ref_cmp['transfer_vs_reference']['delta_solved'], 0)

        self.assertIsNone(mat_1.campaigns['no_cegar'].generations[0].meta_search.cegar_stats)
        self.assertEqual(mat_1.campaigns['no_stitch'].generations[0].library_step.guard_reason, 'stitch_disabled')
        self.assertEqual(mat_1.campaigns['no_hindsight'].generations[0].meta_search.hindsight_filter_stats['total_conflicts'], 0)
        self.assertEqual(mat_1.campaigns['first_order_only'].trajectory.second_order_promotions, 0)

        mat_json = json.loads(json.dumps(mat_1.record()))
        self.assertTrue(is_ablation_matrix_record(mat_json))
        self.assertFalse(is_ablation_matrix_record(mat_1.campaigns['full'].record()))

        checks = audit_ablation_matrix(mat_json, require_baselines=True)
        self.assertGreater(checks, 500)
        self.assertEqual(audit_ablation_matrix(mat_1, require_baselines=True), checks)

        inflated_json = _inflate_all_clocks(mat_json, delta_ns=4_321_000)
        self.assertEqual(compute_ablation_digest(inflated_json), mat_1.matrix_digest)
        self.assertEqual(audit_ablation_matrix(inflated_json, require_baselines=True), checks)

        mat_obs = run_ablation_matrix(cfg, presets=('no_stitch', 'first_order_only'), reference_preset='no_stitch', evaluate_holdout=False)
        self.assertFalse(mat_obs.holdout_evaluated)
        self.assertEqual(mat_obs.reference_preset, 'no_stitch')
        self.assertIsNone(mat_obs.comparisons_vs_reference['first_order_only']['held_vs_reference'])
        self.assertGreater(audit_ablation_matrix(json.loads(json.dumps(mat_obs.record()))), 60)

        with self.assertRaisesRegex(ValueError, 'Unknown ablation preset'):
            run_ablation_matrix(cfg, presets=('full', 'oracle_ablation'))
        with self.assertRaisesRegex(ValueError, 'Duplicate ablation preset'):
            run_ablation_matrix(cfg, presets=('full', 'full'))
        with self.assertRaisesRegex(ValueError, 'not a bare string'):
            run_ablation_matrix(cfg, presets='full')
        with self.assertRaisesRegex(ValueError, 'reference_preset'):
            run_ablation_matrix(cfg, presets=('full', 'no_stitch'), reference_preset='no_cegar')

    def test_scientific_deltas_and_tamper_detection_in_audit_ablation_matrix(self):
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        w3_mux = make_bank(43122, count=8, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        held_mux = w3_mux[3:5]
        nested_tt = scalar_bool_truth(macro_mux(V('x0'), macro_mux(V('x1'), V('x2'), V('x3')), V('x0')), 4)
        nested_w4 = dict(id='nested_mux_w4_ablate', width=4, family='mux_routing', contract='mcsp', expected=nested_tt)
        other_w4 = [t for t in make_bank(43231, count=3, width=4, family='mux_routing', max_depth=3, contract='mcsp') if t['expected'] != nested_tt][:1]
        trans_mux = [nested_w4] + other_w4
        mux_banks = [
            dict(development=w3_mux[:1], validation=w3_mux[1:3], held=held_mux, transfer=trans_mux),
            dict(development=w3_mux[5:6], validation=w3_mux[6:8], held=held_mux, transfer=trans_mux),
        ]
        inc_obj_only = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue, hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=OCCAM_SEMANTIC_POLICY.prune, library=0, hindsight=0, meta_queue=V('cost'),
        )
        cfg_mux = RSIConfig(
            seed=43122, generations=2, bank_size=2, width=3,
            family='mux_routing', contract='mcsp', task_max_depth=3,
            task_budget=350, transfer_budget=650, anytime_refine_budget=70,
            meta_limit=96, meta_budget=450, max_evals=4, max_conflicts=8, verify_vm=False,
        )
        mat = run_ablation_matrix(
            cfg_mux, presets=('full', 'no_stitch', 'first_order_only'),
            initial_policy=inc_obj_only, initial_dev_corpus=mux_corpus,
            task_banks_by_gen=mux_banks, include_baselines=False,
        )
        self.assertLess(mat.comparisons_vs_reference['no_stitch']['transfer_vs_reference']['delta_solved'], 0)
        self.assertLess(mat.comparisons_vs_reference['first_order_only']['transfer_vs_reference']['delta_solved'], 0)

        clean_json = json.loads(json.dumps(mat.record()))
        self.assertGreater(audit_ablation_matrix(clean_json, task_banks_by_gen=mux_banks), 300)

        bad_digest = copy.deepcopy(clean_json)
        bad_digest['matrix_digest'] = 'a' * 64
        with self.assertRaisesRegex(ValueError, 'Tampered or mismatched matrix_digest'):
            audit_ablation_matrix(bad_digest, task_banks_by_gen=mux_banks)

        bad_cp = copy.deepcopy(clean_json)
        bad_cp['campaigns']['no_stitch']['config']['task_budget'] = 100
        bad_cp['campaigns']['no_stitch']['generations'][0]['config']['task_budget'] = 100
        bad_cp['campaigns']['no_stitch']['generations'][1]['config']['task_budget'] = 100
        new_ld = compute_lineage_digest(bad_cp['campaigns']['no_stitch'])
        bad_cp['campaigns']['no_stitch']['lineage_digest'] = new_ld
        bad_cp['campaigns']['no_stitch']['metrics']['lineage_digest'] = new_ld
        bad_cp['summary_table']['no_stitch']['lineage_digest'] = new_ld
        bad_cp['comparisons_vs_reference']['no_stitch']['cand_lineage_digest'] = new_ld
        bad_cp['matrix_digest'] = compute_ablation_digest(bad_cp)
        with self.assertRaisesRegex(ValueError, 'ceteris-paribus'):
            audit_ablation_matrix(bad_cp, task_banks_by_gen=mux_banks)

        bad_cmp = copy.deepcopy(clean_json)
        bad_cmp['comparisons_vs_reference']['no_stitch']['transfer_vs_reference']['delta_solved'] = 0
        bad_cmp['matrix_digest'] = compute_ablation_digest(bad_cmp)
        with self.assertRaisesRegex(ValueError, 'Tampered or mismatched comparisons_vs_reference'):
            audit_ablation_matrix(bad_cmp, task_banks_by_gen=mux_banks)

        bad_cell = copy.deepcopy(clean_json)
        bad_cell['campaigns']['no_stitch']['generations'][1]['transfer']['solved'] += 1
        with self.assertRaises(ValueError):
            audit_ablation_matrix(bad_cell, task_banks_by_gen=mux_banks)


if __name__ == '__main__':
    unittest.main()
