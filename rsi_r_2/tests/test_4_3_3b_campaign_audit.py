"""Subpoint 4.3.3.b tests: end-to-end `audit_campaign` from JSON records, clock perturbation invariance, and multi-layer tamper detection."""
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
from task_families import banks, macro_mux, make_bank
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY, Policy
from rsi import RSIConfig
from campaign import audit_campaign, compute_lineage_digest, run_campaign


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


def _inflate_all_clocks(obj, delta_ns=3_333_333):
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


class Step4Subpoint3Part3bCampaignAuditTests(unittest.TestCase):
    def test_portability_and_acyclic_19_module_dag_with_audit_campaign(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertTrue(set(EXPECTED_19_MODULE_DAG).issubset(set(pkg_files)))
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}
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

    def test_authentic_campaign_json_audit_across_modes_stitch_and_clock_perturbation(self):
        cfg = RSIConfig(
            seed=60332, generations=2, bank_size=3, width=3, contract='hybrid',
            task_budget=300, transfer_budget=450, anytime_refine_budget=55,
            meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        base_kw = dict(
            baseline_max_nodes=7, baseline_max_gates=3,
            held_bu_budget=900, transfer_bu_budget=1_200,
            held_dag_budget=1_200, transfer_dag_budget=1_600,
        )

        camp = run_campaign(cfg, **base_kw)
        camp_json = json.loads(json.dumps(camp.record()))
        checks_json = audit_campaign(camp_json, require_baselines=True)
        self.assertGreater(checks_json, 350)
        self.assertEqual(audit_campaign(camp, require_baselines=True), checks_json)

        inflated_json = _inflate_all_clocks(camp_json, delta_ns=8_765_432)
        self.assertEqual(audit_campaign(inflated_json, require_baselines=True), checks_json)

        camp_obs = run_campaign(cfg, evaluate_holdout=False)
        obs_json = json.loads(json.dumps(camp_obs.record()))
        self.assertGreater(audit_campaign(obs_json), 200)
        with self.assertRaisesRegex(ValueError, 'require_baselines=True cannot hold'):
            audit_campaign(obs_json, require_baselines=True)

        camp_nobase = run_campaign(cfg, evaluate_holdout=True, include_baselines=False)
        nobase_json = json.loads(json.dumps(camp_nobase.record()))
        self.assertGreater(audit_campaign(nobase_json), 250)
        with self.assertRaisesRegex(ValueError, 'missing required holdout_baselines'):
            audit_campaign(nobase_json, require_baselines=True)

        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        w3_mux = make_bank(43122, count=8, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        held_mux = w3_mux[3:5]
        nested_tt = scalar_bool_truth(macro_mux(V('x0'), macro_mux(V('x1'), V('x2'), V('x3')), V('x0')), 4)
        nested_w4 = dict(id='nested_mux_w4_audit', width=4, family='mux_routing', contract='mcsp', expected=nested_tt)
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
            meta_limit=96, meta_budget=450, max_evals=4, max_conflicts=8, verify_vm=True,
        )
        camp_mux = run_campaign(
            cfg_mux, initial_policy=inc_obj_only, initial_dev_corpus=mux_corpus,
            task_banks_by_gen=mux_banks, baseline_max_nodes=8, baseline_max_gates=4,
            held_bu_budget=2_000, transfer_bu_budget=3_500,
            held_dag_budget=3_000, transfer_dag_budget=4_500,
        )
        self.assertGreaterEqual(len(camp_mux.final_library.task_primitives), 1)
        mux_json = json.loads(json.dumps(camp_mux.record()))
        self.assertGreater(audit_campaign(mux_json, task_banks_by_gen=mux_banks, require_baselines=True), 350)

    def test_inter_generational_baseline_trajectory_and_digest_tamper_detection(self):
        cfg = RSIConfig(
            seed=60332, generations=2, bank_size=3, width=3, contract='hybrid',
            task_budget=300, transfer_budget=450, anytime_refine_budget=55,
            meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        camp = run_campaign(
            cfg, baseline_max_nodes=7, baseline_max_gates=3,
            held_bu_budget=900, transfer_bu_budget=1_200,
            held_dag_budget=1_200, transfer_dag_budget=1_600,
        )
        clean_json = json.loads(json.dumps(camp.record()))

        bad_digest = copy.deepcopy(clean_json)
        bad_digest['lineage_digest'] = 'f' * 64
        bad_digest['metrics']['lineage_digest'] = 'f' * 64
        with self.assertRaisesRegex(ValueError, 'Tampered or mismatched lineage_digest'):
            audit_campaign(bad_digest)

        bad_seed_held = copy.deepcopy(clean_json)
        orig_sh_solved = bad_seed_held['seed_held']['solved']
        new_sh_solved = orig_sh_solved + 1 if orig_sh_solved < 3 else orig_sh_solved - 1
        delta_shift = orig_sh_solved - new_sh_solved
        bad_seed_held['seed_held']['solved'] = new_sh_solved
        bad_seed_held['seed_held']['unsolved'] = 3 - new_sh_solved
        bad_seed_held['trajectory']['points'][0]['held_solved'] = new_sh_solved
        bad_seed_held['trajectory']['held_delta']['ref_solved'] = new_sh_solved
        bad_seed_held['trajectory']['held_delta']['delta_solved'] += delta_shift
        bad_seed_held['lineage_digest'] = compute_lineage_digest(bad_seed_held)
        bad_seed_held['metrics']['lineage_digest'] = bad_seed_held['lineage_digest']
        bad_seed_held['metrics']['seed_held_solved'] = new_sh_solved
        bad_seed_held['metrics']['delta_held_solved'] += delta_shift
        bad_seed_held['metrics']['held_delta'] = copy.deepcopy(bad_seed_held['trajectory']['held_delta'])
        with self.assertRaisesRegex(ValueError, 'Summary metric solved'):
            audit_campaign(bad_seed_held)

        bad_base = copy.deepcopy(clean_json)
        bad_base['holdout_baselines']['held']['bottom_up_base']['rows'][0]['term'] = [
            'call', 'abs_0', ['v', 'x0'], ['v', 'x1'], ['v', 'x2'],
        ]
        bad_base['lineage_digest'] = compute_lineage_digest(bad_base)
        bad_base['metrics']['lineage_digest'] = bad_base['lineage_digest']
        with self.assertRaisesRegex(ValueError, 'illegally used non-base helper'):
            audit_campaign(bad_base)

        bad_splice = copy.deepcopy(clean_json)
        bad_splice['generations'][1]['incumbent_policy'] = ANCESTOR.record()
        bad_splice['lineage_digest'] = compute_lineage_digest(bad_splice)
        bad_splice['metrics']['lineage_digest'] = bad_splice['lineage_digest']
        with self.assertRaises(ValueError):
            audit_campaign(bad_splice)

        bad_traj = copy.deepcopy(clean_json)
        bad_traj['trajectory']['promotion_counts']['meta_only'] += 1
        bad_traj['lineage_digest'] = compute_lineage_digest(bad_traj)
        bad_traj['metrics']['lineage_digest'] = bad_traj['lineage_digest']
        with self.assertRaisesRegex(ValueError, 'promotion_counts'):
            audit_campaign(bad_traj)

        bad_leak = copy.deepcopy(clean_json)
        bad_leak['generations'][0]['development_obs']['overfit_count'] = 0
        bad_leak['lineage_digest'] = compute_lineage_digest(bad_leak)
        bad_leak['metrics']['lineage_digest'] = bad_leak['lineage_digest']
        with self.assertRaisesRegex(ValueError, 'Hidden ground-truth key'):
            audit_campaign(bad_leak)

        bad_notrace = copy.deepcopy(clean_json)
        bad_notrace['generations'][1]['development_obs'].pop('traces', None)
        bad_notrace['lineage_digest'] = compute_lineage_digest(bad_notrace)
        bad_notrace['metrics']['lineage_digest'] = bad_notrace['lineage_digest']
        with self.assertRaisesRegex(ValueError, 'missing required search traces'):
            audit_campaign(bad_notrace)

        b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        b1_contam = banks(cfg.seed, 1, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        b1_contam['development'][0] = copy.deepcopy(b0['held'][0])
        b1_contam['development'][0]['id'] = clean_json['generations'][1]['bank_ids']['development'][0]
        with self.assertRaisesRegex(ValueError, 'Truth-table contamination'):
            audit_campaign(clean_json, task_banks_by_gen=[b0, b1_contam])


if __name__ == '__main__':
    unittest.main()
