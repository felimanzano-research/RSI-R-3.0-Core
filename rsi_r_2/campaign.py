"""Multi-generation RSI-R-2.0 campaign trajectory, digest, runner, and tamper-evident auditors (Subpoints 4.3.2.b-c & 4.3.3.a-b).

Sits at the top of the 19-module core DAG, bridging `rsi.py` and `baselines.py` while keeping
all 8 synthesizer/meta-learner modules (`reachability` .. `rsi`) 100% isolated from `baselines`:
  1. `CampaignTrajectory`: penalty-free orthogonal time series across `g = -1 .. G - 1`,
     net seed-to-final deltas on `held` (w) and `transfer` (w+1), and exact 1st- vs 2nd-order
     promotion accounting (`object_only`, `meta_only`, `joint`, `library_compressed`, `none`).
  2. `compute_lineage_digest`: canonical SHA-256 fingerprint invariant to `cpu_ns`,
     `scheduler_cpu_ns`, and `json.loads(json.dumps(...))` round-tripping.
  3. `CampaignResult`: immutable campaign artifact enforcing `verify_lineage_chain`,
     `held`/`transfer` `bank_ids` constancy, 4-way split disjointness, `HoldoutBaselineSuite`
     alignment, and strict zero-leakage observational hygiene.
  4. `run_campaign`: executes read-only `g = -1` holdout reference, chains `evolve_generation`
     for `g = 0 .. G - 1` propagating ONLY frozen `(policy, dual_library, policy_archive,
     dev_corpus)`, runs aligned `evaluate_holdout_baselines`, and seals `lineage_digest`.
  5. `audit_generation` & `audit_campaign`: end-to-end tamper-evident JSON auditors
     reconstructing deterministic splits by `(seed, g)` and verifying every trace,
     CEGAR delta, Stitch guard, algebraic law, holdout evaluation, baseline suite,
     trajectory delta, and SHA-256 `lineage_digest`.
"""
import copy
from dataclasses import dataclass
import hashlib
import json
import time
from contextlib import nullcontext
from resource_meter import Ledger, scope

from core import ast_nodes, is_ground_term, tuples
from meta_cegar import BundleQuotientArena
from circuit import CircuitDAG, verify_task_mask_hygiene
from baselines import (
    HoldoutBaselineSuite, audit_holdout_baselines, evaluate_holdout_baselines,
)
from policy import (
    ANCESTOR, BUNDLE_ARITY, Policy,
    are_policies_equivalent, classify_policy_delta, universal_signature,
)
from stitch import DualLibrary, EMPTY_LIBRARY, audit_dual_library
from tasks import (
    audit_evaluation, audit_observational_summary, observational_projection, bridge_comparison,
)
from meta_search import audit_meta_search
from productivity_assay import audit_real_v1_assay
from rsi import (
    GenerationResult, LineageEntry, RSIConfig,
    _resolve_holdout_banks, _resolve_learning_banks, make_val_bridge,
    check_library_val_guard, evaluate_frozen_holdouts, evolve_generation,
    update_dev_corpus, update_policy_archive, verify_lineage_chain, provision_real_v1_banks, bind_meta_stitch_policy,
)

STEP_PROMOTION_KINDS = (
    'object_only',
    'meta_only',
    'joint',
    'library_compressed',
    'none',
)

TIMING_KEYS = frozenset(('cpu_ns', 'scheduler_cpu_ns'))

_HIDDEN_TRUTH_SUMMARY_KEYS = frozenset((
    'solved',
    'unsolved',
    'overfit_count',
    'solved_rate',
    'solved_dag_gates',
    'solved_dag_nodes',
    'solved_shared_gates',
    'solved_tree_gates',
    'solved_tree_nodes',
    'solved_compressed_nodes',
    'mean_dag_gates_solved',
    'mean_dag_nodes_solved',
    'mean_tree_nodes_solved',
    'solved_expansions',
))

_CAMPAIGN_CONFIG_INVARIANTS = (
    'seed',
    'width',
    'bank_size',
    'family',
    'contract',
    'ablation_name',
    'use_cegar',
    'use_stitch',
    'use_hindsight',
    'use_occam_gate',
    'allow_meta_queue',
    'allow_second_order',
    'meta_frontier',
    'meta_selection', 'gate_mode', 'use_val_bridge', 'stitch_guard_mode', 'transactional', 'escape_mode',
    'second_order_mode','freeze_meta','meta_stitch_mode','preserve_policy_occurrences','meta_mutation_depth',
)

_TRAJECTORY_POINT_KEYS = (
    'generation',
    'ablation_name',
    'policy_id',
    'parent_id',
    'accepted',
    'promotion_kind',
    'promotion_reason',
    'changed_slots',
    'policy_nodes',
    'num_task_primitives',
    'num_meta_primitives',
    'archive_size',
    'dev_corpus_size',
    'dev_consistent',
    'dev_total',
    'dev_consistent_dag_gates',
    'dev_consistent_compressed_nodes',
    'dev_expansions',
    'val_consistent',
    'val_total',
    'val_consistent_dag_gates',
    'val_consistent_compressed_nodes',
    'val_expansions',
    'holdout_evaluated',
    'held_solved',
    'held_consistent',
    'held_overfit_count',
    'held_solved_dag_gates',
    'held_solved_compressed_nodes',
    'held_mean_dag_gates_solved',
    'held_expansions',
    'transfer_solved',
    'transfer_consistent',
    'transfer_overfit_count',
    'transfer_solved_dag_gates',
    'transfer_solved_compressed_nodes',
    'transfer_mean_dag_gates_solved',
    'transfer_expansions',
)


def _strict_int(val, name):
    if type(val) is bool or not isinstance(val, int):
        raise ValueError(f'{name} must be a strict int, got {val!r}')
    return int(val)


def _strict_bool(val, name):
    if type(val) is not bool:
        raise ValueError(f'{name} must be a bool, got {val!r}')
    return val


def _clean_holdout_summary(summary):
    """Normalize a read-only holdout (`held` or `transfer`) summary without trace payloads."""
    if not isinstance(summary, dict):
        raise ValueError('Holdout summary must be a dict')
    clean = {k: v for k, v in summary.items() if k != 'traces'}
    rows = []
    for r in summary.get('rows', ()):
        rc = dict(r)
        if rc.get('term') is not None:
            rc['term'] = tuples(rc['term'])
        if 'stats' in rc and isinstance(rc['stats'], dict):
            rc['stats'] = dict(rc['stats'])
        rows.append(rc)
    clean['rows'] = rows
    if 'library_task_primitives' in clean:
        clean['library_task_primitives'] = [str(x) for x in clean['library_task_primitives']]
    if 'library_meta_primitives' in clean:
        clean['library_meta_primitives'] = [str(x) for x in clean['library_meta_primitives']]
    return clean


def verify_observational_block(obs_block, block_name='obs_summary'):
    """Ensure an observational summary block contains ZERO ex-post hidden-row truth fields."""
    if not isinstance(obs_block, dict):
        raise ValueError(f'{block_name} must be a dict')
    for forbidden in _HIDDEN_TRUTH_SUMMARY_KEYS:
        if forbidden in obs_block:
            raise ValueError(
                f'Hidden ground-truth key {forbidden!r} leaked into observational {block_name}'
            )
    rows = obs_block.get('rows')
    if not isinstance(rows, (list, tuple)):
        raise ValueError(f'{block_name} missing valid rows sequence')
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f'{block_name}.rows[{idx}] must be a dict')
        if 'solved' in row:
            raise ValueError(
                f'Hidden row solved flag leaked into {block_name}.rows[{idx}]'
            )


def verify_generation_record_hygiene(gen_rec, gen_idx=None):
    """Verify strict observational hygiene across all blocks of a serialized generation record."""
    prefix = f'generations[{gen_idx}]' if gen_idx is not None else 'generation_record'
    if not isinstance(gen_rec, dict):
        raise ValueError(f'{prefix} must be a dict')
    for raw_key in ('development_summary', 'validation_summary'):
        if raw_key in gen_rec:
            raise ValueError(f'Unprojected {raw_key!r} leaked into {prefix}')

    verify_observational_block(gen_rec.get('development_obs'), f'{prefix}.development_obs')
    verify_observational_block(gen_rec.get('validation_obs'), f'{prefix}.validation_obs')

    lib_step = gen_rec.get('library_step')
    if not isinstance(lib_step, dict):
        raise ValueError(f'{prefix}.library_step must be a dict')
    if lib_step.get('validation_obs') is not None:
        verify_observational_block(
            lib_step['validation_obs'], f'{prefix}.library_step.validation_obs'
        )

    m_search = gen_rec.get('meta_search')
    if not isinstance(m_search, dict):
        raise ValueError(f'{prefix}.meta_search must be a dict')
    for m_key in ('incumbent_dev_obs', 'incumbent_val_obs', 'promoted_dev_obs', 'promoted_val_obs'):
        verify_observational_block(m_search.get(m_key), f'{prefix}.meta_search.{m_key}')
    for c_idx, entry in enumerate(m_search.get('evaluated_candidates', ())):
        if not isinstance(entry, dict):
            raise ValueError(f'{prefix}.meta_search.evaluated_candidates[{c_idx}] must be a dict')
        if entry.get('cand_dev_obs') is not None:
            verify_observational_block(
                entry['cand_dev_obs'],
                f'{prefix}.meta_search.evaluated_candidates[{c_idx}].cand_dev_obs',
            )
        if entry.get('cand_val_obs') is not None:
            verify_observational_block(
                entry['cand_val_obs'],
                f'{prefix}.meta_search.evaluated_candidates[{c_idx}].cand_val_obs',
            )

    metrics = gen_rec.get('metrics')
    if isinstance(metrics, dict):
        for bad_m in ('dev_solved', 'val_solved', 'dev_overfit_count', 'val_overfit_count'):
            if bad_m in metrics:
                raise ValueError(f'Hidden truth metric {bad_m!r} leaked into {prefix}.metrics')

    for h_key in ('held', 'transfer'):
        h_block = gen_rec.get(h_key)
        if h_block is not None:
            if not isinstance(h_block, dict):
                raise ValueError(f'{prefix}.{h_key} must be a dict or None')
            if 'traces' in h_block:
                raise ValueError(f'Holdout {prefix}.{h_key} must not retain search traces')


def paired_holdout_delta(cand_summary, ref_summary):
    """Compute penalty-free orthogonal out-of-sample delta between `cand_summary` and `ref_summary`."""
    if not isinstance(cand_summary, dict) or not isinstance(ref_summary, dict):
        raise ValueError('paired_holdout_delta requires dict summaries')
    cand_rows = cand_summary.get('rows', ())
    ref_rows = ref_summary.get('rows', ())
    if len(cand_rows) != len(ref_rows) or not cand_rows:
        raise ValueError('paired_holdout_delta requires non-empty summaries of equal bank size')
    ref_by_id = {str(r['id']): r for r in ref_rows}
    if len(ref_by_id) != len(ref_rows):
        raise ValueError('Duplicate task IDs in reference holdout summary')

    common_solved = []
    c_gates = r_gates = c_comp = r_comp = 0
    seen_cand = set()
    for rc in cand_rows:
        tid = str(rc['id'])
        if tid in seen_cand or tid not in ref_by_id:
            raise ValueError(f'Mismatched or duplicate task ID {tid!r} in paired_holdout_delta')
        seen_cand.add(tid)
        rr = ref_by_id[tid]
        if bool(rc['solved']) and bool(rr['solved']):
            common_solved.append(tid)
            c_gates += int(rc['dag_gates'])
            r_gates += int(rr['dag_gates'])
            c_comp += int(rc['compressed_nodes'])
            r_comp += int(rr['compressed_nodes'])

    return dict(
        cand_solved=int(cand_summary['solved']),
        ref_solved=int(ref_summary['solved']),
        delta_solved=int(cand_summary['solved']) - int(ref_summary['solved']),
        cand_consistent=int(cand_summary['consistent']),
        ref_consistent=int(ref_summary['consistent']),
        delta_consistent=int(cand_summary['consistent']) - int(ref_summary['consistent']),
        cand_overfit=int(cand_summary['overfit_count']),
        ref_overfit=int(ref_summary['overfit_count']),
        delta_overfit=int(cand_summary['overfit_count']) - int(ref_summary['overfit_count']),
        common_solved_count=len(common_solved),
        common_cand_dag_gates=c_gates,
        common_ref_dag_gates=r_gates,
        delta_common_solved_dag_gates=c_gates - r_gates,
        common_cand_compressed_nodes=c_comp,
        common_ref_compressed_nodes=r_comp,
        delta_common_solved_compressed_nodes=c_comp - r_comp,
        cand_expansions=int(cand_summary['total_expansions']),
        ref_expansions=int(ref_summary['total_expansions']),
        delta_expansions=int(cand_summary['total_expansions']) - int(ref_summary['total_expansions']),
    )


def _seed_trajectory_point(config, seed_lineage, seed_held_summary=None, seed_transfer_summary=None):
    if (seed_held_summary is None) != (seed_transfer_summary is None):
        raise ValueError('seed_held_summary and seed_transfer_summary must both be dicts or both be None')
    holdout_eval = seed_held_summary is not None
    return dict(
        generation=-1,
        ablation_name=config.ablation_name,
        policy_id=seed_lineage.policy_id,
        parent_id=None,
        accepted=True,
        promotion_kind='seed',
        promotion_reason=seed_lineage.promotion_reason,
        changed_slots=[],
        policy_nodes=seed_lineage.policy_nodes,
        num_task_primitives=len(seed_lineage.task_primitives),
        num_meta_primitives=len(seed_lineage.meta_primitives),
        archive_size=1,
        dev_corpus_size=0,
        dev_consistent=None,
        dev_total=None,
        dev_consistent_dag_gates=None,
        dev_consistent_compressed_nodes=None,
        dev_expansions=None,
        val_consistent=None,
        val_total=None,
        val_consistent_dag_gates=None,
        val_consistent_compressed_nodes=None,
        val_expansions=None,
        holdout_evaluated=holdout_eval,
        held_solved=None if not holdout_eval else int(seed_held_summary['solved']),
        held_consistent=None if not holdout_eval else int(seed_held_summary['consistent']),
        held_overfit_count=None if not holdout_eval else int(seed_held_summary['overfit_count']),
        held_solved_dag_gates=None if not holdout_eval else int(seed_held_summary['solved_dag_gates']),
        held_solved_compressed_nodes=None if not holdout_eval else int(seed_held_summary['solved_compressed_nodes']),
        held_mean_dag_gates_solved=None if not holdout_eval else seed_held_summary['mean_dag_gates_solved'],
        held_expansions=None if not holdout_eval else int(seed_held_summary['total_expansions']),
        transfer_solved=None if not holdout_eval else int(seed_transfer_summary['solved']),
        transfer_consistent=None if not holdout_eval else int(seed_transfer_summary['consistent']),
        transfer_overfit_count=None if not holdout_eval else int(seed_transfer_summary['overfit_count']),
        transfer_solved_dag_gates=None if not holdout_eval else int(seed_transfer_summary['solved_dag_gates']),
        transfer_solved_compressed_nodes=None if not holdout_eval else int(seed_transfer_summary['solved_compressed_nodes']),
        transfer_mean_dag_gates_solved=None if not holdout_eval else seed_transfer_summary['mean_dag_gates_solved'],
        transfer_expansions=None if not holdout_eval else int(seed_transfer_summary['total_expansions']),
    )


def _extract_generation_view(gen_item, expected_gen=None):
    """Extract a validated, uniform view from either `GenerationResult` or its JSON `dict` record."""
    if isinstance(gen_item, GenerationResult):
        gen_idx = gen_item.generation
        if expected_gen is not None and gen_idx != expected_gen:
            raise ValueError(f'Expected generation {expected_gen}, got {gen_idx}')
        dev_obs = observational_projection(gen_item.development_summary)
        val_obs = observational_projection(gen_item.validation_summary)
        held_sum = None if gen_item.held_summary is None else _clean_holdout_summary(gen_item.held_summary)
        trans_sum = None if gen_item.transfer_summary is None else _clean_holdout_summary(gen_item.transfer_summary)
        base_metrics = gen_item.summary_metrics()
        holdout_eval = gen_item.holdout_evaluated
        point = dict(
            base_metrics,
            held_expansions=None if not holdout_eval else int(held_sum['total_expansions']),
            transfer_expansions=None if not holdout_eval else int(trans_sum['total_expansions']),
        )
        return dict(
            generation=gen_idx,
            config=gen_item.config,
            incumbent_policy=gen_item.incumbent_policy,
            policy=gen_item.policy,
            initial_library=gen_item.initial_library,
            dual_library=gen_item.dual_library,
            policy_archive=gen_item.policy_archive,
            dev_corpus=gen_item.dev_corpus,
            lineage_entry=gen_item.lineage_entry,
            reverted_task=bool(gen_item.library_step.reverted_task),
            development_obs=dev_obs,
            validation_obs=val_obs,
            held_summary=held_sum,
            transfer_summary=trans_sum,
            bank_ids={k: tuple(v) for k, v in gen_item.bank_ids.items()},
            point=point,
            record=gen_item.record(),
        )

    if not isinstance(gen_item, dict):
        raise ValueError(f'Expected GenerationResult or dict, got {type(gen_item)!r}')

    gen_idx = _strict_int(gen_item.get('generation'), 'generation')
    if gen_idx < 0:
        raise ValueError(f'generation must be >= 0, got {gen_idx}')
    if expected_gen is not None and gen_idx != expected_gen:
        raise ValueError(f'Expected generation {expected_gen}, got {gen_idx}')

    verify_generation_record_hygiene(gen_item, gen_idx=gen_idx)

    cfg = RSIConfig.from_record(gen_item['config'])
    init_lib = DualLibrary.from_record(gen_item['initial_library'])
    dual_lib = DualLibrary.from_record(gen_item['dual_library'])
    inc_pol = Policy.from_record(
        gen_item['incumbent_policy'], fallback_extra_ops=init_lib.meta_extra_ops
    )
    pol = Policy.from_record(
        gen_item['policy'], fallback_extra_ops=dual_lib.meta_extra_ops
    )
    arch = tuple(
        Policy.from_record(p_rec, fallback_extra_ops=dual_lib.meta_extra_ops)
        for p_rec in gen_item.get('policy_archive', ())
    )
    if not arch or arch[0] != pol:
        raise ValueError(f'generations[{gen_idx}].policy_archive must be non-empty with active policy at index 0')

    corp = tuple(tuples(t) for t in gen_item.get('dev_corpus', ()))
    lin = LineageEntry.from_record(gen_item['lineage_entry'])
    if lin.generation != gen_idx:
        raise ValueError(f'generations[{gen_idx}].lineage_entry.generation mismatch')
    if lin.policy_id != pol.key or lin.parent_id != inc_pol.key:
        raise ValueError(f'generations[{gen_idx}].lineage_entry policy/parent key mismatch')

    lib_step = gen_item['library_step']
    lib_step_pol = Policy.from_record(
        lib_step['policy'], fallback_extra_ops=dual_lib.meta_extra_ops
    )
    lib_step_lib = DualLibrary.from_record(lib_step['library'])
    if lib_step_pol != pol or lib_step_lib != dual_lib:
        raise ValueError(f'generations[{gen_idx}].library_step policy/library disagrees with generation state')
    reverted_task = _strict_bool(lib_step.get('reverted_task', False), 'reverted_task')

    raw_held = gen_item.get('held')
    raw_trans = gen_item.get('transfer')
    if (raw_held is None) != (raw_trans is None):
        raise ValueError(f'generations[{gen_idx}] held and transfer must both be dicts or both be None')
    held_sum = None if raw_held is None else _clean_holdout_summary(raw_held)
    trans_sum = None if raw_trans is None else _clean_holdout_summary(raw_trans)
    holdout_eval = held_sum is not None

    bank_ids = {}
    for split_name, ids in dict(gen_item.get('bank_ids', {})).items():
        id_tup = tuple(str(x) for x in ids)
        if len(set(id_tup)) != len(id_tup):
            raise ValueError(f'Duplicate task ID in generations[{gen_idx}].bank_ids[{split_name!r}]')
        bank_ids[str(split_name)] = id_tup

    dev_obs = gen_item['development_obs']
    val_obs = gen_item['validation_obs']
    expected_metrics = dict(
        generation=gen_idx,
        ablation_name=cfg.ablation_name,
        policy_id=pol.key,
        parent_id=inc_pol.key,
        accepted=lin.accepted,
        promotion_kind=lin.promotion_kind,
        promotion_reason=lin.promotion_reason,
        changed_slots=list(lin.changed_slots),
        policy_nodes=ast_nodes(pol.body),
        num_task_primitives=len(dual_lib.task_primitives),
        num_meta_primitives=len(dual_lib.meta_primitives),
        archive_size=len(arch),
        dev_corpus_size=len(corp),
        dev_consistent=int(dev_obs['consistent']),
        dev_total=int(dev_obs['total']),
        dev_consistent_dag_gates=int(dev_obs['consistent_dag_gates']),
        dev_consistent_compressed_nodes=int(dev_obs['consistent_compressed_nodes']),
        dev_expansions=int(dev_obs['total_expansions']),
        val_consistent=int(val_obs['consistent']),
        val_total=int(val_obs['total']),
        val_consistent_dag_gates=int(val_obs['consistent_dag_gates']),
        val_consistent_compressed_nodes=int(val_obs['consistent_compressed_nodes']),
        val_expansions=int(val_obs['total_expansions']),
        holdout_evaluated=holdout_eval,
        held_solved=None if not holdout_eval else int(held_sum['solved']),
        held_consistent=None if not holdout_eval else int(held_sum['consistent']),
        held_overfit_count=None if not holdout_eval else int(held_sum['overfit_count']),
        held_solved_dag_gates=None if not holdout_eval else int(held_sum['solved_dag_gates']),
        held_solved_compressed_nodes=None if not holdout_eval else int(held_sum['solved_compressed_nodes']),
        held_mean_dag_gates_solved=None if not holdout_eval else held_sum['mean_dag_gates_solved'],
        transfer_solved=None if not holdout_eval else int(trans_sum['solved']),
        transfer_consistent=None if not holdout_eval else int(trans_sum['consistent']),
        transfer_overfit_count=None if not holdout_eval else int(trans_sum['overfit_count']),
        transfer_solved_dag_gates=None if not holdout_eval else int(trans_sum['solved_dag_gates']),
        transfer_solved_compressed_nodes=None if not holdout_eval else int(trans_sum['solved_compressed_nodes']),
        transfer_mean_dag_gates_solved=None if not holdout_eval else trans_sum['mean_dag_gates_solved'],
    )
    if 'metrics' in gen_item and gen_item['metrics'] != expected_metrics:
        raise ValueError(f'Tampered or inconsistent metrics block in generations[{gen_idx}]')

    point = dict(
        expected_metrics,
        held_expansions=None if not holdout_eval else int(held_sum['total_expansions']),
        transfer_expansions=None if not holdout_eval else int(trans_sum['total_expansions']),
    )
    norm_rec = copy.deepcopy(gen_item)
    norm_rec['dev_corpus'] = list(corp)
    norm_rec['held'] = held_sum
    norm_rec['transfer'] = trans_sum
    norm_rec['metrics'] = expected_metrics

    return dict(
        generation=gen_idx,
        config=cfg,
        incumbent_policy=inc_pol,
        policy=pol,
        initial_library=init_lib,
        dual_library=dual_lib,
        policy_archive=arch,
        dev_corpus=corp,
        lineage_entry=lin,
        reverted_task=reverted_task,
        development_obs=dev_obs,
        validation_obs=val_obs,
        held_summary=held_sum,
        transfer_summary=trans_sum,
        bank_ids=bank_ids,
        point=point,
        record=norm_rec,
    )


def _normalize_trajectory_point(raw_pt, expected_gen, holdout_evaluated):
    if not isinstance(raw_pt, dict):
        raise ValueError(f'Trajectory point at g={expected_gen} must be a dict')
    missing = [k for k in _TRAJECTORY_POINT_KEYS if k not in raw_pt]
    if missing:
        raise ValueError(f'Trajectory point at g={expected_gen} missing keys: {missing}')
    extra = [k for k in raw_pt if k not in _TRAJECTORY_POINT_KEYS]
    if extra:
        raise ValueError(f'Unexpected keys in trajectory point at g={expected_gen}: {extra}')

    pt = dict(raw_pt)
    gen = _strict_int(pt['generation'], 'point.generation')
    if gen != expected_gen:
        raise ValueError(f'Expected trajectory point generation {expected_gen}, got {gen}')
    if not isinstance(pt['ablation_name'], str) or not pt['ablation_name']:
        raise ValueError('point.ablation_name must be a non-empty string')
    if not isinstance(pt['policy_id'], str) or not pt['policy_id']:
        raise ValueError('point.policy_id must be a non-empty string')
    _strict_bool(pt['accepted'], 'point.accepted')
    if not isinstance(pt['promotion_reason'], str) or not pt['promotion_reason']:
        raise ValueError('point.promotion_reason must be a non-empty string')
    pt['changed_slots'] = [_strict_int(s, 'changed_slot') for s in pt['changed_slots']]
    pt['policy_nodes'] = _strict_int(pt['policy_nodes'], 'point.policy_nodes')
    pt['num_task_primitives'] = _strict_int(pt['num_task_primitives'], 'point.num_task_primitives')
    pt['num_meta_primitives'] = _strict_int(pt['num_meta_primitives'], 'point.num_meta_primitives')
    pt['archive_size'] = _strict_int(pt['archive_size'], 'point.archive_size')
    pt['dev_corpus_size'] = _strict_int(pt['dev_corpus_size'], 'point.dev_corpus_size')

    pt_he = _strict_bool(pt['holdout_evaluated'], 'point.holdout_evaluated')
    if pt_he != holdout_evaluated:
        raise ValueError(
            f'Trajectory point g={gen} holdout_evaluated={pt_he} != {holdout_evaluated}'
        )

    if gen == -1:
        if pt['parent_id'] is not None or pt['promotion_kind'] != 'seed' or not pt['accepted']:
            raise ValueError('Seed trajectory point g=-1 must have parent_id=None, kind="seed", accepted=True')
        if pt['changed_slots']:
            raise ValueError('Seed trajectory point g=-1 must have empty changed_slots')
        for obs_k in (
            'dev_consistent', 'dev_total', 'dev_consistent_dag_gates',
            'dev_consistent_compressed_nodes', 'dev_expansions',
            'val_consistent', 'val_total', 'val_consistent_dag_gates',
            'val_consistent_compressed_nodes', 'val_expansions',
        ):
            if pt[obs_k] is not None:
                raise ValueError(f'Seed trajectory point g=-1 must have {obs_k}=None')
    else:
        if not isinstance(pt['parent_id'], str) or not pt['parent_id']:
            raise ValueError(f'Trajectory point g={gen} requires non-empty string parent_id')
        if pt['promotion_kind'] not in STEP_PROMOTION_KINDS:
            raise ValueError(f'Invalid step promotion_kind {pt["promotion_kind"]!r} at g={gen}')
        for obs_k in (
            'dev_consistent', 'dev_total', 'dev_consistent_dag_gates',
            'dev_consistent_compressed_nodes', 'dev_expansions',
            'val_consistent', 'val_total', 'val_consistent_dag_gates',
            'val_consistent_compressed_nodes', 'val_expansions',
        ):
            pt[obs_k] = _strict_int(pt[obs_k], f'point.{obs_k}')

    holdout_int_keys = (
        'held_solved', 'held_consistent', 'held_overfit_count',
        'held_solved_dag_gates', 'held_solved_compressed_nodes', 'held_expansions',
        'transfer_solved', 'transfer_consistent', 'transfer_overfit_count',
        'transfer_solved_dag_gates', 'transfer_solved_compressed_nodes', 'transfer_expansions',
    )
    if holdout_evaluated:
        for hk in holdout_int_keys:
            pt[hk] = _strict_int(pt[hk], f'point.{hk}')
    else:
        for hk in holdout_int_keys + ('held_mean_dag_gates_solved', 'transfer_mean_dag_gates_solved'):
            if pt[hk] is not None:
                raise ValueError(f'Point g={gen} has {hk}={pt[hk]!r} while holdout_evaluated=False')

    return pt


@dataclass(frozen=True)
class CampaignTrajectory:
    """Orthogonal penalty-free time series (`g = -1 .. G - 1`) and promotion accounting."""
    num_generations: int
    holdout_evaluated: bool
    points: tuple
    promotion_counts: dict
    accepted_generations: int
    first_order_promotions: int
    second_order_promotions: int
    meta_slot_promotions: int
    library_compression_promotions: int
    reverted_library_steps: int
    held_delta: object = None
    transfer_delta: object = None

    def __post_init__(self):
        n_gens = _strict_int(self.num_generations, 'num_generations')
        if n_gens < 1:
            raise ValueError(f'num_generations must be >= 1, got {n_gens}')
        object.__setattr__(self, 'num_generations', n_gens)

        he = _strict_bool(self.holdout_evaluated, 'holdout_evaluated')
        raw_pts = tuple(self.points)
        if len(raw_pts) != n_gens + 1:
            raise ValueError(
                f'CampaignTrajectory requires {n_gens + 1} points (-1 .. {n_gens - 1}), got {len(raw_pts)}'
            )

        norm_pts = []
        for idx, rpt in enumerate(raw_pts):
            pt = _normalize_trajectory_point(rpt, expected_gen=idx - 1, holdout_evaluated=he)
            if idx > 0 and pt['parent_id'] != norm_pts[idx - 1]['policy_id']:
                raise ValueError(
                    f'Trajectory causal break at g={idx - 1}: parent_id {pt["parent_id"]!r} '
                    f'!= prior policy_id {norm_pts[idx - 1]["policy_id"]!r}'
                )
            norm_pts.append(pt)
        object.__setattr__(self, 'points', tuple(norm_pts))

        if not isinstance(self.promotion_counts, dict):
            raise ValueError('promotion_counts must be a dict')
        if set(self.promotion_counts.keys()) != set(STEP_PROMOTION_KINDS):
            raise ValueError(
                f'promotion_counts must map exact keys {STEP_PROMOTION_KINDS}, '
                f'got {tuple(self.promotion_counts.keys())}'
            )
        expected_counts = {k: 0 for k in STEP_PROMOTION_KINDS}
        for pt in norm_pts[1:]:
            expected_counts[pt['promotion_kind']] += 1
        norm_counts = {k: _strict_int(self.promotion_counts[k], f'promotion_counts[{k}]') for k in STEP_PROMOTION_KINDS}
        if norm_counts != expected_counts:
            raise ValueError(
                f'promotion_counts {norm_counts} disagrees with trajectory points {expected_counts}'
            )
        object.__setattr__(self, 'promotion_counts', norm_counts)

        exp_acc = sum(1 for pt in norm_pts[1:] if pt['accepted'])
        exp_fo = norm_counts['object_only'] + norm_counts['joint']
        exp_meta_slot = norm_counts['meta_only'] + norm_counts['joint']
        exp_lib_comp = norm_counts['library_compressed']
        exp_so = exp_meta_slot + exp_lib_comp

        acc = _strict_int(self.accepted_generations, 'accepted_generations')
        fo = _strict_int(self.first_order_promotions, 'first_order_promotions')
        so = _strict_int(self.second_order_promotions, 'second_order_promotions')
        ms = _strict_int(self.meta_slot_promotions, 'meta_slot_promotions')
        lc = _strict_int(self.library_compression_promotions, 'library_compression_promotions')
        rev = _strict_int(self.reverted_library_steps, 'reverted_library_steps')

        if acc != exp_acc:
            raise ValueError(f'accepted_generations={acc} != {exp_acc}')
        if fo != exp_fo:
            raise ValueError(f'first_order_promotions={fo} != {exp_fo}')
        if so != exp_so:
            raise ValueError(f'second_order_promotions={so} != {exp_so}')
        if ms != exp_meta_slot:
            raise ValueError(f'meta_slot_promotions={ms} != {exp_meta_slot}')
        if lc != exp_lib_comp:
            raise ValueError(f'library_compression_promotions={lc} != {exp_lib_comp}')
        if not (0 <= rev <= n_gens):
            raise ValueError(f'reverted_library_steps must lie in 0..{n_gens}, got {rev}')

        object.__setattr__(self, 'accepted_generations', acc)
        object.__setattr__(self, 'first_order_promotions', fo)
        object.__setattr__(self, 'second_order_promotions', so)
        object.__setattr__(self, 'meta_slot_promotions', ms)
        object.__setattr__(self, 'library_compression_promotions', lc)
        object.__setattr__(self, 'reverted_library_steps', rev)

        if he:
            if not isinstance(self.held_delta, dict) or not isinstance(self.transfer_delta, dict):
                raise ValueError('held_delta and transfer_delta must be dicts when holdout_evaluated=True')
            hd = dict(self.held_delta)
            td = dict(self.transfer_delta)
            p_start, p_end = norm_pts[0], norm_pts[-1]
            if (hd.get('ref_solved') != p_start['held_solved']
                    or hd.get('cand_solved') != p_end['held_solved']
                    or hd.get('delta_solved') != p_end['held_solved'] - p_start['held_solved']):
                raise ValueError('held_delta solved counts disagree with trajectory endpoints')
            if (td.get('ref_solved') != p_start['transfer_solved']
                    or td.get('cand_solved') != p_end['transfer_solved']
                    or td.get('delta_solved') != p_end['transfer_solved'] - p_start['transfer_solved']):
                raise ValueError('transfer_delta solved counts disagree with trajectory endpoints')
            object.__setattr__(self, 'held_delta', hd)
            object.__setattr__(self, 'transfer_delta', td)
        else:
            if self.held_delta is not None or self.transfer_delta is not None:
                raise ValueError('held_delta and transfer_delta must be None when holdout_evaluated=False')

    @property
    def rejected_generations(self):
        return self.num_generations - self.accepted_generations

    @property
    def generations_index(self):
        return tuple(pt['generation'] for pt in self.points)

    @property
    def held_solved_series(self):
        return None if not self.holdout_evaluated else tuple(pt['held_solved'] for pt in self.points)

    @property
    def transfer_solved_series(self):
        return None if not self.holdout_evaluated else tuple(pt['transfer_solved'] for pt in self.points)

    @property
    def policy_nodes_series(self):
        return tuple(pt['policy_nodes'] for pt in self.points)

    @property
    def task_primitives_series(self):
        return tuple(pt['num_task_primitives'] for pt in self.points)

    @property
    def meta_primitives_series(self):
        return tuple(pt['num_meta_primitives'] for pt in self.points)

    @classmethod
    def from_generations(
        cls,
        *,
        config,
        seed_lineage,
        generations,
        seed_held_summary=None,
        seed_transfer_summary=None,
    ):
        cfg = RSIConfig.from_record(config)
        s_lin = LineageEntry.from_record(seed_lineage)
        if s_lin.generation != -1 or s_lin.promotion_kind != 'seed':
            raise ValueError('seed_lineage must be a seed LineageEntry at generation == -1')

        gen_seq = tuple(generations)
        if not gen_seq:
            raise ValueError('generations must be non-empty')
        views = [_extract_generation_view(g, expected_gen=idx) for idx, g in enumerate(gen_seq)]

        seed_pt = _seed_trajectory_point(
            cfg,
            s_lin,
            seed_held_summary=seed_held_summary,
            seed_transfer_summary=seed_transfer_summary,
        )
        holdout_eval = seed_pt['holdout_evaluated']
        for v in views:
            if v['point']['holdout_evaluated'] != holdout_eval:
                raise ValueError('Holdout evaluation parity mismatch between seed and generations')

        counts = {k: 0 for k in STEP_PROMOTION_KINDS}
        reverted_cnt = 0
        pts = [seed_pt]
        for v in views:
            pts.append(v['point'])
            counts[v['lineage_entry'].promotion_kind] += 1
            if v['reverted_task']:
                reverted_cnt += 1

        if holdout_eval:
            clean_sh = _clean_holdout_summary(seed_held_summary)
            clean_st = _clean_holdout_summary(seed_transfer_summary)
            h_delta = paired_holdout_delta(views[-1]['held_summary'], clean_sh)
            t_delta = paired_holdout_delta(views[-1]['transfer_summary'], clean_st)
        else:
            h_delta = None
            t_delta = None

        fo = counts['object_only'] + counts['joint']
        ms = counts['meta_only'] + counts['joint']
        lc = counts['library_compressed']
        so = ms + lc
        acc = fo + counts['meta_only'] + lc

        return cls(
            num_generations=len(views),
            holdout_evaluated=holdout_eval,
            points=tuple(pts),
            promotion_counts=counts,
            accepted_generations=acc,
            first_order_promotions=fo,
            second_order_promotions=so,
            meta_slot_promotions=ms,
            library_compression_promotions=lc,
            reverted_library_steps=reverted_cnt,
            held_delta=h_delta,
            transfer_delta=t_delta,
        )

    def record(self):
        return dict(
            num_generations=self.num_generations,
            holdout_evaluated=self.holdout_evaluated,
            points=[copy.deepcopy(pt) for pt in self.points],
            promotion_counts=dict(self.promotion_counts),
            accepted_generations=self.accepted_generations,
            rejected_generations=self.rejected_generations,
            first_order_promotions=self.first_order_promotions,
            second_order_promotions=self.second_order_promotions,
            meta_slot_promotions=self.meta_slot_promotions,
            library_compression_promotions=self.library_compression_promotions,
            reverted_library_steps=self.reverted_library_steps,
            held_delta=None if self.held_delta is None else dict(self.held_delta),
            transfer_delta=None if self.transfer_delta is None else dict(self.transfer_delta),
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        if not isinstance(rec, dict):
            raise ValueError('CampaignTrajectory record must be a dict')
        if 'rejected_generations' in rec:
            exp_rej = _strict_int(rec['num_generations'], 'num_generations') - _strict_int(
                rec['accepted_generations'], 'accepted_generations'
            )
            if _strict_int(rec['rejected_generations'], 'rejected_generations') != exp_rej:
                raise ValueError('Tampered rejected_generations in CampaignTrajectory record')
        return cls(
            num_generations=rec['num_generations'],
            holdout_evaluated=rec['holdout_evaluated'],
            points=tuple(rec['points']),
            promotion_counts=dict(rec['promotion_counts']),
            accepted_generations=rec['accepted_generations'],
            first_order_promotions=rec['first_order_promotions'],
            second_order_promotions=rec['second_order_promotions'],
            meta_slot_promotions=rec['meta_slot_promotions'],
            library_compression_promotions=rec['library_compression_promotions'],
            reverted_library_steps=rec['reverted_library_steps'],
            held_delta=rec.get('held_delta'),
            transfer_delta=rec.get('transfer_delta'),
        )


def strip_timing_fields(obj):
    """Recursively strip `TIMING_KEYS` and canonicalize JSON types (`tuple -> list`, `dict` keys -> `str`)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            sk = 'true' if k is True else ('false' if k is False else ('null' if k is None else str(k)))
            # The optional R-2.1 cost block is entirely timing telemetry.
            if sk in TIMING_KEYS or sk == 'learning_cost':
                continue
            out[sk] = strip_timing_fields(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [strip_timing_fields(x) for x in obj]
    if type(obj) is float and obj == 0.0:
        return 0.0
    return obj


def compute_lineage_digest(
    campaign_or_record=None,
    *,
    config=None,
    initial_policy=None,
    initial_library=None,
    final_policy=None,
    final_library=None,
    lineage=None,
    seed_held_summary=None,
    seed_transfer_summary=None,
    generations=None,
    trajectory=None,
    holdout_baselines=None,
):
    """Compute canonical timing-independent 64-hex SHA-256 fingerprint of a campaign."""
    if campaign_or_record is not None:
        if any(
            x is not None for x in (
                config, initial_policy, initial_library, final_policy,
                final_library, lineage, seed_held_summary, seed_transfer_summary,
                generations, trajectory, holdout_baselines,
            )
        ):
            raise ValueError('Pass either campaign_or_record OR keyword components to compute_lineage_digest')

        if isinstance(campaign_or_record, CampaignResult):
            rec = campaign_or_record._digest_source_dict()
        elif isinstance(campaign_or_record, dict):
            rec = dict(
                schema_version='rsi_r_2.campaign.v1',
                config=campaign_or_record['config'],
                initial_policy=campaign_or_record['initial_policy'],
                initial_library=campaign_or_record['initial_library'],
                final_policy=campaign_or_record['final_policy'],
                final_library=campaign_or_record['final_library'],
                lineage=campaign_or_record['lineage'],
                seed_held=campaign_or_record.get('seed_held'),
                seed_transfer=campaign_or_record.get('seed_transfer'),
                generations=campaign_or_record['generations'],
                trajectory=campaign_or_record['trajectory'],
                holdout_baselines=campaign_or_record.get('holdout_baselines'),
            )
        else:
            raise ValueError(
                f'Unsupported campaign_or_record in compute_lineage_digest: {type(campaign_or_record)!r}'
            )
    else:
        if config is None or lineage is None or generations is None:
            raise ValueError('compute_lineage_digest requires config, lineage, and generations')
        cfg_obj = RSIConfig.from_record(config)
        init_lib_obj = EMPTY_LIBRARY if initial_library is None else (
            initial_library if isinstance(initial_library, DualLibrary)
            else DualLibrary.from_record(initial_library)
        )
        init_pol_obj = ANCESTOR if initial_policy is None else (
            initial_policy if isinstance(initial_policy, Policy)
            else Policy.from_record(initial_policy, fallback_extra_ops=init_lib_obj.meta_extra_ops)
        )
        init_pol_obj = init_lib_obj.bind_policy(init_pol_obj, compress=False)

        gen_views = [_extract_generation_view(g, expected_gen=idx) for idx, g in enumerate(generations)]
        if not gen_views:
            raise ValueError('generations must be non-empty')

        final_lib_obj = (
            gen_views[-1]['dual_library'] if final_library is None else (
                final_library if isinstance(final_library, DualLibrary)
                else DualLibrary.from_record(final_library)
            )
        )
        final_pol_obj = (
            gen_views[-1]['policy'] if final_policy is None else (
                final_policy if isinstance(final_policy, Policy)
                else Policy.from_record(final_policy, fallback_extra_ops=final_lib_obj.meta_extra_ops)
            )
        )
        lin_objs = [LineageEntry.from_record(e) for e in lineage]
        clean_sh = None if seed_held_summary is None else _clean_holdout_summary(seed_held_summary)
        clean_st = None if seed_transfer_summary is None else _clean_holdout_summary(seed_transfer_summary)

        if trajectory is None:
            traj_obj = CampaignTrajectory.from_generations(
                config=cfg_obj,
                seed_lineage=lin_objs[0],
                generations=generations,
                seed_held_summary=clean_sh,
                seed_transfer_summary=clean_st,
            )
        else:
            traj_obj = CampaignTrajectory.from_record(trajectory)

        if holdout_baselines is None:
            hb_rec = None
        elif isinstance(holdout_baselines, HoldoutBaselineSuite):
            hb_rec = holdout_baselines.record()
        elif isinstance(holdout_baselines, dict):
            hb_rec = HoldoutBaselineSuite.from_record(holdout_baselines).record()
        else:
            raise ValueError('holdout_baselines must be HoldoutBaselineSuite, dict, or None')

        rec = dict(
            schema_version='rsi_r_2.campaign.v1',
            config=cfg_obj.record(),
            initial_policy=init_pol_obj.record(),
            initial_library=init_lib_obj.record(),
            final_policy=final_pol_obj.record(),
            final_library=final_lib_obj.record(),
            lineage=[e.record() for e in lin_objs],
            seed_held=clean_sh,
            seed_transfer=clean_st,
            generations=[v['record'] for v in gen_views],
            trajectory=traj_obj.record(),
            holdout_baselines=hb_rec,
        )

    canonical = strip_timing_fields(rec)
    serialized = json.dumps(canonical, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(serialized.encode('utf-8')).hexdigest()


def _is_sha256_hex(val):
    return (
        isinstance(val, str)
        and len(val) == 64
        and all(ch in '0123456789abcdef' for ch in val)
    )


@dataclass(frozen=True)
class CampaignResult:
    """Immutable, tamper-checked multi-generation RSI-R-2.0 campaign artifact."""
    config: RSIConfig
    initial_policy: Policy
    final_policy: Policy
    initial_library: DualLibrary
    final_library: DualLibrary
    final_archive: tuple
    final_dev_corpus: tuple
    lineage: tuple
    generations: tuple
    seed_held_summary: object = None
    seed_transfer_summary: object = None
    trajectory: object = None
    holdout_baselines: object = None
    baseline_comparison: object = None
    lineage_digest: object = None
    cpu_ns: int = 0

    def __post_init__(self):
        if not isinstance(self.config, RSIConfig):
            raise ValueError('config must be an RSIConfig instance')
        if not isinstance(self.initial_policy, Policy) or not isinstance(self.final_policy, Policy):
            raise ValueError('initial_policy and final_policy must be Policy instances')
        if not isinstance(self.initial_library, DualLibrary) or not isinstance(self.final_library, DualLibrary):
            raise ValueError('initial_library and final_library must be DualLibrary instances')

        bound_init = self.initial_library.bind_policy(self.initial_policy, compress=False)
        if bound_init != self.initial_policy:
            object.__setattr__(self, 'initial_policy', bound_init)

        gen_seq = tuple(self.generations)
        if len(gen_seq) != self.config.generations:
            raise ValueError(
                f'Expected {self.config.generations} generations, got {len(gen_seq)}'
            )
        views = tuple(_extract_generation_view(g, expected_gen=idx) for idx, g in enumerate(gen_seq))
        object.__setattr__(
            self,
            'generations',
            tuple(g if isinstance(g, GenerationResult) else v['record'] for g, v in zip(gen_seq, views)),
        )

        for idx, v in enumerate(views):
            gcfg = v['config']
            for inv_attr in _CAMPAIGN_CONFIG_INVARIANTS:
                if getattr(gcfg, inv_attr) != getattr(self.config, inv_attr):
                    raise ValueError(
                        f'Generation {idx} config.{inv_attr}={getattr(gcfg, inv_attr)!r} '
                        f'!= campaign config.{inv_attr}={getattr(self.config, inv_attr)!r}'
                    )

        lin_tup = tuple(LineageEntry.from_record(e) for e in self.lineage)
        if len(lin_tup) != self.config.generations + 1:
            raise ValueError(
                f'Expected {self.config.generations + 1} lineage entries, got {len(lin_tup)}'
            )
        verify_lineage_chain(lin_tup)

        seed_lin = lin_tup[0]
        if seed_lin.policy_id != self.initial_policy.key:
            raise ValueError('Seed lineage policy_id disagrees with initial_policy.key')
        if seed_lin.task_primitives != tuple(p.name for p in self.initial_library.task_primitives):
            raise ValueError('Seed lineage task_primitives disagrees with initial_library')
        if seed_lin.meta_primitives != tuple(p.name for p in self.initial_library.meta_primitives):
            raise ValueError('Seed lineage meta_primitives disagrees with initial_library')

        prev_pol = self.initial_policy
        prev_lib = self.initial_library
        for idx, v in enumerate(views):
            if v['lineage_entry'] != lin_tup[idx + 1]:
                raise ValueError(f'Generation {idx} lineage_entry disagrees with campaign lineage[{idx + 1}]')
            if v['incumbent_policy'] != prev_pol:
                raise ValueError(f'Generation {idx} incumbent_policy disagrees with prior generation policy')
            if v['initial_library'] != prev_lib:
                raise ValueError(f'Generation {idx} initial_library disagrees with prior generation dual_library')
            prev_pol = v['policy']
            prev_lib = v['dual_library']

        if self.final_policy != prev_pol:
            raise ValueError('final_policy disagrees with final generation policy')
        if self.final_library != prev_lib:
            raise ValueError('final_library disagrees with final generation dual_library')

        arch = tuple(self.final_archive)
        if not all(isinstance(p, Policy) for p in arch):
            raise ValueError('final_archive must contain Policy instances')
        if arch != views[-1]['policy_archive'] or arch[0] != self.final_policy:
            raise ValueError('final_archive disagrees with final generation policy_archive')
        object.__setattr__(self, 'final_archive', arch)

        corp = tuple(tuples(t) for t in self.final_dev_corpus)
        if corp != views[-1]['dev_corpus']:
            raise ValueError('final_dev_corpus disagrees with final generation dev_corpus')
        object.__setattr__(self, 'final_dev_corpus', corp)
        object.__setattr__(self, 'lineage', lin_tup)

        if (self.seed_held_summary is None) != (self.seed_transfer_summary is None):
            raise ValueError('seed_held_summary and seed_transfer_summary must both be dicts or both be None')

        holdout_eval = self.seed_held_summary is not None
        if holdout_eval:
            if 'traces' in self.seed_held_summary or 'traces' in self.seed_transfer_summary:
                raise ValueError('Seed holdout summaries must not retain search traces')
            clean_sh = _clean_holdout_summary(self.seed_held_summary)
            clean_st = _clean_holdout_summary(self.seed_transfer_summary)
            seed_held_ids = tuple(str(r['id']) for r in clean_sh.get('rows', ()))
            seed_trans_ids = tuple(str(r['id']) for r in clean_st.get('rows', ()))
            if not seed_held_ids or not seed_trans_ids:
                raise ValueError('Seed holdout summaries must have non-empty rows')
            if len(set(seed_held_ids)) != len(seed_held_ids) or len(set(seed_trans_ids)) != len(seed_trans_ids):
                raise ValueError('Duplicate task IDs in seed holdout summaries')
            if not set(seed_held_ids).isdisjoint(seed_trans_ids):
                raise ValueError('Seed held and transfer task IDs must be disjoint')
            object.__setattr__(self, 'seed_held_summary', clean_sh)
            object.__setattr__(self, 'seed_transfer_summary', clean_st)
        else:
            seed_held_ids = ()
            seed_trans_ids = ()

        holdout_id_union = set(seed_held_ids) | set(seed_trans_ids)
        for idx, v in enumerate(views):
            bids = v['bank_ids']
            dev_ids = bids.get('development', ())
            val_ids = bids.get('validation', ())
            if not dev_ids or not val_ids:
                raise ValueError(f'Generation {idx} missing development or validation bank_ids')
            if not set(dev_ids).isdisjoint(val_ids):
                raise ValueError(f'Generation {idx} development and validation bank_ids overlap')

            if v['point']['holdout_evaluated'] != holdout_eval:
                raise ValueError(f'Generation {idx} holdout_evaluated disagrees with seed holdout parity')

            if holdout_eval:
                g_held_ids = bids.get('held', ())
                g_trans_ids = bids.get('transfer', ())
                row_h_ids = tuple(str(r['id']) for r in v['held_summary']['rows'])
                row_t_ids = tuple(str(r['id']) for r in v['transfer_summary']['rows'])
                if g_held_ids != seed_held_ids or row_h_ids != seed_held_ids:
                    raise ValueError(
                        f'Non-constant held bank_ids at generation {idx}: '
                        f'{g_held_ids or row_h_ids} != {seed_held_ids}'
                    )
                if g_trans_ids != seed_trans_ids or row_t_ids != seed_trans_ids:
                    raise ValueError(
                        f'Non-constant transfer bank_ids at generation {idx}: '
                        f'{g_trans_ids or row_t_ids} != {seed_trans_ids}'
                    )
                if not (set(dev_ids) | set(val_ids)).isdisjoint(holdout_id_union):
                    raise ValueError(
                        f'Task ID contamination between learning splits and holdouts at generation {idx}'
                    )
            else:
                if 'held' in bids or 'transfer' in bids:
                    raise ValueError(f'Generation {idx} carries holdout bank_ids while holdout_evaluated=False')

        expected_traj = CampaignTrajectory.from_generations(
            config=self.config,
            seed_lineage=seed_lin,
            generations=self.generations,
            seed_held_summary=self.seed_held_summary,
            seed_transfer_summary=self.seed_transfer_summary,
        )
        if self.trajectory is None:
            object.__setattr__(self, 'trajectory', expected_traj)
        else:
            got_traj = CampaignTrajectory.from_record(self.trajectory)
            if got_traj != expected_traj:
                raise ValueError('CampaignResult.trajectory disagrees with recomputed generation trajectory')
            object.__setattr__(self, 'trajectory', got_traj)

        if self.holdout_baselines is not None:
            if not holdout_eval:
                raise ValueError('holdout_baselines cannot be attached when holdout_evaluated=False')
            suite = HoldoutBaselineSuite.from_record(self.holdout_baselines)
            if suite.contract != self.config.contract:
                raise ValueError('HoldoutBaselineSuite contract disagrees with campaign config')
            if suite.held_width != self.config.width or suite.transfer_width != self.config.width + 1:
                raise ValueError('HoldoutBaselineSuite widths disagree with campaign config')
            if suite.held_ids != seed_held_ids or suite.transfer_ids != seed_trans_ids:
                raise ValueError('HoldoutBaselineSuite task IDs disagree with campaign holdout IDs')
            expected_tp = tuple(p.name for p in self.final_library.task_primitives)
            if suite.library_task_primitives != expected_tp:
                raise ValueError(
                    f'HoldoutBaselineSuite library_task_primitives {suite.library_task_primitives} '
                    f'!= final_library {expected_tp}'
                )
            object.__setattr__(self, 'holdout_baselines', suite)
            expected_cmp = suite.compare_against(
                views[-1]['held_summary'], views[-1]['transfer_summary']
            )
            if self.baseline_comparison is not None and dict(self.baseline_comparison) != expected_cmp:
                raise ValueError('Tampered or mismatched baseline_comparison in CampaignResult')
            object.__setattr__(self, 'baseline_comparison', expected_cmp)
        else:
            if self.baseline_comparison is not None:
                raise ValueError('baseline_comparison must be None when holdout_baselines is None')

        cpu = _strict_int(self.cpu_ns, 'cpu_ns')
        if cpu < 0:
            raise ValueError('cpu_ns must be >= 0')
        object.__setattr__(self, 'cpu_ns', cpu)

        expected_digest = compute_lineage_digest(self)
        if self.lineage_digest is None:
            object.__setattr__(self, 'lineage_digest', expected_digest)
        else:
            if not _is_sha256_hex(self.lineage_digest):
                raise ValueError(f'lineage_digest must be a 64-char lowercase hex SHA-256, got {self.lineage_digest!r}')
            if self.lineage_digest != expected_digest:
                raise ValueError(
                    f'Tampered or mismatched lineage_digest: {self.lineage_digest} != {expected_digest}'
                )

    def _generation_records(self):
        return tuple(
            g.record() if isinstance(g, GenerationResult) else g
            for g in self.generations
        )

    def _digest_source_dict(self):
        return dict(
            schema_version='rsi_r_2.campaign.v1',
            config=self.config.record(),
            initial_policy=self.initial_policy.record(),
            initial_library=self.initial_library.record(),
            final_policy=self.final_policy.record(),
            final_library=self.final_library.record(),
            lineage=[e.record() for e in self.lineage],
            seed_held=self.seed_held_summary,
            seed_transfer=self.seed_transfer_summary,
            generations=list(self._generation_records()),
            trajectory=self.trajectory.record(),
            holdout_baselines=(
                None if self.holdout_baselines is None else self.holdout_baselines.record()
            ),
        )

    @property
    def num_generations(self):
        return self.config.generations

    @property
    def ablation_name(self):
        return self.config.ablation_name

    @property
    def holdout_evaluated(self):
        return self.trajectory.holdout_evaluated

    @property
    def final_held_summary(self):
        if not self.holdout_evaluated:
            return None
        last = self.generations[-1]
        return (
            _clean_holdout_summary(last.held_summary)
            if isinstance(last, GenerationResult) else last['held']
        )

    @property
    def final_transfer_summary(self):
        if not self.holdout_evaluated:
            return None
        last = self.generations[-1]
        return (
            _clean_holdout_summary(last.transfer_summary)
            if isinstance(last, GenerationResult) else last['transfer']
        )

    @property
    def held_ids(self):
        if not self.holdout_evaluated:
            return ()
        return tuple(str(r['id']) for r in self.seed_held_summary['rows'])

    @property
    def transfer_ids(self):
        if not self.holdout_evaluated:
            return ()
        return tuple(str(r['id']) for r in self.seed_transfer_summary['rows'])

    def summary_metrics(self):
        """Return compact penalty-free orthogonal campaign metrics."""
        he = self.holdout_evaluated
        fh = self.final_held_summary
        ft = self.final_transfer_summary
        return dict(
            seed=self.config.seed,
            ablation_name=self.config.ablation_name,
            contract=self.config.contract,
            width=self.config.width,
            transfer_width=self.config.width + 1,
            generations=self.config.generations,
            lineage_digest=self.lineage_digest,
            initial_policy_id=self.initial_policy.key,
            final_policy_id=self.final_policy.key,
            initial_policy_nodes=ast_nodes(self.initial_policy.body),
            final_policy_nodes=ast_nodes(self.final_policy.body),
            final_task_primitives=len(self.final_library.task_primitives),
            final_meta_primitives=len(self.final_library.meta_primitives),
            final_archive_size=len(self.final_archive),
            final_dev_corpus_size=len(self.final_dev_corpus),
            accepted_generations=self.trajectory.accepted_generations,
            rejected_generations=self.trajectory.rejected_generations,
            first_order_promotions=self.trajectory.first_order_promotions,
            second_order_promotions=self.trajectory.second_order_promotions,
            meta_slot_promotions=self.trajectory.meta_slot_promotions,
            library_compression_promotions=self.trajectory.library_compression_promotions,
            reverted_library_steps=self.trajectory.reverted_library_steps,
            promotion_counts=dict(self.trajectory.promotion_counts),
            holdout_evaluated=he,
            seed_held_solved=None if not he else int(self.seed_held_summary['solved']),
            final_held_solved=None if not he else int(fh['solved']),
            delta_held_solved=None if not he else int(self.trajectory.held_delta['delta_solved']),
            seed_transfer_solved=None if not he else int(self.seed_transfer_summary['solved']),
            final_transfer_solved=None if not he else int(ft['solved']),
            delta_transfer_solved=None if not he else int(self.trajectory.transfer_delta['delta_solved']),
            final_held_overfit_count=None if not he else int(fh['overfit_count']),
            final_transfer_overfit_count=None if not he else int(ft['overfit_count']),
            held_delta=None if not he else copy.deepcopy(self.trajectory.held_delta),
            transfer_delta=None if not he else copy.deepcopy(self.trajectory.transfer_delta),
        )

    def record(self):
        return dict(
            config=self.config.record(),
            ablation_name=self.config.ablation_name,
            lineage_digest=self.lineage_digest,
            initial_policy=self.initial_policy.record(),
            final_policy=self.final_policy.record(),
            initial_library=self.initial_library.record(),
            final_library=self.final_library.record(),
            final_archive=[p.record() for p in self.final_archive],
            final_dev_corpus=list(self.final_dev_corpus),
            lineage=[e.record() for e in self.lineage],
            seed_held=None if self.seed_held_summary is None else copy.deepcopy(self.seed_held_summary),
            seed_transfer=None if self.seed_transfer_summary is None else copy.deepcopy(self.seed_transfer_summary),
            generations=[copy.deepcopy(g) for g in self._generation_records()],
            trajectory=self.trajectory.record(),
            holdout_baselines=None if self.holdout_baselines is None else self.holdout_baselines.record(),
            baseline_comparison=None if self.baseline_comparison is None else copy.deepcopy(self.baseline_comparison),
            metrics=self.summary_metrics(),
            cpu_ns=self.cpu_ns,
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        if not isinstance(rec, dict):
            raise ValueError('CampaignResult record must be a dict')
        if 'lineage_digest' not in rec or rec['lineage_digest'] is None:
            raise ValueError('CampaignResult record requires a non-null lineage_digest')

        cfg = RSIConfig.from_record(rec['config'])
        if 'ablation_name' in rec and rec['ablation_name'] != cfg.ablation_name:
            raise ValueError('Top-level ablation_name disagrees with config.ablation_name')

        init_lib = DualLibrary.from_record(rec['initial_library'])
        final_lib = DualLibrary.from_record(rec['final_library'])
        init_pol = Policy.from_record(rec['initial_policy'], fallback_extra_ops=init_lib.meta_extra_ops)
        final_pol = Policy.from_record(rec['final_policy'], fallback_extra_ops=final_lib.meta_extra_ops)
        final_arch = tuple(
            Policy.from_record(p, fallback_extra_ops=final_lib.meta_extra_ops)
            for p in rec['final_archive']
        )
        final_corp = tuple(tuples(t) for t in rec.get('final_dev_corpus', ()))
        lin = tuple(LineageEntry.from_record(e) for e in rec['lineage'])

        inst = cls(
            config=cfg,
            initial_policy=init_pol,
            final_policy=final_pol,
            initial_library=init_lib,
            final_library=final_lib,
            final_archive=final_arch,
            final_dev_corpus=final_corp,
            lineage=lin,
            generations=tuple(rec['generations']),
            seed_held_summary=rec.get('seed_held'),
            seed_transfer_summary=rec.get('seed_transfer'),
            trajectory=rec.get('trajectory'),
            holdout_baselines=rec.get('holdout_baselines'),
            baseline_comparison=rec.get('baseline_comparison'),
            lineage_digest=rec['lineage_digest'],
            cpu_ns=rec.get('cpu_ns', 0),
        )
        if 'metrics' in rec and rec['metrics'] != inst.summary_metrics():
            raise ValueError('Tampered top-level metrics block in CampaignResult record')
        return inst


def _normalize_campaign_banks_by_gen(task_banks_by_gen, num_generations):
    if task_banks_by_gen is None:
        return (None,) * num_generations
    if isinstance(task_banks_by_gen, (list, tuple)):
        if len(task_banks_by_gen) != num_generations:
            raise ValueError(
                f'task_banks_by_gen length {len(task_banks_by_gen)} != generations {num_generations}'
            )
        seq = tuple(task_banks_by_gen)
    elif isinstance(task_banks_by_gen, dict):
        norm_map = {}
        for k, v in task_banks_by_gen.items():
            gk = _strict_int(k, 'task_banks_by_gen key')
            norm_map[gk] = v
        if set(norm_map.keys()) != set(range(num_generations)):
            raise ValueError(
                f'task_banks_by_gen dict keys must be exact 0..{num_generations - 1}, '
                f'got {sorted(norm_map.keys())}'
            )
        seq = tuple(norm_map[g] for g in range(num_generations))
    else:
        raise ValueError(
            f'task_banks_by_gen must be None, sequence, or dict, got {type(task_banks_by_gen)!r}'
        )

    for g, entry in enumerate(seq):
        if entry is not None:
            if not isinstance(entry, dict) or 'development' not in entry or 'validation' not in entry:
                raise ValueError(
                    f'task_banks_by_gen[{g}] must be None or a dict with "development" and "validation"'
                )
    return seq


def run_campaign(
    config=None,
    *,
    initial_policy=ANCESTOR,
    initial_library=None,
    initial_archive=(),
    initial_dev_corpus=(),
    task_banks_by_gen=None,
    held_bank=None,
    transfer_bank=None,
    evaluate_holdout=True,
    include_baselines=None,
    baseline_max_nodes=9,
    baseline_max_gates=4,
    held_bu_budget=5_000,
    transfer_bu_budget=8_000,
    held_dag_budget=10_000,
    transfer_dag_budget=15_000,
    check=lambda: None,
    meter_resources=False,
    meter_weights=None,
    generation_u_limit=None,
):
    """Execute a campaign; optional resource ledger is fresh per generation.

    Budget exhaustion propagates; no partial GenerationResult is committed.
    The seed holdout has its own unbounded observational ledger.
    """
    if type(meter_resources) is not bool:
        raise ValueError("meter_resources must be boolean")
    if not meter_resources and (meter_weights is not None or generation_u_limit is not None):
        raise ValueError("resource weights/limit require meter_resources=True")
    if meter_resources:
        Ledger(meter_weights, generation_u_limit)  # fail fast on malformed budget

    start_ns = time.process_time_ns()
    check()

    cfg = RSIConfig() if config is None else RSIConfig.from_record(config)
    _strict_bool(evaluate_holdout, 'evaluate_holdout')
    if include_baselines is None:
        eff_baselines = evaluate_holdout
    else:
        eff_baselines = _strict_bool(include_baselines, 'include_baselines')
        if eff_baselines and not evaluate_holdout:
            raise ValueError('include_baselines=True requires evaluate_holdout=True')

    if (held_bank is None) != (transfer_bank is None):
        raise ValueError('held_bank and transfer_bank must both be provided or both be None')

    if not isinstance(initial_policy, Policy):
        raise ValueError('initial_policy must be a Policy instance')
    init_lib = cfg.make_empty_library() if initial_library is None else initial_library
    if not isinstance(init_lib, DualLibrary):
        raise ValueError('initial_library must be a DualLibrary instance or None')

    b_max_nodes = _strict_int(baseline_max_nodes, 'baseline_max_nodes')
    b_max_gates = _strict_int(baseline_max_gates, 'baseline_max_gates')
    h_bu_bud = _strict_int(held_bu_budget, 'held_bu_budget')
    t_bu_bud = _strict_int(transfer_bu_budget, 'transfer_bu_budget')
    h_dag_bud = _strict_int(held_dag_budget, 'held_dag_budget')
    t_dag_bud = _strict_int(transfer_dag_budget, 'transfer_dag_budget')
    for param_name, param_val in (
        ('baseline_max_nodes', b_max_nodes),
        ('baseline_max_gates', b_max_gates),
        ('held_bu_budget', h_bu_bud),
        ('transfer_bu_budget', t_bu_bud),
        ('held_dag_budget', h_dag_bud),
        ('transfer_dag_budget', t_dag_bud),
    ):
        if param_val < 1:
            raise ValueError(f'{param_name} must be >= 1, got {param_val}')

    gen_banks = _normalize_campaign_banks_by_gen(task_banks_by_gen, cfg.generations)

    seed_lib = init_lib
    seed_policy = seed_lib.bind_policy(initial_policy, compress=False)
    cur_policy = seed_policy
    cur_lib = seed_lib
    cur_archive = update_policy_archive(
        initial_archive,
        candidate_policies=(cur_policy,),
        dual_library=cur_lib,
        compress=False,
        max_archive_size=cfg.max_archive_size,
    )
    cur_corpus = update_dev_corpus(
        initial_dev_corpus,
        dual_library=cur_lib,
        max_corpus_size=cfg.max_corpus_size,
    )
    seed_lineage = LineageEntry.root_for_policy(cur_policy, dual_library=cur_lib)

    if evaluate_holdout:
        dev_0, val_0 = _resolve_learning_banks(0, cfg, task_banks=gen_banks[0])
        canonical_held, canonical_trans = _resolve_holdout_banks(
            0,
            cfg,
            dev_bank=dev_0,
            val_bank=val_0,
            task_banks=gen_banks[0],
            held_bank=held_bank,
            transfer_bank=transfer_bank,
        )
        with (scope(Ledger(meter_weights)) if meter_resources else nullcontext()):
            seed_held_summary, seed_transfer_summary = evaluate_frozen_holdouts(
                seed_policy, seed_lib, cfg=cfg, held_bank=canonical_held,
                transfer_bank=canonical_trans, check=check,
            )
    else:
        canonical_held = None
        canonical_trans = None
        seed_held_summary = None
        seed_transfer_summary = None

    escape_tried_sigs=()
    generations_out = []
    lineage_out = [seed_lineage]

    for g in range(cfg.generations):
        check()
        tb_g = gen_banks[g]
        if (evaluate_holdout
                and g >= 1
                and held_bank is None
                and tb_g is not None
                and ('held' in tb_g or 'transfer' in tb_g)):
            dev_g, val_g = _resolve_learning_banks(g, cfg, task_banks=tb_g)
            held_g, trans_g = _resolve_holdout_banks(
                g, cfg, dev_bank=dev_g, val_bank=val_g, task_banks=tb_g
            )
            if held_g != canonical_held or trans_g != canonical_trans:
                raise ValueError(f'Non-constant holdout banks across generations at g={g}')

        with (scope(Ledger(meter_weights, generation_u_limit)) if meter_resources else nullcontext()):
            gen_res = evolve_generation(
                g, cur_policy, config=cfg, dual_library=cur_lib, policy_archive=cur_archive,
                dev_corpus=cur_corpus, task_banks=tb_g, held_bank=held_bank,
                transfer_bank=transfer_bank, evaluate_holdout=evaluate_holdout, check=check,escape_tried_sigs=escape_tried_sigs,
            )
        generations_out.append(gen_res)
        lineage_out.append(gen_res.lineage_entry)

        if cfg.escape_mode!='off':
            escape_tried_sigs=tuple(gen_res.meta_search.search_stats['escape_telemetry']['tried_sigs_after'])
            if cfg.meta_stitch_mode!='off' and gen_res.library_step.admitted_meta:escape_tried_sigs=()
        cur_policy = gen_res.policy
        cur_lib = gen_res.dual_library
        cur_archive = gen_res.policy_archive
        cur_corpus = gen_res.dev_corpus

    if eff_baselines:
        check()
        baseline_suite = evaluate_holdout_baselines(
            canonical_held,
            canonical_trans,
            contract=cfg.contract,
            dual_library=cur_lib,
            max_depth=cfg.task_max_depth,
            max_nodes=b_max_nodes,
            max_gates=b_max_gates,
            held_bu_budget=h_bu_bud,
            transfer_bu_budget=t_bu_bud,
            held_dag_budget=h_dag_bud,
            transfer_dag_budget=t_dag_bud,
            verify_vm=cfg.verify_vm,
        )
    else:
        baseline_suite = None

    return CampaignResult(
        config=cfg,
        initial_policy=seed_policy,
        final_policy=cur_policy,
        initial_library=seed_lib,
        final_library=cur_lib,
        final_archive=cur_archive,
        final_dev_corpus=cur_corpus,
        lineage=tuple(lineage_out),
        generations=tuple(generations_out),
        seed_held_summary=seed_held_summary,
        seed_transfer_summary=seed_transfer_summary,
        holdout_baselines=baseline_suite,
        cpu_ns=time.process_time_ns() - start_ns,
    )


def _verify_learning_bank_hygiene(dev_bank, val_bank, cfg):
    dev_tts = set()
    val_tts = set()
    expected_rows = 1 << cfg.width

    for split_name, split_tasks, split_tts in (
        ('development_bank', dev_bank, dev_tts),
        ('validation_bank', val_bank, val_tts),
    ):
        for t in split_tasks:
            if not isinstance(t, dict) or 'id' not in t or 'width' not in t:
                raise ValueError(f'Invalid task dict in {split_name}: missing id or width')
            w = _strict_int(t['width'], f'{split_name}.width')
            if w != cfg.width:
                raise ValueError(
                    f'{split_name} task {t["id"]!r} has width {w}, expected {cfg.width}'
                )
            if 'expected' in t:
                tt = tuple(int(b) for b in t['expected'])
                if len(tt) != expected_rows or any(b not in (0, 1) for b in tt):
                    raise ValueError(
                        f'Invalid expected truth table on task {t["id"]!r} in {split_name}'
                    )
                if tt in split_tts:
                    raise ValueError(
                        f'Duplicate truth table inside {split_name} on task {t["id"]!r}'
                    )
                split_tts.add(tt)
                verify_task_mask_hygiene(t)

    if dev_tts and val_tts and not dev_tts.isdisjoint(val_tts):
        raise ValueError(
            'Truth-table contamination: development_bank and validation_bank share an expected function'
        )


def _audit_reverted_val_guard_from_comp(val_comp, ref_val_obs, *, use_occam_gate):
    if not isinstance(val_comp, dict):
        raise ValueError('Reverted library_step requires a non-null validation_comparison dict')

    ref_rows = ref_val_obs.get('rows', ())
    ref_cons_ids = {str(r['id']) for r in ref_rows if r.get('consistent')}
    ref_incons_ids = {str(r['id']) for r in ref_rows if not r.get('consistent')}

    total_tasks = _strict_int(val_comp.get('total_tasks'), 'val_comp.total_tasks')
    cand_cons = _strict_int(val_comp.get('cand_consistent'), 'val_comp.cand_consistent')
    ref_cons = _strict_int(val_comp.get('ref_consistent'), 'val_comp.ref_consistent')
    ref_exp = _strict_int(val_comp.get('ref_expansions'), 'val_comp.ref_expansions')
    cand_exp = _strict_int(val_comp.get('cand_expansions'), 'val_comp.cand_expansions')
    delta_exp = _strict_int(val_comp.get('delta_expansions'), 'val_comp.delta_expansions')

    if total_tasks != len(ref_rows):
        raise ValueError('Reverted validation_comparison total_tasks mismatches validation bank size')
    if ref_cons != int(ref_val_obs['consistent']) or ref_exp != int(ref_val_obs['total_expansions']):
        raise ValueError('Reverted validation_comparison reference metrics mismatch promoted_val_obs')
    if delta_exp != cand_exp - ref_exp:
        raise ValueError('Reverted validation_comparison delta_expansions mismatch')

    common_ids = tuple(str(x) for x in val_comp.get('common_ids', ()))
    gained_ids = tuple(str(x) for x in val_comp.get('gained_ids', ()))
    lost_ids = tuple(str(x) for x in val_comp.get('lost_ids', ()))
    if (len(set(common_ids)) != len(common_ids)
            or len(set(gained_ids)) != len(gained_ids)
            or len(set(lost_ids)) != len(lost_ids)):
        raise ValueError('Duplicate task IDs inside reverted validation_comparison splits')
    if set(common_ids) | set(lost_ids) != ref_cons_ids or not set(common_ids).isdisjoint(lost_ids):
        raise ValueError('Reverted validation_comparison common/lost IDs mismatch reference consistent tasks')
    if not set(gained_ids).issubset(ref_incons_ids):
        raise ValueError('Reverted validation_comparison gained_ids invalid against reference')
    if len(common_ids) + len(gained_ids) != cand_cons:
        raise ValueError('Reverted validation_comparison cand_consistent disagrees with common + gained IDs')

    c_gates = _strict_int(val_comp.get('common_cand_dag_gates'), 'common_cand_dag_gates')
    r_gates = _strict_int(val_comp.get('common_ref_dag_gates'), 'common_ref_dag_gates')
    d_gates = _strict_int(val_comp.get('delta_common_dag_gates'), 'delta_common_dag_gates')
    c_comp = _strict_int(val_comp.get('common_cand_compressed_nodes'), 'common_cand_compressed_nodes')
    r_comp = _strict_int(val_comp.get('common_ref_compressed_nodes'), 'common_ref_compressed_nodes')
    d_comp = _strict_int(val_comp.get('delta_common_compressed_nodes'), 'delta_common_compressed_nodes')
    if d_gates != c_gates - r_gates or d_comp != c_comp - r_comp:
        raise ValueError('Reverted validation_comparison gate/node delta arithmetic mismatch')

    exp_r_gates = sum(int(r['dag_gates']) for r in ref_rows if str(r['id']) in set(common_ids))
    exp_r_comp = sum(int(r['compressed_nodes']) for r in ref_rows if str(r['id']) in set(common_ids))
    if r_gates != exp_r_gates or r_comp != exp_r_comp:
        raise ValueError('Reverted validation_comparison reference gate/node sums mismatch promoted_val_obs')

    if cand_cons < ref_cons:
        return False, 'val_coverage_regression'
    if use_occam_gate:
        if common_ids and d_gates > 0:
            return False, 'val_occam_gate_bloat'
        if cand_cons == ref_cons and d_gates == 0 and d_comp > 0:
            return False, 'val_occam_node_bloat'
    return True, ('val_non_regressing' if use_occam_gate else 'val_non_regressing_unoccam')


def _verify_synced_obs_metadata(obs_block, policy, dual_library, block_name):
    exp_tp = [p.name for p in dual_library.task_primitives]
    exp_mp = [p.name for p in dual_library.meta_primitives]
    if 'policy_id' in obs_block and obs_block['policy_id'] != policy.key:
        raise ValueError(
            f'{block_name}.policy_id {obs_block["policy_id"]!r} != {policy.key!r}'
        )
    if 'library_task_primitives' in obs_block and list(obs_block['library_task_primitives']) != exp_tp:
        raise ValueError(
            f'{block_name}.library_task_primitives {obs_block["library_task_primitives"]} != {exp_tp}'
        )
    if 'library_meta_primitives' in obs_block and list(obs_block['library_meta_primitives']) != exp_mp:
        raise ValueError(
            f'{block_name}.library_meta_primitives {obs_block["library_meta_primitives"]} != {exp_mp}'
        )


def audit_generation(
    gen_or_record,
    *,
    expected_generation=None,
    expected_config=None,
    expected_incumbent=None,
    expected_initial_library=None,
    task_banks=None,
    development_bank=None,
    validation_bank=None,
    held_bank=None,
    transfer_bank=None,
    require_dev_traces=True,
):
    """Independently audit a single `GenerationResult` or pure JSON `dict` generation record."""
    _strict_bool(require_dev_traces, 'require_dev_traces')
    raw_rec = gen_or_record.record() if isinstance(gen_or_record, GenerationResult) else gen_or_record
    view = _extract_generation_view(raw_rec, expected_gen=expected_generation)
    rec = view['record']
    gen_idx = view['generation']
    cfg = view['config']
    init_lib = view['initial_library']
    dual_lib = view['dual_library']
    inc_pol = view['incumbent_policy']
    pol = view['policy']
    arch = view['policy_archive']
    corp = view['dev_corpus']
    lin = view['lineage_entry']
    bids = view['bank_ids']
    holdout_eval = view['point']['holdout_evaluated']

    checks = 1

    if expected_config is not None:
        exp_cfg = RSIConfig.from_record(expected_config)
        for inv_attr in _CAMPAIGN_CONFIG_INVARIANTS:
            if getattr(cfg, inv_attr) != getattr(exp_cfg, inv_attr):
                raise ValueError(
                    f'Generation {gen_idx} config.{inv_attr}={getattr(cfg, inv_attr)!r} '
                    f'!= expected {getattr(exp_cfg, inv_attr)!r}'
                )
        checks += 1

    if expected_initial_library is not None:
        exp_lib = (
            expected_initial_library if isinstance(expected_initial_library, DualLibrary)
            else DualLibrary.from_record(expected_initial_library)
        )
        if init_lib != exp_lib:
            raise ValueError(f'Generation {gen_idx} initial_library disagrees with expected_initial_library')
        checks += 1

    if expected_incumbent is not None:
        raw_exp_inc = (
            expected_incumbent if isinstance(expected_incumbent, Policy)
            else Policy.from_record(expected_incumbent, fallback_extra_ops=init_lib.meta_extra_ops)
        )
        exp_inc = init_lib.bind_policy(raw_exp_inc, compress=False)
        if inc_pol != exp_inc:
            raise ValueError(f'Generation {gen_idx} incumbent_policy disagrees with expected_incumbent')
        checks += 1

    if inc_pol != init_lib.bind_policy(inc_pol, compress=False):
        raise ValueError(f'Generation {gen_idx} incumbent_policy is not bound to initial_library')

    dev_b, val_b = _resolve_learning_banks(
        gen_idx,
        cfg,
        task_banks=task_banks,
        development_bank=development_bank,
        validation_bank=validation_bank,
    )
    _verify_learning_bank_hygiene(dev_b, val_b, cfg)

    exp_dev_ids = tuple(str(t['id']) for t in dev_b)
    exp_val_ids = tuple(str(t['id']) for t in val_b)
    if bids.get('development') != exp_dev_ids:
        raise ValueError(
            f'Generation {gen_idx} development bank_ids {bids.get("development")} != {exp_dev_ids}'
        )
    if bids.get('validation') != exp_val_ids:
        raise ValueError(
            f'Generation {gen_idx} validation bank_ids {bids.get("validation")} != {exp_val_ids}'
        )
    checks += len(dev_b) + len(val_b)

    bridge_b = make_val_bridge(cfg.seed,cfg.bank_size,cfg.width,max_depth=cfg.task_max_depth,
        contract=cfg.contract,family=cfg.family) if cfg.use_val_bridge else ()
    if bridge_b and bids.get('val_bridge') != tuple(str(t['id']) for t in bridge_b):
        raise ValueError('bridge bank IDs mismatch')
    bridge_keys = {'val_bridge'} if bridge_b else set()
    assay_banks=provision_real_v1_banks(cfg,gen_idx,bridge_b) if cfg.second_order_mode=='real_v1' else None
    if holdout_eval:
        held_b, trans_b = _resolve_holdout_banks(
            gen_idx,
            cfg,
            dev_bank=dev_b,
            val_bank=val_b,
            task_banks=task_banks,
            held_bank=held_bank,
            transfer_bank=transfer_bank,
        )
        exp_held_ids = tuple(str(t['id']) for t in held_b)
        exp_trans_ids = tuple(str(t['id']) for t in trans_b)
        if bids.get('held') != exp_held_ids:
            raise ValueError(f'Generation {gen_idx} held bank_ids {bids.get("held")} != {exp_held_ids}')
        if bids.get('transfer') != exp_trans_ids:
            raise ValueError(f'Generation {gen_idx} transfer bank_ids {bids.get("transfer")} != {exp_trans_ids}')
        if set(bids.keys()) != {'development', 'validation', 'held', 'transfer'} | bridge_keys:
            raise ValueError(f'Unexpected bank_ids keys at generation {gen_idx}: {sorted(bids.keys())}')
        checks += len(held_b) + len(trans_b)
    else:
        held_b = trans_b = None
        if set(bids.keys()) != {'development', 'validation'} | bridge_keys:
            raise ValueError(
                f'Observational-only generation {gen_idx} has unexpected bank_ids keys: {sorted(bids.keys())}'
            )

    checks += audit_dual_library(rec['initial_library'])
    checks += audit_dual_library(rec['dual_library'])

    if dual_lib.max_task != init_lib.max_task or dual_lib.max_meta != init_lib.max_meta:
        raise ValueError(f'Generation {gen_idx} DualLibrary max_task/max_meta changed mid-step')
    if len(dual_lib.task_primitives) > min(dual_lib.max_task, cfg.max_task_primitives):
        raise ValueError(f'Generation {gen_idx} exceeded max_task_primitives')
    if len(dual_lib.meta_primitives) > min(dual_lib.max_meta, cfg.max_meta_primitives):
        raise ValueError(f'Generation {gen_idx} exceeded max_meta_primitives')

    n_init_t = len(init_lib.task_primitives)
    n_init_m = len(init_lib.meta_primitives)
    if (len(dual_lib.task_primitives) < n_init_t
            or dual_lib.task_primitives[:n_init_t] != init_lib.task_primitives):
        raise ValueError(f'Generation {gen_idx} violated task_primitives prefix monotonicity')
    if (len(dual_lib.meta_primitives) < n_init_m
            or dual_lib.meta_primitives[:n_init_m] != init_lib.meta_primitives):
        raise ValueError(f'Generation {gen_idx} violated meta_primitives prefix monotonicity')

    added_t_names = tuple(p.name for p in dual_lib.task_primitives[n_init_t:])
    added_m_names = tuple(p.name for p in dual_lib.meta_primitives[n_init_m:])
    if len(added_t_names) > cfg.max_new_task_per_gen:
        raise ValueError(f'Generation {gen_idx} admitted {len(added_t_names)} > {cfg.max_new_task_per_gen} task primitives')
    eff_max_meta = cfg.max_new_meta_per_gen if cfg.allow_second_order and not cfg.freeze_meta else 0
    if len(added_m_names) > eff_max_meta:
        raise ValueError(f'Generation {gen_idx} admitted {len(added_m_names)} > {eff_max_meta} meta primitives')
    checks += 2

    m_rec = rec['meta_search']
    meta_inc = Policy.from_record(m_rec['incumbent'], fallback_extra_ops=init_lib.meta_extra_ops)
    meta_prom = Policy.from_record(m_rec['promoted'], fallback_extra_ops=init_lib.meta_extra_ops)
    if meta_inc != inc_pol:
        raise ValueError(f'Generation {gen_idx} meta_search.incumbent disagrees with incumbent_policy')

    if not cfg.use_cegar and m_rec.get('cegar_stats') is not None:
        raise ValueError(f'Generation {gen_idx} recorded cegar_stats under use_cegar=False')
    if not cfg.use_hindsight:
        hf_tot = int(m_rec.get('hindsight_filter_stats', {}).get('total_conflicts', 0))
        if hf_tot != 0:
            raise ValueError(f'Generation {gen_idx} used non-empty HindsightFilter under use_hindsight=False')
    if not cfg.allow_meta_queue and meta_prom.meta_queue != inc_pol.meta_queue:
        raise ValueError(f'Generation {gen_idx} mutated meta_queue under allow_meta_queue=False')
    if not cfg.allow_second_order:
        if m_rec.get('promotion_kind') == 'meta_only':
            raise ValueError(f'Generation {gen_idx} promoted meta_only policy under allow_second_order=False')
        for e_cand in m_rec.get('evaluated_candidates', ()):
            if e_cand.get('delta', {}).get('kind') == 'meta_only':
                raise ValueError(f'Generation {gen_idx} evaluated meta_only candidate under allow_second_order=False')

    batch_info = m_rec.get('search_stats', {}).get('batch_selection')
    if (batch_info is not None) != (cfg.meta_selection == 'batch'):
        raise ValueError(f'Generation {gen_idx} batch selection mode mismatch')
    if batch_info is not None:
        if bool(batch_info.get('operator_diversity', False)) != (cfg.meta_frontier in ('slots_ops','slots_e1')):
            raise ValueError(f'Generation {gen_idx} operator diversity mode mismatch')
        if batch_info['cap'] != cfg.max_evals or batch_info['prefer_meta'] != bool(gen_idx % 2):
            raise ValueError(f'Generation {gen_idx} batch cap or rotation mismatch')
        checks += 2
    if (m_rec.get('escape_telemetry') is not None)!=(cfg.escape_mode!='off'):
        raise ValueError('escape telemetry configuration mismatch')
    checks += audit_meta_search(
        m_rec,
        dev_b,
        val_b,
        library_record=rec['initial_library'],
        use_occam_gate=cfg.use_occam_gate,
        min_effort_gain_ratio=cfg.min_effort_gain_ratio,
        gate_mode=cfg.gate_mode, bridge_bank=bridge_b,
        second_order_mode=cfg.second_order_mode,freeze_meta=cfg.freeze_meta,assay_banks=assay_banks,
    )
    if cfg.freeze_meta and (pol.meta_components!=inc_pol.meta_components or dual_lib.meta_primitives!=init_lib.meta_primitives):
        raise ValueError('frozen_meta changed retained mechanism')

    lib_step = rec['library_step']
    rec_adm_t = tuple(str(x) for x in lib_step.get('admitted_task', ()))
    rec_adm_m = tuple(str(x) for x in lib_step.get('admitted_meta', ()))
    proposed_t = tuple(str(x) for x in lib_step.get('proposed_task', ()))
    reverted_t = _strict_bool(lib_step.get('reverted_task'), 'library_step.reverted_task')
    guard_ok = _strict_bool(lib_step.get('guard_passed'), 'library_step.guard_passed')
    guard_reason = str(lib_step.get('guard_reason', ''))
    comp_flag = _strict_bool(lib_step.get('compressed_policy'), 'library_step.compressed_policy')
    val_comp = lib_step.get('validation_comparison')
    lib_val_obs = lib_step.get('validation_obs')
    tel = lib_step.get('stitch_telemetry')
    if not isinstance(tel, dict):
        raise ValueError(f'Generation {gen_idx} library_step.stitch_telemetry must be a dict')

    if rec_adm_t != added_t_names:
        raise ValueError(
            f'Generation {gen_idx} library_step.admitted_task {rec_adm_t} != DualLibrary delta {added_t_names}'
        )
    if rec_adm_m != added_m_names:
        raise ValueError(
            f'Generation {gen_idx} library_step.admitted_meta {rec_adm_m} != DualLibrary delta {added_m_names}'
        )

    if cfg.meta_stitch_mode=='mabs_real_v1':
        if cfg.freeze_meta or proposed_t or added_t_names or reverted_t or val_comp is not None or tel.get('added_task')!=[]:
            raise ValueError('invalid meta-only Stitch state')
        if tel.get('budget_rollback'):
            if added_m_names or comp_flag or not guard_ok or guard_reason!='u_budget:library_rollback' or 'real_v1_assay' in tel:
                raise ValueError('invalid meta Stitch rollback')
        elif 'real_v1_assay' in tel:
            if m_rec['promoted_dev_obs']['consistent']<=0:raise ValueError('meta Stitch assay on zero coverage')
            trial=DualLibrary.from_record(tel['trial_library']);checks+=audit_dual_library(tel['trial_library'])
            if trial.task_primitives!=init_lib.task_primitives or trial.meta_primitives[:n_init_m]!=init_lib.meta_primitives or len(trial.meta_primitives)!=n_init_m+1:
                raise ValueError('invalid meta Stitch trial library')
            proposed_m=tuple(p.name for p in trial.meta_primitives[n_init_m:])
            trial_policy=bind_meta_stitch_policy(meta_prom,trial,proposed_m)
            if trial_policy!=Policy.from_record(tel['trial_policy']):raise ValueError('meta Stitch trial policy mismatch')
            assay=tel['real_v1_assay'];checks+=audit_real_v1_assay(assay,assay_banks,meta_prom,meta_prom,trial_policy,init_lib,candidate_lib=trial)
            if guard_ok!=assay['accepted'] or guard_reason!=assay['reason'] or (dual_lib!=trial if guard_ok else dual_lib!=init_lib):
                raise ValueError('meta Stitch admission mismatch')
            if added_m_names!=(proposed_m if guard_ok else ()):
                raise ValueError('meta Stitch library delta mismatch')
        else:
            if added_m_names or comp_flag or not guard_ok or dual_lib!=init_lib or guard_reason not in ('real_v1:skipped_zero_dev_coverage','meta_stitch:no_capacity','meta_stitch:no_candidate'):
                raise ValueError('invalid idle meta Stitch state')
            if (guard_reason=='real_v1:skipped_zero_dev_coverage') != (m_rec['promoted_dev_obs']['consistent']<=0):
                raise ValueError('invalid zero-coverage meta Stitch skip')
        if tuple(tel.get('added_meta',()))!=added_m_names:raise ValueError('meta Stitch telemetry mismatch')
    elif not cfg.use_stitch:
        if (guard_reason != 'stitch_disabled'
                or not guard_ok
                or reverted_t
                or comp_flag
                or proposed_t
                or added_t_names
                or added_m_names
                or val_comp is not None
                or int(tel.get('vm_library_calls', 0)) != 0):
            raise ValueError(f'Generation {gen_idx} violated stitch_disabled short-circuit invariants')
    else:
        if tuple(str(x) for x in tel.get('added_task', ())) != proposed_t:
            raise ValueError(f'Generation {gen_idx} stitch_telemetry.added_task != proposed_task')
        if tuple(str(x) for x in tel.get('added_meta', ())) != added_m_names:
            raise ValueError(f'Generation {gen_idx} stitch_telemetry.added_meta != admitted_meta')

        if proposed_t and cfg.stitch_guard_mode == 'strict_u':
            trial_rec = tel['strict_val_trial_library']
            checks += audit_dual_library(trial_rec)
            trial_lib = DualLibrary.from_record(trial_rec)
            trial_val = tel['strict_val_candidate_obs']
            checks += audit_observational_summary(trial_val,val_b,dual_library=trial_lib)
            re_ok,re_reason,re_comp = check_library_val_guard(trial_val,m_rec['promoted_val_obs'],
                use_occam_gate=cfg.use_occam_gate,min_effort_gain_ratio=cfg.min_effort_gain_ratio,guard_mode='strict_u')
            if re_ok:
                bridge = tel['bridge_comparison']
                checks += audit_observational_summary(bridge['candidate_obs'],bridge_b,dual_library=trial_lib)
                checks += audit_observational_summary(bridge['reference_obs'],bridge_b,dual_library=init_lib)
                if bridge_comparison(bridge['candidate_obs'],bridge['reference_obs'],library=True) != bridge:
                    raise ValueError('strict Stitch bridge mismatch')
                if not bridge['passed']:
                    re_ok,re_reason = False,'val_bridge_strict_regression'
            if (re_ok,re_reason,re_comp.record()) != (guard_ok,guard_reason,dict(val_comp)):
                raise ValueError('strict Stitch gate mismatch')
            if guard_ok and (reverted_t or added_t_names != proposed_t):
                raise ValueError('strict Stitch admission mismatch')
            if not guard_ok and (not reverted_t or added_t_names):
                raise ValueError('strict Stitch rollback mismatch')
            checks += 1
        elif proposed_t:
            if guard_ok:
                if reverted_t or added_t_names != proposed_t:
                    raise ValueError(f'Generation {gen_idx} inconsistent guard_passed=True vs reverted/admitted_task')
                if lib_val_obs is None or val_comp is None:
                    raise ValueError(f'Generation {gen_idx} missing validation_obs/comparison on proposed_task')
                checks += audit_observational_summary(lib_val_obs, val_b, dual_library=dual_lib)
                re_ok, re_reason, re_comp = check_library_val_guard(
                    lib_val_obs,
                    m_rec['promoted_val_obs'],
                    use_occam_gate=cfg.use_occam_gate,
                    min_effort_gain_ratio=cfg.min_effort_gain_ratio,
                )
                if not re_ok or re_reason != guard_reason or re_comp.record() != dict(val_comp):
                    raise ValueError(
                        f'Generation {gen_idx} tampered library validation guard: '
                        f'got ({guard_ok}, {guard_reason!r}) vs exact ({re_ok}, {re_reason!r})'
                    )
                checks += 1
            else:
                if not reverted_t or added_t_names:
                    raise ValueError(f'Generation {gen_idx} guard_passed=False without reverting task primitives')
                re_ok, re_reason = _audit_reverted_val_guard_from_comp(
                    val_comp,
                    m_rec['promoted_val_obs'],
                    use_occam_gate=cfg.use_occam_gate,
                )
                if re_ok or re_reason != guard_reason:
                    raise ValueError(
                        f'Generation {gen_idx} tampered library rollback reason: '
                        f'got ({guard_ok}, {guard_reason!r}) vs exact ({re_ok}, {re_reason!r})'
                    )
                checks += 1
        else:
            if reverted_t or not guard_ok or val_comp is not None:
                raise ValueError(f'Generation {gen_idx} invalid rollback state when proposed_task is empty')
            exp_idle_reason = ('u_budget:library_rollback' if cfg.transactional and tel.get('budget_rollback') else ('meta_only_admitted' if added_m_names else 'no_new_primitives'))
            if guard_reason != exp_idle_reason:
                raise ValueError(
                    f'Generation {gen_idx} guard_reason {guard_reason!r} != {exp_idle_reason!r}'
                )

    expected_bound_pol = (bind_meta_stitch_policy(meta_prom,dual_lib,added_m_names) if cfg.meta_stitch_mode=='mabs_real_v1' and added_m_names
                          else dual_lib.bind_policy(meta_prom, compress=cfg.use_stitch and not tel.get("budget_rollback", False)))
    if pol != expected_bound_pol:
        raise ValueError(f'Generation {gen_idx} final policy disagrees with deterministic bind_policy output')

    replay_arena = BundleQuotientArena(extra_ops=dual_lib.meta_extra_ops)
    if not are_policies_equivalent(inc_pol, meta_inc, arena=replay_arena):
        raise ValueError(f'Generation {gen_idx} incumbent_policy not equivalent to meta_search.incumbent')
    if not are_policies_equivalent(pol, meta_prom, arena=replay_arena):
        raise ValueError(f'Generation {gen_idx} final policy violated universal equivalence with meta_search.promoted')

    actual_comp = ast_nodes(pol.body) < ast_nodes(meta_prom.body)
    if comp_flag != actual_comp:
        raise ValueError(f'Generation {gen_idx} compressed_policy={comp_flag} disagrees with AST node counts')
    checks += 2

    if list(lib_step.get('archive_ids', ())) != [p.key for p in arch]:
        raise ValueError(f'Generation {gen_idx} library_step.archive_ids disagrees with policy_archive')
    if len(arch) > cfg.max_archive_size:
        raise ValueError(f'Generation {gen_idx} policy_archive size {len(arch)} > {cfg.max_archive_size}')

    dedup_arena = BundleQuotientArena(extra_ops=dual_lib.meta_extra_ops)
    arch_sigs = [universal_signature(p, arena=dedup_arena) for p in arch]
    if len(set(arch_sigs)) != len(arch_sigs):
        raise ValueError(f'Generation {gen_idx} policy_archive contains duplicate universal CEGAR clones')
    for idx_a, p_arch in enumerate(arch):
        if p_arch != dual_lib.bind_policy(p_arch, compress=cfg.use_stitch):
            raise ValueError(f'Generation {gen_idx} policy_archive[{idx_a}] not bound/compressed under dual_library')
    checks += len(arch)

    lib_corp_sz = _strict_int(lib_step.get('dev_corpus_size'), 'library_step.dev_corpus_size')
    if not (0 <= lib_corp_sz <= cfg.max_corpus_size) or len(corp) > cfg.max_corpus_size:
        raise ValueError(f'Generation {gen_idx} dev_corpus exceeded max_corpus_size {cfg.max_corpus_size}')
    if not added_t_names and len(corp) != lib_corp_sz:
        raise ValueError(f'Generation {gen_idx} dev_corpus length {len(corp)} != library_step.dev_corpus_size {lib_corp_sz}')
    if len(set(corp)) != len(corp):
        raise ValueError(f'Generation {gen_idx} dev_corpus contains duplicate ASTs')
    for c_term in corp:
        if not is_ground_term(c_term) or not isinstance(c_term, tuple) or ast_nodes(c_term) < 3:
            raise ValueError(f'Invalid AST in generation {gen_idx} dev_corpus: {c_term!r}')
        CircuitDAG.from_ast(c_term, extra_defs=dual_lib.task_extra_defs)
        checks += 1

    dev_obs = rec['development_obs']
    val_obs = rec['validation_obs']
    if require_dev_traces and not isinstance(dev_obs.get('traces'), dict):
        raise ValueError(f'Generation {gen_idx} development_obs missing required search traces')

    checks += audit_observational_summary(dev_obs, dev_b, dual_library=dual_lib)
    checks += audit_observational_summary(val_obs, val_b, dual_library=dual_lib)
    _verify_synced_obs_metadata(dev_obs, pol, dual_lib, f'generations[{gen_idx}].development_obs')
    _verify_synced_obs_metadata(val_obs, pol, dual_lib, f'generations[{gen_idx}].validation_obs')

    if not added_t_names:
        prom_dev_rows = [strip_timing_fields(r) for r in m_rec['promoted_dev_obs']['rows']]
        final_dev_rows = [strip_timing_fields(r) for r in dev_obs['rows']]
        if final_dev_rows != prom_dev_rows:
            raise ValueError(
                f'Generation {gen_idx} development_obs rows diverged from meta_search.promoted_dev_obs without new task primitives'
            )
        ref_v_source = lib_val_obs if lib_val_obs is not None else m_rec['promoted_val_obs']
        if [strip_timing_fields(r) for r in val_obs['rows']] != [strip_timing_fields(r) for r in ref_v_source['rows']]:
            raise ValueError(
                f'Generation {gen_idx} validation_obs rows diverged from library_step/meta_search validation summary'
            )

    net_delta = classify_policy_delta(pol, inc_pol, arena=replay_arena)
    expected_cids_shared = universal_signature(pol, arena=replay_arena)
    expected_cids_fresh = (0,) * BUNDLE_ARITY

    meta_acc = _strict_bool(m_rec['accepted'], 'meta_search.accepted')
    if meta_acc and net_delta.kind == 'identical':
        raise ValueError(f'Generation {gen_idx} meta_search accepted=True on identical final policy')
    if not meta_acc and net_delta.kind != 'identical':
        raise ValueError(f'Generation {gen_idx} meta_search accepted=False while final policy changed class')

    if meta_acc:
        exp_acc = True
        exp_kind = net_delta.kind
        exp_slots = net_delta.changed_slots
        exp_reason = (
            f'{m_rec["promotion_reason"]}+mabs_compressed'
            if comp_flag else str(m_rec['promotion_reason'])
        )
    elif comp_flag:
        exp_acc = True
        exp_kind = 'library_compressed'
        exp_slots = ()
        exp_reason = (
            f'mabs_policy_compression:{",".join(added_m_names)}'
            if added_m_names else 'mabs_policy_compression'
        )
    else:
        exp_acc = False
        exp_kind = 'none'
        exp_slots = ()
        exp_reason = str(m_rec['promotion_reason'])

    if (lin.accepted != exp_acc
            or lin.promotion_kind != exp_kind
            or lin.changed_slots != exp_slots
            or lin.promotion_reason != exp_reason):
        raise ValueError(
            f'Generation {gen_idx} tampered lineage_entry: got '
            f'({lin.accepted}, {lin.promotion_kind!r}, {lin.changed_slots}, {lin.promotion_reason!r}) '
            f'!= exact ({exp_acc}, {exp_kind!r}, {exp_slots}, {exp_reason!r})'
        )
    if lin.policy_nodes != ast_nodes(pol.body):
        raise ValueError(f'Generation {gen_idx} lineage_entry.policy_nodes mismatch')
    if lin.task_primitives != tuple(p.name for p in dual_lib.task_primitives):
        raise ValueError(f'Generation {gen_idx} lineage_entry.task_primitives mismatch')
    if lin.meta_primitives != tuple(p.name for p in dual_lib.meta_primitives):
        raise ValueError(f'Generation {gen_idx} lineage_entry.meta_primitives mismatch')
    if lin.universal_cids not in (expected_cids_shared, expected_cids_fresh):
        raise ValueError(
            f'Generation {gen_idx} tampered lineage_entry.universal_cids: '
            f'{lin.universal_cids} not in {(expected_cids_shared, expected_cids_fresh)}'
        )
    checks += 2

    if holdout_eval:
        held_sum = rec['held']
        trans_sum = rec['transfer']
        _verify_synced_obs_metadata(held_sum, pol, dual_lib, f'generations[{gen_idx}].held')
        _verify_synced_obs_metadata(trans_sum, pol, dual_lib, f'generations[{gen_idx}].transfer')
        if int(held_sum['total_expansions']) > cfg.task_budget * len(held_b):
            raise ValueError(f'Generation {gen_idx} held evaluation exceeded task_budget')
        if int(trans_sum['total_expansions']) > cfg.transfer_budget * len(trans_b):
            raise ValueError(f'Generation {gen_idx} transfer evaluation exceeded transfer_budget')
        checks += audit_evaluation(held_sum, held_b, dual_library=dual_lib)
        checks += audit_evaluation(trans_sum, trans_b, dual_library=dual_lib)

    return checks


def audit_campaign(
    campaign_or_record,
    *,
    task_banks_by_gen=None,
    held_bank=None,
    transfer_bank=None,
    require_dev_traces=True,
    require_baselines=None,
):
    """Independently audit a complete `CampaignResult` or JSON `dict` campaign artifact end-to-end."""
    _strict_bool(require_dev_traces, 'require_dev_traces')
    if require_baselines is not None:
        _strict_bool(require_baselines, 'require_baselines')
    if (held_bank is None) != (transfer_bank is None):
        raise ValueError('held_bank and transfer_bank must both be provided or both be None')

    raw_rec = (
        campaign_or_record.record()
        if isinstance(campaign_or_record, CampaignResult)
        else campaign_or_record
    )
    if not isinstance(raw_rec, dict):
        raise ValueError('audit_campaign requires a CampaignResult or dict record')

    camp = CampaignResult.from_record(raw_rec)
    cfg = camp.config
    recomputed_digest = compute_lineage_digest(raw_rec)
    if camp.lineage_digest != recomputed_digest:
        raise ValueError(
            f'Campaign lineage_digest mismatch: {camp.lineage_digest} != {recomputed_digest}'
        )
    checks = 2

    checks += audit_dual_library(raw_rec['initial_library'])
    checks += audit_dual_library(raw_rec['final_library'])

    if camp.initial_policy != camp.initial_library.bind_policy(camp.initial_policy, compress=False):
        raise ValueError('Campaign initial_policy is not bound to initial_library')

    seed_lin = camp.lineage[0]
    seed_arena = BundleQuotientArena(extra_ops=camp.initial_library.meta_extra_ops)
    exp_seed_cids = universal_signature(camp.initial_policy, arena=seed_arena)
    exp_fresh_cids = (0,) * BUNDLE_ARITY
    if seed_lin.policy_nodes != ast_nodes(camp.initial_policy.body):
        raise ValueError('Seed lineage policy_nodes disagrees with initial_policy')
    if seed_lin.universal_cids not in (exp_seed_cids, exp_fresh_cids):
        raise ValueError(f'Tampered seed lineage universal_cids: {seed_lin.universal_cids}')
    checks += 2

    gen_banks = _normalize_campaign_banks_by_gen(task_banks_by_gen, cfg.generations)
    learning_by_gen = []
    all_train_ids = set()
    all_train_tts = set()

    for g in range(cfg.generations):
        dev_g, val_g = _resolve_learning_banks(g, cfg, task_banks=gen_banks[g])
        _verify_learning_bank_hygiene(dev_g, val_g, cfg)
        learning_by_gen.append((dev_g, val_g))
        for t in dev_g + val_g:
            all_train_ids.add(str(t['id']))
            if 'expected' in t and int(t['width']) == cfg.width:
                all_train_tts.add(tuple(int(b) for b in t['expected']))
        checks += len(dev_g) + len(val_g)

    if camp.holdout_evaluated:
        canonical_held = None
        canonical_trans = None
        for g in range(cfg.generations):
            dev_g, val_g = learning_by_gen[g]
            held_g, trans_g = _resolve_holdout_banks(
                g,
                cfg,
                dev_bank=dev_g,
                val_bank=val_g,
                task_banks=gen_banks[g],
                held_bank=held_bank,
                transfer_bank=transfer_bank,
            )
            if g == 0:
                canonical_held, canonical_trans = held_g, trans_g
            elif held_g != canonical_held or trans_g != canonical_trans:
                raise ValueError(f'Non-constant holdout banks across generations at g={g}')

        held_tts = {tuple(int(b) for b in t['expected']) for t in canonical_held}
        if not held_tts.isdisjoint(all_train_tts):
            raise ValueError(
                'Truth-table contamination: held_bank shares expected function with development/validation across campaign'
            )
        holdout_ids = {str(t['id']) for t in canonical_held + canonical_trans}
        if not holdout_ids.isdisjoint(all_train_ids):
            raise ValueError('Task ID collision between holdouts and learning splits across campaign')

        exp_held_ids = tuple(str(t['id']) for t in canonical_held)
        exp_trans_ids = tuple(str(t['id']) for t in canonical_trans)
        if camp.held_ids != exp_held_ids:
            raise ValueError(f'Seed held task IDs {camp.held_ids} != {exp_held_ids}')
        if camp.transfer_ids != exp_trans_ids:
            raise ValueError(f'Seed transfer task IDs {camp.transfer_ids} != {exp_trans_ids}')

        _verify_synced_obs_metadata(
            camp.seed_held_summary, camp.initial_policy, camp.initial_library, 'seed_held'
        )
        _verify_synced_obs_metadata(
            camp.seed_transfer_summary, camp.initial_policy, camp.initial_library, 'seed_transfer'
        )
        if int(camp.seed_held_summary['total_expansions']) > cfg.task_budget * len(canonical_held):
            raise ValueError('seed_held evaluation exceeded task_budget')
        if int(camp.seed_transfer_summary['total_expansions']) > cfg.transfer_budget * len(canonical_trans):
            raise ValueError('seed_transfer evaluation exceeded transfer_budget')

        checks += audit_evaluation(
            camp.seed_held_summary, canonical_held, dual_library=camp.initial_library
        )
        checks += audit_evaluation(
            camp.seed_transfer_summary, canonical_trans, dual_library=camp.initial_library
        )
    else:
        canonical_held = None
        canonical_trans = None
        if require_baselines:
            raise ValueError('require_baselines=True cannot hold when holdout_evaluated=False')

    cur_pol = camp.initial_policy
    cur_lib = camp.initial_library
    gen_records = raw_rec['generations']
    escape_tried=[]

    for g in range(cfg.generations):
        dev_g, val_g = learning_by_gen[g]
        checks += audit_generation(
            gen_records[g],
            expected_generation=g,
            expected_config=cfg,
            expected_incumbent=cur_pol,
            expected_initial_library=cur_lib,
            development_bank=dev_g,
            validation_bank=val_g,
            held_bank=canonical_held,
            transfer_bank=canonical_trans,
            require_dev_traces=require_dev_traces,
        )
        if cfg.escape_mode!='off':
            tel=gen_records[g]['meta_search']['escape_telemetry']
            if tel['tried_sigs_before']!=escape_tried:raise ValueError('escape campaign memory mismatch')
            escape_tried=tel['tried_sigs_after']
            if cfg.meta_stitch_mode!='off' and gen_records[g]['library_step']['admitted_meta']:escape_tried=[]
        v_g = _extract_generation_view(gen_records[g], expected_gen=g)
        if v_g['lineage_entry'] != camp.lineage[g + 1]:
            raise ValueError(f'Generation {g} lineage_entry disagrees with campaign lineage[{g + 1}]')
        cur_pol = v_g['policy']
        cur_lib = v_g['dual_library']

    if camp.final_policy != cur_pol or camp.final_library != cur_lib:
        raise ValueError('Final campaign policy/library disagrees with final generation output')

    final_arena = BundleQuotientArena(extra_ops=camp.final_library.meta_extra_ops)
    final_arch_sigs = [universal_signature(p, arena=final_arena) for p in camp.final_archive]
    if len(set(final_arch_sigs)) != len(final_arch_sigs):
        raise ValueError('Campaign final_archive contains duplicate universal CEGAR clones')
    for term_c in camp.final_dev_corpus:
        CircuitDAG.from_ast(term_c, extra_defs=camp.final_library.task_extra_defs)
        checks += 1

    if require_baselines is True and camp.holdout_baselines is None:
        raise ValueError('Campaign record missing required holdout_baselines')

    if camp.holdout_baselines is not None:
        if camp.holdout_baselines.max_depth != cfg.task_max_depth:
            raise ValueError(
                f'HoldoutBaselineSuite max_depth {camp.holdout_baselines.max_depth} '
                f'!= config.task_max_depth {cfg.task_max_depth}'
            )
        checks += audit_holdout_baselines(
            raw_rec['holdout_baselines'],
            canonical_held,
            canonical_trans,
            dual_library=camp.final_library,
        )
        expected_b_cmp = camp.holdout_baselines.compare_against(
            camp.final_held_summary, camp.final_transfer_summary
        )
        if raw_rec.get('baseline_comparison') is not None and dict(raw_rec['baseline_comparison']) != expected_b_cmp:
            raise ValueError('Tampered baseline_comparison in CampaignResult record')
        checks += 1

    return checks
