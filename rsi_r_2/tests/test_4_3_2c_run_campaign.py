"""Subpoint 4.3.2.c tests: `run_campaign`, deterministic digest reproducibility, counterfactual isolation, and `full` vs `first_order_only` / baselines."""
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
    banks, macro_mux, make_bank, stratified_inductive_mask, uses_inductive,
)
from baselines import BASELINE_NAMES
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY
from rsi import RSIConfig
from campaign import CampaignResult, run_campaign, strip_timing_fields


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
    'campaign.py': {'productivity_assay', 'resource_meter', 'core', 'baselines', 'policy', 'stitch', 'tasks', 'rsi'},
}


def _flip_hidden_rows(task_list):
    out = copy.deepcopy(task_list)
    for t in out:
        obs_m = t.get('observed_mask')
        if obs_m is not None:
            t['expected'] = tuple(bit if ((obs_m >> idx) & 1) else (1 - bit) for idx, bit in enumerate(t['expected']))
            verify_task_mask_hygiene(t)
    return out


def _complement_entire_holdout_split(task_list, seed_tag, forbidden_tts=()):
    forbidden = {tuple(int(x) for x in tt) for tt in forbidden_tts}
    out = []
    for idx, orig in enumerate(task_list):
        t = copy.deepcopy(orig)
        w = int(t['width'])
        comp_tt = tuple(1 - int(b) for b in t['expected'])
        if comp_tt in forbidden:
            raise AssertionError('Complemented holdout truth table collided with dev/val')
        t['expected'] = comp_tt
        if uses_inductive(t['contract']):
            omask, vis = stratified_inductive_mask(comp_tt, w, f'cf:{seed_tag}:{idx}')
            t['observed_mask'] = omask
            t['visible_expected'] = vis
        verify_task_mask_hygiene(t)
        out.append(t)
    return out


class Step4Subpoint3Part2cRunCampaignTests(unittest.TestCase):
    def test_portability_and_acyclic_19_module_dag_with_run_campaign(self):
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

    def test_deterministic_reproducibility_holdout_parity_and_input_guards(self):
        cfg = RSIConfig(
            seed=60332, generations=2, bank_size=3, width=3, contract='hybrid',
            task_budget=300, transfer_budget=450, anytime_refine_budget=55,
            meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        base_kw = dict(
            baseline_max_nodes=7, baseline_max_gates=3,
            held_bu_budget=1_000, transfer_bu_budget=1_500,
            held_dag_budget=1_500, transfer_dag_budget=2_000,
        )
        camp_1 = run_campaign(cfg, **base_kw)
        camp_2 = run_campaign(cfg.record(), **base_kw)
        self.assertEqual(camp_1.lineage_digest, camp_2.lineage_digest)
        self.assertEqual(camp_1.final_policy, camp_2.final_policy)
        self.assertEqual(camp_1.final_library, camp_2.final_library)
        self.assertEqual(camp_1.trajectory, camp_2.trajectory)
        self.assertEqual(strip_timing_fields(camp_1.record()), strip_timing_fields(camp_2.record()))

        rec_json = json.loads(json.dumps(camp_1.record()))
        reloaded = CampaignResult.from_record(rec_json)
        self.assertEqual(reloaded.lineage_digest, camp_1.lineage_digest)

        camp_obs = run_campaign(cfg, evaluate_holdout=False)
        camp_no_base = run_campaign(cfg, evaluate_holdout=True, include_baselines=False)
        for other in (camp_obs, camp_no_base):
            self.assertEqual(other.final_policy, camp_1.final_policy)
            self.assertEqual(other.final_library, camp_1.final_library)
            self.assertEqual(other.lineage, camp_1.lineage)

        with self.assertRaisesRegex(ValueError, 'requires evaluate_holdout=True'):
            run_campaign(cfg, evaluate_holdout=False, include_baselines=True)
        b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        with self.assertRaisesRegex(ValueError, 'both be provided or both be None'):
            run_campaign(cfg, held_bank=b0['held'])
        with self.assertRaisesRegex(ValueError, 'task_banks_by_gen length'):
            run_campaign(cfg, task_banks_by_gen=[b0])
        b1 = banks(cfg.seed, 1, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        drifted_b1 = copy.deepcopy(b1)
        drifted_b1['held'] = make_bank(
            99111, count=cfg.bank_size, width=cfg.width,
            excluded=[t['expected'] for t in b1['development'] + b1['validation']],
            family='modular', max_depth=3, contract='hybrid',
        )
        with self.assertRaisesRegex(ValueError, 'Non-constant holdout banks'):
            run_campaign(cfg, task_banks_by_gen=[b0, drifted_b1], include_baselines=False)

    def test_multi_generation_counterfactual_holdout_isolation(self):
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
        b0_clean = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        b1_clean = banks(cfg.seed, 1, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        all_train_tts = [
            t['expected']
            for t in (b0_clean['development'] + b0_clean['validation'] + b1_clean['development'] + b1_clean['validation'])
        ]
        cf_held = _complement_entire_holdout_split(b0_clean['held'], 'camp_h60332', forbidden_tts=all_train_tts)
        cf_trans = _complement_entire_holdout_split(b0_clean['transfer'], 'camp_t60332')
        b0_cf = dict(development=_flip_hidden_rows(b0_clean['development']), validation=_flip_hidden_rows(b0_clean['validation']), held=cf_held, transfer=cf_trans)
        b1_cf = dict(development=_flip_hidden_rows(b1_clean['development']), validation=_flip_hidden_rows(b1_clean['validation']), held=cf_held, transfer=cf_trans)

        camp_clean = run_campaign(cfg, task_banks_by_gen={0: b0_clean, 1: b1_clean}, **base_kw)
        camp_cf = run_campaign(cfg, task_banks_by_gen={0: b0_cf, 1: b1_cf}, **base_kw)

        self.assertEqual(camp_clean.final_policy, camp_cf.final_policy)
        self.assertEqual(camp_clean.final_library, camp_cf.final_library)
        self.assertEqual(camp_clean.lineage, camp_cf.lineage)
        rec_a = strip_timing_fields(camp_clean.record())
        rec_b = strip_timing_fields(camp_cf.record())
        for gen_a, gen_b in zip(rec_a['generations'], rec_b['generations']):
            for k in ('policy', 'dual_library', 'policy_archive', 'dev_corpus', 'lineage_entry', 'meta_search', 'library_step', 'development_obs', 'validation_obs'):
                self.assertEqual(gen_a[k], gen_b[k])
        self.assertNotEqual([r['term'] for r in camp_clean.final_held_summary['rows']], [r['term'] for r in camp_cf.final_held_summary['rows']])
        self.assertNotEqual(camp_clean.lineage_digest, camp_cf.lineage_digest)

    def test_full_vs_first_order_only_and_classical_baselines(self):
        common_hyb = dict(
            seed=60332, generations=2, bank_size=4, width=3, contract='hybrid',
            task_budget=380, transfer_budget=650, anytime_refine_budget=65,
            meta_limit=20, meta_budget=320, max_evals=6, max_conflicts=12,
            min_resolve_ratio=0.35, verify_vm=False,
        )
        base_hyb_kw = dict(
            baseline_max_nodes=8, baseline_max_gates=3,
            held_bu_budget=1_800, transfer_bu_budget=2_500,
            held_dag_budget=2_500, transfer_dag_budget=3_500,
        )
        camp_hyb_full = run_campaign(RSIConfig.for_ablation('full', **common_hyb), **base_hyb_kw)
        camp_hyb_fo = run_campaign(RSIConfig.for_ablation('first_order_only', **common_hyb), **base_hyb_kw)

        self.assertGreaterEqual(camp_hyb_full.trajectory.accepted_generations, 1)
        self.assertGreater(camp_hyb_full.final_held_summary['consistent'], camp_hyb_full.seed_held_summary['consistent'])
        self.assertGreaterEqual(camp_hyb_full.final_held_summary['solved'], camp_hyb_full.seed_held_summary['solved'])
        self.assertLess(camp_hyb_full.final_transfer_summary['overfit_count'], camp_hyb_full.holdout_baselines.transfer['classic_dnf']['overfit_count'])
        self.assertEqual(camp_hyb_fo.final_library, EMPTY_LIBRARY)
        self.assertEqual(camp_hyb_fo.trajectory.second_order_promotions, 0)
        self.assertEqual(set(camp_hyb_full.baseline_comparison['held_vs_baselines']), set(BASELINE_NAMES))

        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        w3_mux_pool = make_bank(43122, count=8, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        held_mux = w3_mux_pool[3:5]
        dev0_mux, val0_mux = w3_mux_pool[:1], w3_mux_pool[1:3]
        dev1_mux, val1_mux = w3_mux_pool[5:6], w3_mux_pool[6:8]
        nested_mux_ast = macro_mux(V('x0'), macro_mux(V('x1'), V('x2'), V('x3')), V('x0'))
        nested_tt = scalar_bool_truth(nested_mux_ast, 4)
        nested_w4 = dict(id='nested_mux_w4_camp', width=4, family='mux_routing', contract='mcsp', expected=nested_tt)
        other_w4 = [t for t in make_bank(43231, count=3, width=4, family='mux_routing', max_depth=3, contract='mcsp') if t['expected'] != nested_tt][:1]
        trans_mux = [nested_w4] + other_w4
        mux_banks_by_gen = [
            dict(development=dev0_mux, validation=val0_mux, held=held_mux, transfer=trans_mux),
            dict(development=dev1_mux, validation=val1_mux, held=held_mux, transfer=trans_mux),
        ]
        inc_obj_only = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue, hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=OCCAM_SEMANTIC_POLICY.prune, library=0, hindsight=0, meta_queue=V('cost'),
        )
        common_mux = dict(
            seed=43122, generations=2, bank_size=2, width=3, family='mux_routing', contract='mcsp',
            task_max_depth=3, task_budget=350, transfer_budget=650, anytime_refine_budget=70,
            meta_limit=96, meta_budget=450, max_evals=4, max_conflicts=8, verify_vm=True,
        )
        mux_base_kw = dict(
            initial_policy=inc_obj_only, initial_dev_corpus=mux_corpus,
            task_banks_by_gen=mux_banks_by_gen,
            baseline_max_nodes=8, baseline_max_gates=4,
            held_bu_budget=2_000, transfer_bu_budget=3_500,
            held_dag_budget=3_000, transfer_dag_budget=4_500,
        )
        camp_mux_full = run_campaign(RSIConfig.for_ablation('full', **common_mux), **mux_base_kw)
        camp_mux_fo = run_campaign(RSIConfig.for_ablation('first_order_only', **common_mux), **mux_base_kw)

        self.assertGreaterEqual(camp_mux_full.trajectory.second_order_promotions, 1)
        self.assertGreaterEqual(len(camp_mux_full.final_library.task_primitives), 1)
        self.assertEqual(len(camp_mux_fo.final_library.task_primitives), 0)
        self.assertGreater(camp_mux_full.final_transfer_summary['solved'], camp_mux_full.seed_transfer_summary['solved'])
        self.assertGreater(camp_mux_full.final_transfer_summary['solved'], camp_mux_fo.final_transfer_summary['solved'])
        self.assertGreater(camp_mux_full.final_transfer_summary['solved'], camp_mux_full.holdout_baselines.transfer['bottom_up_base']['solved'])
        self.assertGreater(camp_mux_full.baseline_comparison['vocabulary_effect']['transfer']['delta_solved'], 0)


if __name__ == '__main__':
    unittest.main()
