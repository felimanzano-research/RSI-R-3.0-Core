"""Subpoint 4.3.2.b tests: `CampaignTrajectory`, `compute_lineage_digest`, and `CampaignResult`."""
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
from meta_cegar import BundleQuotientArena
from task_families import banks, make_bank
from baselines import evaluate_holdout_baselines
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    classify_policy_delta,
)
from stitch import DualLibrary, EMPTY_LIBRARY, MetaPrimitive
from tasks import evaluate
from meta_search import MetaSearchResult
from rsi import (
    GenerationResult, LibraryStepResult, LineageEntry, RSIConfig,
    evaluate_frozen_holdouts, evolve_generation, resolve_generation_lineage,
)
from campaign import (
    CampaignResult, CampaignTrajectory, STEP_PROMOTION_KINDS,
    compute_lineage_digest, strip_timing_fields, verify_observational_block,
)


EXPECTED_19_MODULE_DAG = {
    '__init__.py': set(),
    'vm.py': {'resource_meter'},
    'core.py': {'resource_meter', 'vm'},
    'qf_lia.py': {'resource_meter', 'core'},
    'algebra.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'probe_bank.py': {'resource_meter', 'vm', 'core', 'qf_lia'},
    'meta_cegar.py': {'resource_meter', 'core', 'qf_lia', 'probe_bank'},
    'circuit.py': {'resource_meter', 'vm', 'core'},
    'task_families.py': {'core', 'circuit'},
    'baselines.py': {'core', 'circuit', 'task_families'},
    'reachability.py': {'resource_meter', 'core'},
    'search.py': {'resource_meter', 'core', 'meta_frontier'},
    'policy.py': {'vm', 'core', 'meta_cegar'},
    'stitch.py': {'resource_meter', 
        'vm', 'core', 'qf_lia', 'algebra', 'meta_cegar',
        'circuit', 'task_families', 'reachability', 'search', 'policy',
    },
    'tasks.py': {'resource_meter', 
        'core', 'circuit', 'task_families', 'reachability',
        'search', 'policy', 'stitch',
     'contextual_memory'},
    'hindsight.py': {
        'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks',
    },
    'meta_search.py': {'productivity_assay', 
        'resource_meter', 'core', 'meta_cegar', 'task_families', 'search',
        'policy', 'stitch', 'tasks', 'hindsight', 'meta_frontier', 'meta_selection',
    },
    'rsi.py': {'productivity_assay', 'resource_meter', 
        'core', 'meta_cegar', 'task_families', 'circuit',
        'policy', 'stitch', 'tasks', 'meta_search',
    },
    'campaign.py': {'productivity_assay', 'resource_meter', 
        'core', 'baselines', 'policy', 'stitch', 'tasks', 'rsi',
    },
}


def _hinge(a, b):
    return C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)


def _inflate_all_clocks(obj, delta_ns=777_777):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ('cpu_ns', 'scheduler_cpu_ns') and isinstance(v, int):
                out[k] = v + delta_ns
            else:
                out[k] = _inflate_all_clocks(v, delta_ns)
        return out
    if isinstance(obj, list):
        return [_inflate_all_clocks(x, delta_ns) for x in obj]
    if isinstance(obj, tuple):
        return tuple(_inflate_all_clocks(x, delta_ns) for x in obj)
    return obj


def _make_step_gen(
    gen_idx, cfg, inc_pol, prom_pol, init_lib, final_lib, *,
    meta_accepted, meta_kind, meta_reason, compressed_policy=False,
    reverted_task=False, admitted_meta=(), dev_sum, val_sum,
    held_sum, trans_sum, bank_ids, arena=None,
):
    delta = classify_policy_delta(
        prom_pol if not compressed_policy else init_lib.bind_policy(inc_pol if not meta_accepted else prom_pol, compress=False),
        inc_pol, arena=arena,
    )
    mid_pol = inc_pol if not meta_accepted else prom_pol
    meta_res = MetaSearchResult(
        incumbent=inc_pol, promoted=mid_pol, accepted=meta_accepted,
        promotion_kind=meta_kind, promotion_reason=meta_reason, delta=delta,
        incumbent_dev=dev_sum, incumbent_val=val_sum, promoted_dev=dev_sum, promoted_val=val_sum,
        raw_conflicts=(), curated_conflicts=(),
        conflict_stats=dict(total_tasks=len(dev_sum['rows']), retained=0),
        curation_report=dict(total_input=0, selected_count=0, decisions=[]),
        hindsight_filter_stats=dict(total_conflicts=0, evaluations=0),
        search_stats=dict(expanded=4, pops=4, scheduler_cpu_ns=123, cpu_ns=456, status='exhausted'),
        cegar_stats=None, evaluated_candidates=(), cpu_ns=900,
    )
    lib_res = LibraryStepResult(
        policy=prom_pol, dual_library=final_lib, policy_archive=(prom_pol,), dev_corpus=(),
        admitted_task=(), admitted_meta=tuple(admitted_meta),
        proposed_task=('abs_0',) if reverted_task else (), reverted_task=reverted_task,
        compressed_policy=compressed_policy, guard_passed=not reverted_task,
        guard_reason='val_occam_gate_bloat' if reverted_task else 'no_new_primitives',
        validation_summary=val_sum, validation_comparison=None,
        stitch_telemetry=dict(added_task=[], added_meta=list(admitted_meta), vm_library_calls=0),
        cpu_ns=450,
    )
    lin = resolve_generation_lineage(gen_idx, inc_pol, meta_res, lib_res, arena=arena)
    return GenerationResult(
        generation=gen_idx, config=cfg, incumbent_policy=inc_pol, policy=prom_pol,
        initial_library=init_lib, dual_library=final_lib, policy_archive=(prom_pol,),
        dev_corpus=(), lineage_entry=lin, meta_search=meta_res, library_step=lib_res,
        development_summary=dev_sum, validation_summary=val_sum,
        held_summary=held_sum, transfer_summary=trans_sum, bank_ids=bank_ids, cpu_ns=1500,
    )


class Step4Subpoint3Part2bTrajectoryDigestTests(unittest.TestCase):
    def test_portability_and_acyclic_19_module_dag_with_rsi_isolation(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertTrue(set(EXPECTED_19_MODULE_DAG).issubset(set(pkg_files)))
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = ('t08_', 's08_', 'bundle09', 'bundle10', 'policy08', 'tasks08', 'rsi08', 'rsi10')
        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}
        deps_by_file = {}
        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            if stem != 'cli':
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
            deps_by_file[fname] = deps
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
        self.assertIn('rsi', deps_by_file['campaign.py'])
        self.assertIn('baselines', deps_by_file['campaign.py'])
        for synth_mod in ('reachability.py', 'search.py', 'policy.py', 'stitch.py', 'tasks.py', 'hindsight.py', 'meta_search.py', 'rsi.py'):
            self.assertNotIn('baselines', deps_by_file[synth_mod])
            self.assertNotIn('campaign', deps_by_file[synth_mod])

    def test_campaign_trajectory_all_five_promotion_kinds_and_holdout_deltas(self):
        cfg = RSIConfig(seed=43220, generations=5, bank_size=2, width=3, contract='hybrid', verify_vm=False)
        b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        held_b, trans_b = b0['held'], b0['transfer']
        seed_lin = LineageEntry.root_for_policy(ANCESTOR, dual_library=EMPTY_LIBRARY)
        seed_held, seed_trans = evaluate_frozen_holdouts(ANCESTOR, EMPTY_LIBRARY, cfg=cfg, held_bank=held_b, transfer_bank=trans_b)
        dev_occ = evaluate(OCCAM_SEMANTIC_POLICY, b0['development'], budget=320, anytime_refine_budget=60, verify_vm=False)
        val_occ = evaluate(OCCAM_SEMANTIC_POLICY, b0['validation'], budget=320, anytime_refine_budget=60, verify_vm=False)
        held_occ, trans_occ = evaluate_frozen_holdouts(OCCAM_SEMANTIC_POLICY, EMPTY_LIBRARY, cfg=cfg, held_bank=held_b, transfer_bank=trans_b)
        bids = [
            dict(
                development=[t['id'] for t in banks(cfg.seed, g, 2, 3, contract='hybrid')['development']],
                validation=[t['id'] for t in banks(cfg.seed, g, 2, 3, contract='hybrid')['validation']],
                held=[t['id'] for t in held_b],
                transfer=[t['id'] for t in trans_b],
            )
            for g in range(5)
        ]
        p0 = Policy(OCCAM_SEMANTIC_POLICY.queue, OCCAM_SEMANTIC_POLICY.hole, V('refuted'), 0, 0, V('cost'))
        g0 = _make_step_gen(0, cfg, ANCESTOR, p0, EMPTY_LIBRARY, EMPTY_LIBRARY, meta_accepted=True, meta_kind='object_only', meta_reason='val_accepted:coverage_gain', dev_sum=dev_occ, val_sum=val_occ, held_sum=held_occ, trans_sum=trans_occ, bank_ids=bids[0])
        p1 = Policy(p0.queue, p0.hole, p0.prune, MDL_REFERENCE_POLICY.library, _hinge(V('gain'), V('refuted')), V('cost'))
        g1 = _make_step_gen(1, cfg, p0, p1, EMPTY_LIBRARY, EMPTY_LIBRARY, meta_accepted=True, meta_kind='meta_only', meta_reason='second_order_gain:library,hindsight', dev_sum=dev_occ, val_sum=val_occ, held_sum=held_occ, trans_sum=trans_occ, bank_ids=bids[1])
        lib_m = DualLibrary(meta_primitives=(MetaPrimitive('mabs_0', ('a', 'b'), _hinge(V('a'), V('b')), 2, uses=3),), max_task=cfg.max_task_primitives, max_meta=cfg.max_meta_primitives)
        p2 = lib_m.bind_policy(p1, compress=True)
        g2 = _make_step_gen(2, cfg, p1, p2, EMPTY_LIBRARY, lib_m, meta_accepted=False, meta_kind='none', meta_reason='no_improving_candidate', compressed_policy=True, reverted_task=True, admitted_meta=('mabs_0',), dev_sum=dev_occ, val_sum=val_occ, held_sum=held_occ, trans_sum=trans_occ, bank_ids=bids[2], arena=BundleQuotientArena(extra_ops=lib_m.meta_extra_ops))
        p3 = Policy(p2.queue, 0, p2.prune, p2.library, p2.hindsight, C('p_sub', V('cost'), V('gain')), extra_ops=lib_m.meta_extra_ops)
        g3 = _make_step_gen(3, cfg, p2, p3, lib_m, lib_m, meta_accepted=True, meta_kind='joint', meta_reason='val_accepted:effort_gain', dev_sum=dev_occ, val_sum=val_occ, held_sum=held_occ, trans_sum=trans_occ, bank_ids=bids[3], arena=BundleQuotientArena(extra_ops=lib_m.meta_extra_ops))
        g4 = _make_step_gen(4, cfg, p3, p3, lib_m, lib_m, meta_accepted=False, meta_kind='none', meta_reason='no_improving_candidate', dev_sum=dev_occ, val_sum=val_occ, held_sum=held_occ, trans_sum=trans_occ, bank_ids=bids[4], arena=BundleQuotientArena(extra_ops=lib_m.meta_extra_ops))

        traj = CampaignTrajectory.from_generations(config=cfg, seed_lineage=seed_lin, generations=(g0, g1, g2, g3, g4), seed_held_summary=seed_held, seed_transfer_summary=seed_trans)
        self.assertEqual(traj.generations_index, (-1, 0, 1, 2, 3, 4))
        self.assertEqual(traj.promotion_counts, {k: 1 for k in STEP_PROMOTION_KINDS})
        self.assertEqual(traj.accepted_generations, 4)
        self.assertEqual(traj.rejected_generations, 1)
        self.assertEqual(traj.first_order_promotions, 2)
        self.assertEqual(traj.meta_slot_promotions, 2)
        self.assertEqual(traj.library_compression_promotions, 1)
        self.assertEqual(traj.second_order_promotions, 3)
        self.assertEqual(traj.reverted_library_steps, 1)
        traj_json = json.loads(json.dumps(traj.record()))
        self.assertEqual(CampaignTrajectory.from_record(traj_json), traj)

        bad_counts = copy.deepcopy(traj_json)
        bad_counts['promotion_counts']['object_only'] = 9
        with self.assertRaisesRegex(ValueError, 'promotion_counts'):
            CampaignTrajectory.from_record(bad_counts)

        bad_delta = copy.deepcopy(traj_json)
        bad_delta['held_delta']['delta_solved'] += 5
        with self.assertRaisesRegex(ValueError, 'held_delta'):
            CampaignTrajectory.from_record(bad_delta)

    def test_lineage_digest_clock_invariance_json_roundtrip_and_sensitivity(self):
        cfg = RSIConfig(seed=60332, generations=2, bank_size=3, width=3, contract='hybrid', task_budget=300, transfer_budget=450, anytime_refine_budget=55, meta_limit=14, meta_budget=220, max_evals=4, max_conflicts=10, min_resolve_ratio=0.35, verify_vm=False)
        b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        seed_lin = LineageEntry.root_for_policy(ANCESTOR, dual_library=EMPTY_LIBRARY)
        seed_held, seed_trans = evaluate_frozen_holdouts(ANCESTOR, EMPTY_LIBRARY, cfg=cfg, held_bank=b0['held'], transfer_bank=b0['transfer'])
        g0 = evolve_generation(0, ANCESTOR, config=cfg, task_banks=b0, evaluate_holdout=True)
        g1 = evolve_generation(1, g0.policy, config=cfg, dual_library=g0.dual_library, policy_archive=g0.policy_archive, dev_corpus=g0.dev_corpus, evaluate_holdout=True)
        any_trace_nodes = next(iter(g0.development_summary['traces'].values()))['nodes']
        self.assertGreaterEqual(len(any_trace_nodes), 11)
        suite = evaluate_holdout_baselines(b0['held'], b0['transfer'], dual_library=g1.dual_library, max_depth=3, max_nodes=7, max_gates=3, held_bu_budget=1_000, transfer_bu_budget=1_500, held_dag_budget=1_500, transfer_dag_budget=2_000, verify_vm=False)
        camp = CampaignResult(config=cfg, initial_policy=ANCESTOR, final_policy=g1.policy, initial_library=EMPTY_LIBRARY, final_library=g1.dual_library, final_archive=g1.policy_archive, final_dev_corpus=g1.dev_corpus, lineage=(seed_lin, g0.lineage_entry, g1.lineage_entry), generations=(g0, g1), seed_held_summary=seed_held, seed_transfer_summary=seed_trans, holdout_baselines=suite, cpu_ns=123_456)
        d_mem = camp.lineage_digest
        d_kw = compute_lineage_digest(config=cfg, initial_policy=ANCESTOR, initial_library=EMPTY_LIBRARY, final_policy=g1.policy, final_library=g1.dual_library, lineage=(seed_lin, g0.lineage_entry, g1.lineage_entry), seed_held_summary=seed_held, seed_transfer_summary=seed_trans, generations=(g0, g1), holdout_baselines=suite)
        rec_json = json.loads(json.dumps(camp.record()))
        d_json = compute_lineage_digest(rec_json)
        inflated_json = _inflate_all_clocks(rec_json, delta_ns=9_876_543)
        d_inflated = compute_lineage_digest(inflated_json)
        self.assertEqual(d_mem, d_kw)
        self.assertEqual(d_mem, d_json)
        self.assertEqual(d_mem, d_inflated)
        reloaded = CampaignResult.from_record(inflated_json)
        self.assertEqual(reloaded.lineage_digest, d_mem)
        self.assertEqual(strip_timing_fields(reloaded.record()), strip_timing_fields(camp.record()))
        mut_seed = copy.deepcopy(rec_json)
        mut_seed['config']['seed'] += 1
        self.assertNotEqual(compute_lineage_digest(mut_seed), d_mem)

    def test_campaign_result_observational_hygiene_bank_constancy_and_tamper_guards(self):
        cfg = RSIConfig(seed=43229, generations=1, bank_size=2, width=3, contract='hybrid', task_budget=200, transfer_budget=300, anytime_refine_budget=40, meta_limit=6, meta_budget=90, max_evals=2, verify_vm=False)
        seed_lin = LineageEntry.root_for_policy(ANCESTOR, dual_library=EMPTY_LIBRARY)
        g0_obs = evolve_generation(0, ANCESTOR, config=cfg, evaluate_holdout=False)
        camp_obs = CampaignResult(config=cfg, initial_policy=ANCESTOR, final_policy=g0_obs.policy, initial_library=EMPTY_LIBRARY, final_library=g0_obs.dual_library, final_archive=g0_obs.policy_archive, final_dev_corpus=g0_obs.dev_corpus, lineage=(seed_lin, g0_obs.lineage_entry), generations=(g0_obs,))
        bad_dev = copy.deepcopy(g0_obs.development_summary)
        bad_val = copy.deepcopy(g0_obs.validation_summary)
        bad_dev['solved'] = 99
        bad_val['overfit_count'] = 99
        for r in bad_dev['rows'] + bad_val['rows']:
            r['solved'] = not r['solved']
        g0_corrupt = GenerationResult(generation=0, config=cfg, incumbent_policy=g0_obs.incumbent_policy, policy=g0_obs.policy, initial_library=g0_obs.initial_library, dual_library=g0_obs.dual_library, policy_archive=g0_obs.policy_archive, dev_corpus=g0_obs.dev_corpus, lineage_entry=g0_obs.lineage_entry, meta_search=g0_obs.meta_search, library_step=g0_obs.library_step, development_summary=bad_dev, validation_summary=bad_val, bank_ids=g0_obs.bank_ids, cpu_ns=g0_obs.cpu_ns)
        camp_corrupt = CampaignResult(config=cfg, initial_policy=ANCESTOR, final_policy=g0_obs.policy, initial_library=EMPTY_LIBRARY, final_library=g0_obs.dual_library, final_archive=g0_obs.policy_archive, final_dev_corpus=g0_obs.dev_corpus, lineage=(seed_lin, g0_obs.lineage_entry), generations=(g0_corrupt,))
        self.assertEqual(camp_corrupt.lineage_digest, camp_obs.lineage_digest)

        b0 = banks(cfg.seed, 0, cfg.bank_size, cfg.width, max_depth=3, contract='hybrid')
        seed_held, seed_trans = evaluate_frozen_holdouts(ANCESTOR, EMPTY_LIBRARY, cfg=cfg, held_bank=b0['held'], transfer_bank=b0['transfer'])
        g0_full = evolve_generation(0, ANCESTOR, config=cfg, task_banks=b0, evaluate_holdout=True)
        camp_full = CampaignResult(config=cfg, initial_policy=ANCESTOR, final_policy=g0_full.policy, initial_library=EMPTY_LIBRARY, final_library=g0_full.dual_library, final_archive=g0_full.policy_archive, final_dev_corpus=g0_full.dev_corpus, lineage=(seed_lin, g0_full.lineage_entry), generations=(g0_full,), seed_held_summary=seed_held, seed_transfer_summary=seed_trans)
        full_json = json.loads(json.dumps(camp_full.record()))
        forged_digest = copy.deepcopy(full_json)
        forged_digest['lineage_digest'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Tampered or mismatched lineage_digest'):
            CampaignResult.from_record(forged_digest)
        drifted_held = copy.deepcopy(full_json)
        drifted_held['seed_held']['rows'][0]['id'] = 'different_held_task_id'
        drifted_held['lineage_digest'] = compute_lineage_digest(drifted_held)
        with self.assertRaisesRegex(ValueError, 'Non-constant held bank_ids'):
            CampaignResult.from_record(drifted_held)
        leaked_obs = copy.deepcopy(full_json)
        leaked_obs['generations'][0]['development_obs']['solved'] = 1
        with self.assertRaisesRegex(ValueError, 'Hidden ground-truth key'):
            CampaignResult.from_record(leaked_obs)
        with self.assertRaisesRegex(ValueError, 'Hidden ground-truth key'):
            verify_observational_block({'overfit_count': 0, 'rows': []})


if __name__ == '__main__':
    unittest.main()
