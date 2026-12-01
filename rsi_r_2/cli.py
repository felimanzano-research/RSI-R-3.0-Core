"""Controlled ablation matrix, portable CLI, and autonomous selftest for RSI-R-2.0 (Subpoint 4.4)."""
import argparse
import ast
from collections import deque
import copy
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from policy import ANCESTOR, Policy
from stitch import DualLibrary, EMPTY_LIBRARY
from rsi import ABLATION_PRESETS, RSIConfig
from campaign import (
    CampaignResult, audit_campaign, compute_lineage_digest,
    paired_holdout_delta, run_campaign, strip_timing_fields,
)

ABLATION_FLAG_KEYS = frozenset((
    'ablation_name',
    'use_cegar',
    'use_stitch',
    'use_hindsight',
    'use_occam_gate',
    'allow_meta_queue',
    'allow_second_order',
))

ABLATION_SCHEMA_VERSION = 'rsi_r_2.ablation_matrix.v1'

ISOLATED_SYNTH_MODULES = (
    'reachability', 'search', 'policy', 'stitch',
    'tasks', 'hindsight', 'meta_search', 'rsi',
)

LEGACY_FORBIDDEN_TOKENS = (
    't' + '08_', 's' + '08_', 'bundle' + '09', 'bundle' + '10',
    'policy' + '08', 'tasks' + '08', 'rsi' + '08', 'rsi' + '10',
)

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2


class _CLIArgumentError(Exception):
    """Raised on invalid CLI arguments so `main` exits cleanly with `EXIT_USAGE`."""


class _StrictArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise _CLIArgumentError(message)


def _strict_int(val, name):
    if type(val) is bool or not isinstance(val, int):
        raise ValueError(f'{name} must be a strict int, got {val!r}')
    return int(val)


def _strict_bool(val, name):
    if type(val) is not bool:
        raise ValueError(f'{name} must be a bool, got {val!r}')
    return val


def _is_sha256_hex(val):
    return (
        isinstance(val, str)
        and len(val) == 64
        and all(ch in '0123456789abcdef' for ch in val)
    )


def _normalize_presets(presets):
    if isinstance(presets, str):
        raise ValueError('presets must be a sequence of preset names, not a bare string')
    seq = tuple(str(p) for p in presets)
    if not seq:
        raise ValueError('presets must be non-empty')
    seen = set()
    for p in seq:
        if p not in ABLATION_PRESETS:
            raise ValueError(
                f'Unknown ablation preset {p!r}; expected one of {ABLATION_PRESETS}'
            )
        if p in seen:
            raise ValueError(f'Duplicate ablation preset {p!r} in presets')
        seen.add(p)
    return seq


def _shared_config_kwargs(cfg):
    cfg_obj = RSIConfig.from_record(cfg)
    return {
        k: v for k, v in cfg_obj.record().items()
        if k not in ABLATION_FLAG_KEYS
    }


def _canonical_base_config(cfg):
    return RSIConfig.for_ablation('full', **_shared_config_kwargs(cfg))


def _expected_preset_config(base_cfg, preset):
    return RSIConfig.for_ablation(preset, **_shared_config_kwargs(base_cfg))


def _build_preset_comparison(cand_camp, ref_camp, preset, reference_preset):
    cand_m = cand_camp.summary_metrics()
    ref_m = ref_camp.summary_metrics()
    he = cand_camp.holdout_evaluated
    return dict(
        preset=preset,
        reference_preset=reference_preset,
        is_reference=(preset == reference_preset),
        cand_lineage_digest=cand_camp.lineage_digest,
        ref_lineage_digest=ref_camp.lineage_digest,
        delta_accepted_generations=int(cand_m['accepted_generations']) - int(ref_m['accepted_generations']),
        delta_first_order_promotions=int(cand_m['first_order_promotions']) - int(ref_m['first_order_promotions']),
        delta_second_order_promotions=int(cand_m['second_order_promotions']) - int(ref_m['second_order_promotions']),
        delta_final_policy_nodes=int(cand_m['final_policy_nodes']) - int(ref_m['final_policy_nodes']),
        delta_final_task_primitives=int(cand_m['final_task_primitives']) - int(ref_m['final_task_primitives']),
        delta_final_meta_primitives=int(cand_m['final_meta_primitives']) - int(ref_m['final_meta_primitives']),
        held_vs_reference=(
            None if not he
            else paired_holdout_delta(cand_camp.final_held_summary, ref_camp.final_held_summary)
        ),
        transfer_vs_reference=(
            None if not he
            else paired_holdout_delta(cand_camp.final_transfer_summary, ref_camp.final_transfer_summary)
        ),
    )


def compute_ablation_digest(
    matrix_or_record=None,
    *,
    base_config=None,
    presets=None,
    reference_preset=None,
    initial_policy=None,
    initial_library=None,
    campaigns=None,
    summary_table=None,
    comparisons_vs_reference=None,
):
    """Compute canonical timing-independent 64-hex SHA-256 fingerprint of an ablation matrix."""
    if matrix_or_record is not None:
        if any(
            x is not None for x in (
                base_config, presets, reference_preset, initial_policy,
                initial_library, campaigns, summary_table, comparisons_vs_reference,
            )
        ):
            raise ValueError(
                'Pass either matrix_or_record OR keyword components to compute_ablation_digest'
            )
        if isinstance(matrix_or_record, AblationMatrixResult):
            src = matrix_or_record._digest_source_dict()
        elif isinstance(matrix_or_record, dict):
            p_seq = _normalize_presets(matrix_or_record['presets'])
            raw_camps = matrix_or_record['campaigns']
            if not isinstance(raw_camps, dict) or set(raw_camps.keys()) != set(p_seq):
                raise ValueError('Ablation matrix campaigns keys do not match presets')
            src = dict(
                schema_version=ABLATION_SCHEMA_VERSION,
                base_config=_canonical_base_config(matrix_or_record['base_config']).record(),
                presets=list(p_seq),
                reference_preset=str(matrix_or_record['reference_preset']),
                holdout_evaluated=_strict_bool(
                    matrix_or_record['holdout_evaluated'], 'holdout_evaluated'
                ),
                initial_policy=matrix_or_record['initial_policy'],
                initial_library=matrix_or_record['initial_library'],
                campaigns={p: raw_camps[p] for p in p_seq},
                summary_table={p: matrix_or_record['summary_table'][p] for p in p_seq},
                comparisons_vs_reference={
                    p: matrix_or_record['comparisons_vs_reference'][p] for p in p_seq
                },
            )
        else:
            raise ValueError(
                f'Unsupported matrix_or_record in compute_ablation_digest: {type(matrix_or_record)!r}'
            )
    else:
        if base_config is None or presets is None or campaigns is None:
            raise ValueError('compute_ablation_digest requires base_config, presets, and campaigns')
        p_seq = _normalize_presets(presets)
        ref_p = ('full' if 'full' in p_seq else p_seq[0]) if reference_preset is None else str(reference_preset)
        if ref_p not in p_seq:
            raise ValueError(f'reference_preset {ref_p!r} must be one of {p_seq}')
        b_cfg = _canonical_base_config(base_config)
        init_lib_obj = EMPTY_LIBRARY if initial_library is None else (
            initial_library if isinstance(initial_library, DualLibrary)
            else DualLibrary.from_record(initial_library)
        )
        init_pol_obj = ANCESTOR if initial_policy is None else (
            initial_policy if isinstance(initial_policy, Policy)
            else Policy.from_record(initial_policy, fallback_extra_ops=init_lib_obj.meta_extra_ops)
        )
        init_pol_obj = init_lib_obj.bind_policy(init_pol_obj, compress=False)
        camp_objs = {p: CampaignResult.from_record(campaigns[p]) for p in p_seq}
        he = camp_objs[p_seq[0]].holdout_evaluated
        s_tab = (
            {p: camp_objs[p].summary_metrics() for p in p_seq}
            if summary_table is None else {p: dict(summary_table[p]) for p in p_seq}
        )
        c_tab = (
            {p: _build_preset_comparison(camp_objs[p], camp_objs[ref_p], p, ref_p) for p in p_seq}
            if comparisons_vs_reference is None
            else {p: dict(comparisons_vs_reference[p]) for p in p_seq}
        )
        src = dict(
            schema_version=ABLATION_SCHEMA_VERSION,
            base_config=b_cfg.record(),
            presets=list(p_seq),
            reference_preset=ref_p,
            holdout_evaluated=he,
            initial_policy=init_pol_obj.record(),
            initial_library=init_lib_obj.record(),
            campaigns={p: camp_objs[p].record() for p in p_seq},
            summary_table=s_tab,
            comparisons_vs_reference=c_tab,
        )
    canonical = strip_timing_fields(src)
    serialized = json.dumps(canonical, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(serialized.encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class AblationMatrixResult:
    """Immutable ceteris-paribus multi-preset RSI-R-2.0 ablation matrix artifact."""
    base_config: RSIConfig
    presets: tuple
    reference_preset: str
    initial_policy: Policy
    initial_library: DualLibrary
    campaigns: dict
    summary_table: object = None
    comparisons_vs_reference: object = None
    matrix_digest: object = None
    cpu_ns: int = 0

    def __post_init__(self):
        if not isinstance(self.base_config, RSIConfig):
            raise ValueError('base_config must be an RSIConfig instance')
        canon_base = _canonical_base_config(self.base_config)
        object.__setattr__(self, 'base_config', canon_base)

        p_seq = _normalize_presets(self.presets)
        object.__setattr__(self, 'presets', p_seq)

        if not isinstance(self.reference_preset, str) or self.reference_preset not in p_seq:
            raise ValueError(f'reference_preset {self.reference_preset!r} must belong to presets {p_seq}')

        if not isinstance(self.initial_library, DualLibrary):
            raise ValueError('initial_library must be a DualLibrary instance')
        if not isinstance(self.initial_policy, Policy):
            raise ValueError('initial_policy must be a Policy instance')
        bound_init = self.initial_library.bind_policy(self.initial_policy, compress=False)
        object.__setattr__(self, 'initial_policy', bound_init)

        if not isinstance(self.campaigns, dict) or set(self.campaigns.keys()) != set(p_seq):
            raise ValueError(f'campaigns must map exact presets {p_seq}')

        norm_camps = {}
        first_camp = None
        first_gen_bank_ids = None
        first_seed_held_clean = None
        first_seed_trans_clean = None

        for p in p_seq:
            camp = CampaignResult.from_record(self.campaigns[p])
            exp_cfg = _expected_preset_config(canon_base, p)
            if camp.config != exp_cfg:
                raise ValueError(
                    f'Ablation cell {p!r} config violates ceteris-paribus or preset flags: '
                    f'{camp.config} != {exp_cfg}'
                )
            if camp.initial_library != self.initial_library:
                raise ValueError(f'Ablation cell {p!r} initial_library disagrees with matrix initial_library')
            if camp.initial_policy != bound_init:
                raise ValueError(f'Ablation cell {p!r} initial_policy disagrees with matrix initial_policy')

            camp_rec = camp.record()
            gen_bids = tuple(
                (tuple(g_rec['bank_ids']['development']), tuple(g_rec['bank_ids']['validation']))
                for g_rec in camp_rec['generations']
            )
            if first_camp is None:
                first_camp = camp
                first_gen_bank_ids = gen_bids
                if camp.holdout_evaluated:
                    first_seed_held_clean = strip_timing_fields(camp.seed_held_summary)
                    first_seed_trans_clean = strip_timing_fields(camp.seed_transfer_summary)
            else:
                if camp.holdout_evaluated != first_camp.holdout_evaluated:
                    raise ValueError(f'Ablation cell {p!r} holdout_evaluated parity mismatch')
                if gen_bids != first_gen_bank_ids:
                    raise ValueError(f'Ablation cell {p!r} development/validation bank_ids differ across presets')
                if camp.holdout_evaluated:
                    if camp.held_ids != first_camp.held_ids or camp.transfer_ids != first_camp.transfer_ids:
                        raise ValueError(f'Ablation cell {p!r} held/transfer bank_ids differ across presets')
                    if (strip_timing_fields(camp.seed_held_summary) != first_seed_held_clean
                            or strip_timing_fields(camp.seed_transfer_summary) != first_seed_trans_clean):
                        raise ValueError(f'Ablation cell {p!r} g=-1 seed holdout summaries differ across presets')
                if (camp.holdout_baselines is None) != (first_camp.holdout_baselines is None):
                    raise ValueError(f'Ablation cell {p!r} holdout_baselines presence differs across presets')
            norm_camps[p] = camp

        object.__setattr__(self, 'campaigns', norm_camps)

        expected_summary = {p: norm_camps[p].summary_metrics() for p in p_seq}
        if self.summary_table is not None:
            if not isinstance(self.summary_table, dict) or set(self.summary_table.keys()) != set(p_seq):
                raise ValueError('summary_table keys mismatch presets')
            if {p: dict(self.summary_table[p]) for p in p_seq} != expected_summary:
                raise ValueError('Tampered or mismatched summary_table in AblationMatrixResult')
        object.__setattr__(self, 'summary_table', expected_summary)

        ref_camp = norm_camps[self.reference_preset]
        expected_cmps = {
            p: _build_preset_comparison(norm_camps[p], ref_camp, p, self.reference_preset)
            for p in p_seq
        }
        if self.comparisons_vs_reference is not None:
            if (not isinstance(self.comparisons_vs_reference, dict)
                    or set(self.comparisons_vs_reference.keys()) != set(p_seq)):
                raise ValueError('comparisons_vs_reference keys mismatch presets')
            if {p: dict(self.comparisons_vs_reference[p]) for p in p_seq} != expected_cmps:
                raise ValueError('Tampered or mismatched comparisons_vs_reference in AblationMatrixResult')
        object.__setattr__(self, 'comparisons_vs_reference', expected_cmps)

        cpu = _strict_int(self.cpu_ns, 'cpu_ns')
        if cpu < 0:
            raise ValueError('cpu_ns must be >= 0')
        object.__setattr__(self, 'cpu_ns', cpu)

        expected_digest = compute_ablation_digest(self)
        if self.matrix_digest is None:
            object.__setattr__(self, 'matrix_digest', expected_digest)
        elif not _is_sha256_hex(self.matrix_digest) or self.matrix_digest != expected_digest:
            raise ValueError(f'Tampered or mismatched matrix_digest: {self.matrix_digest} != {expected_digest}')

    @property
    def holdout_evaluated(self):
        return self.campaigns[self.presets[0]].holdout_evaluated

    def _digest_source_dict(self):
        return dict(
            schema_version=ABLATION_SCHEMA_VERSION,
            base_config=self.base_config.record(),
            presets=list(self.presets),
            reference_preset=self.reference_preset,
            holdout_evaluated=self.holdout_evaluated,
            initial_policy=self.initial_policy.record(),
            initial_library=self.initial_library.record(),
            campaigns={p: self.campaigns[p].record() for p in self.presets},
            summary_table=copy.deepcopy(self.summary_table),
            comparisons_vs_reference=copy.deepcopy(self.comparisons_vs_reference),
        )

    def record(self):
        return dict(
            schema_version=ABLATION_SCHEMA_VERSION,
            matrix_digest=self.matrix_digest,
            base_config=self.base_config.record(),
            presets=list(self.presets),
            reference_preset=self.reference_preset,
            holdout_evaluated=self.holdout_evaluated,
            initial_policy=self.initial_policy.record(),
            initial_library=self.initial_library.record(),
            campaigns={p: self.campaigns[p].record() for p in self.presets},
            summary_table=copy.deepcopy(self.summary_table),
            comparisons_vs_reference=copy.deepcopy(self.comparisons_vs_reference),
            cpu_ns=self.cpu_ns,
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        if not isinstance(rec, dict):
            raise ValueError('AblationMatrixResult record must be a dict')
        if 'schema_version' in rec and rec['schema_version'] != ABLATION_SCHEMA_VERSION:
            raise ValueError(f'Unsupported ablation matrix schema_version {rec["schema_version"]!r}')
        if 'matrix_digest' not in rec or rec['matrix_digest'] is None:
            raise ValueError('AblationMatrixResult record requires a non-null matrix_digest')
        b_cfg = RSIConfig.from_record(rec['base_config'])
        p_seq = _normalize_presets(rec['presets'])
        init_lib = DualLibrary.from_record(rec['initial_library'])
        init_pol = Policy.from_record(rec['initial_policy'], fallback_extra_ops=init_lib.meta_extra_ops)
        raw_camps = rec['campaigns']
        if not isinstance(raw_camps, dict) or set(raw_camps.keys()) != set(p_seq):
            raise ValueError('AblationMatrixResult record campaigns keys do not match presets')
        inst = cls(
            base_config=b_cfg,
            presets=p_seq,
            reference_preset=str(rec['reference_preset']),
            initial_policy=init_pol,
            initial_library=init_lib,
            campaigns={p: CampaignResult.from_record(raw_camps[p]) for p in p_seq},
            summary_table=rec.get('summary_table'),
            comparisons_vs_reference=rec.get('comparisons_vs_reference'),
            matrix_digest=rec['matrix_digest'],
            cpu_ns=rec.get('cpu_ns', 0),
        )
        if 'holdout_evaluated' in rec:
            if _strict_bool(rec['holdout_evaluated'], 'holdout_evaluated') != inst.holdout_evaluated:
                raise ValueError('Top-level holdout_evaluated disagrees with ablation campaigns')
        return inst


def is_ablation_matrix_record(rec):
    """Return `True` iff `rec` is a serialized `AblationMatrixResult` JSON dictionary."""
    return (
        isinstance(rec, dict)
        and ('matrix_digest' in rec or rec.get('schema_version') == ABLATION_SCHEMA_VERSION)
        and 'campaigns' in rec
        and 'presets' in rec
    )


def run_ablation_matrix(
    config=None,
    *,
    presets=ABLATION_PRESETS,
    reference_preset=None,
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
):
    """Execute a controlled ceteris-paribus ablation matrix across `presets`."""
    start_ns = time.process_time_ns()
    check()
    p_seq = _normalize_presets(presets)
    ref_p = ('full' if 'full' in p_seq else p_seq[0]) if reference_preset is None else str(reference_preset)
    if ref_p not in p_seq:
        raise ValueError(f'reference_preset {ref_p!r} must belong to presets {p_seq}')
    raw_cfg = RSIConfig() if config is None else RSIConfig.from_record(config)
    base_cfg = _canonical_base_config(raw_cfg)
    if not isinstance(initial_policy, Policy):
        raise ValueError('initial_policy must be a Policy instance')
    init_lib = base_cfg.make_empty_library() if initial_library is None else initial_library
    if not isinstance(init_lib, DualLibrary):
        raise ValueError('initial_library must be a DualLibrary instance or None')
    bound_init = init_lib.bind_policy(initial_policy, compress=False)

    campaigns = {}
    for preset in p_seq:
        check()
        campaigns[preset] = run_campaign(
            _expected_preset_config(base_cfg, preset),
            initial_policy=bound_init,
            initial_library=init_lib,
            initial_archive=initial_archive,
            initial_dev_corpus=initial_dev_corpus,
            task_banks_by_gen=task_banks_by_gen,
            held_bank=held_bank,
            transfer_bank=transfer_bank,
            evaluate_holdout=evaluate_holdout,
            include_baselines=include_baselines,
            baseline_max_nodes=baseline_max_nodes,
            baseline_max_gates=baseline_max_gates,
            held_bu_budget=held_bu_budget,
            transfer_bu_budget=transfer_bu_budget,
            held_dag_budget=held_dag_budget,
            transfer_dag_budget=transfer_dag_budget,
            check=check,
        )

    return AblationMatrixResult(
        base_config=base_cfg,
        presets=p_seq,
        reference_preset=ref_p,
        initial_policy=bound_init,
        initial_library=init_lib,
        campaigns=campaigns,
        cpu_ns=time.process_time_ns() - start_ns,
    )


def audit_ablation_matrix(
    matrix_or_record,
    *,
    task_banks_by_gen=None,
    held_bank=None,
    transfer_bank=None,
    require_dev_traces=True,
    require_baselines=None,
):
    """Independently verify an `AblationMatrixResult` or JSON `dict` across all cells."""
    _strict_bool(require_dev_traces, 'require_dev_traces')
    if require_baselines is not None:
        _strict_bool(require_baselines, 'require_baselines')
    if (held_bank is None) != (transfer_bank is None):
        raise ValueError('held_bank and transfer_bank must both be provided or both be None')
    raw_rec = (
        matrix_or_record.record()
        if isinstance(matrix_or_record, AblationMatrixResult)
        else matrix_or_record
    )
    if not isinstance(raw_rec, dict):
        raise ValueError('audit_ablation_matrix requires an AblationMatrixResult or dict record')
    mat = AblationMatrixResult.from_record(raw_rec)
    recomputed_digest = compute_ablation_digest(raw_rec)
    if mat.matrix_digest != recomputed_digest:
        raise ValueError(f'Ablation matrix_digest mismatch: {mat.matrix_digest} != {recomputed_digest}')
    checks = 2
    for preset in mat.presets:
        checks += audit_campaign(
            raw_rec['campaigns'][preset],
            task_banks_by_gen=task_banks_by_gen,
            held_bank=held_bank,
            transfer_bank=transfer_bank,
            require_dev_traces=require_dev_traces,
            require_baselines=require_baselines,
        )
    return checks


def verify_package_architecture(pkg_root=None):
    """Verify acyclic DAG (Kahn), stdlib-only imports, zero hardcoded paths, and baseline isolation."""
    root = Path(__file__).resolve().parent if pkg_root is None else Path(pkg_root).resolve()
    py_files = sorted(root.glob('*.py'))
    if not py_files:
        raise ValueError(f'No Python modules found in {root}')
    local_stems = {p.stem for p in py_files}
    stdlib = set(sys.stdlib_module_names)
    hardcoded_home = chr(47) + chr(104) + chr(111) + chr(109) + chr(101) + chr(47)

    adj = {s: set() for s in local_stems}
    in_deg = {s: 0 for s in local_stems}
    deps_map = {}

    for fpath in py_files:
        stem = fpath.stem
        src = fpath.read_text(encoding='utf-8')
        if hardcoded_home in src:
            raise ValueError(f'Hardcoded host home path detected in {fpath.name}')
        for tok in LEGACY_FORBIDDEN_TOKENS:
            if tok in src:
                raise ValueError(f'Legacy token {tok!r} detected in {fpath.name}')
        tree = ast.parse(src)
        deps = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == 'MAX_CIRCUIT_PENALTY':
                raise ValueError(f'Forbidden penalty constant in {fpath.name}')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split('.')[0]
                    if top not in (stdlib | local_stems):
                        raise ValueError(f'External dependency {top!r} in {fpath.name}')
                    if top in local_stems and top != stem:
                        deps.add(top)
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split('.')[0]
                if top not in (stdlib | local_stems):
                    raise ValueError(f'External dependency {top!r} in {fpath.name}')
                if top in local_stems and top != stem:
                    deps.add(top)
        deps_map[stem] = sorted(deps)
        for d in deps:
            adj[d].add(stem)
            in_deg[stem] += 1

    for synth_mod in ISOLATED_SYNTH_MODULES:
        if synth_mod not in deps_map:
            raise ValueError(f'Missing core synthesizer module: {synth_mod}')
        for forbidden_dep in ('baselines', 'campaign', 'cli'):
            if forbidden_dep in deps_map[synth_mod]:
                raise ValueError(f'Isolation violation: {synth_mod}.py imports {forbidden_dep}')
    if 'campaign' in deps_map and 'cli' in deps_map['campaign']:
        raise ValueError('Isolation violation: campaign.py imports cli')

    q = deque(sorted(s for s, d in in_deg.items() if d == 0))
    topo = []
    while q:
        u = q.popleft()
        topo.append(u)
        for v in sorted(adj[u]):
            in_deg[v] -= 1
            if in_deg[v] == 0:
                q.append(v)
    if len(topo) != len(local_stems):
        raise ValueError('Import cycle detected in RSI-R-2.0 package DAG')

    return dict(
        module_count=len(py_files),
        acyclic=True,
        clean_hygiene=True,
        isolated_modules=list(ISOLATED_SYNTH_MODULES),
        topological_order=topo,
    )


def run_selftest(*, seed=44999, run_tests=False, verify_vm=False, pkg_root=None):
    """Execute a residue-free portable architecture, campaign, ablation, and optional unittest verification."""
    start_ns = time.process_time_ns()
    s_int = _strict_int(seed, 'seed')
    _strict_bool(run_tests, 'run_tests')
    _strict_bool(verify_vm, 'verify_vm')
    root = Path(__file__).resolve().parent if pkg_root is None else Path(pkg_root).resolve()

    arch = verify_package_architecture(root)
    cfg = RSIConfig(
        seed=s_int,
        generations=1,
        bank_size=2,
        width=3,
        contract='hybrid',
        task_budget=160,
        transfer_budget=240,
        anytime_refine_budget=35,
        meta_limit=6,
        meta_budget=90,
        max_evals=2,
        max_conflicts=6,
        verify_vm=verify_vm,
    )
    camp = run_campaign(
        cfg,
        evaluate_holdout=True,
        include_baselines=True,
        baseline_max_nodes=7,
        baseline_max_gates=3,
        held_bu_budget=500,
        transfer_bu_budget=700,
        held_dag_budget=700,
        transfer_dag_budget=900,
    )
    camp_json = json.loads(json.dumps(camp.record()))
    camp_checks = audit_campaign(camp_json, require_baselines=True)
    if compute_lineage_digest(camp_json) != camp.lineage_digest:
        raise AssertionError('Selftest campaign lineage_digest mismatch after JSON round-trip')

    mat = run_ablation_matrix(
        cfg,
        presets=('full', 'first_order_only'),
        evaluate_holdout=False,
    )
    mat_json = json.loads(json.dumps(mat.record()))
    mat_checks = audit_ablation_matrix(mat_json)
    if compute_ablation_digest(mat_json) != mat.matrix_digest:
        raise AssertionError('Selftest ablation matrix_digest mismatch after JSON round-trip')

    unittest_report = None
    if run_tests:
        tests_dir = root / 'tests'
        if not tests_dir.is_dir():
            raise ValueError(f'Tests directory not found: {tests_dir}')
        suite = unittest.TestLoader().discover(start_dir=str(tests_dir), pattern='test_*.py')
        buf = io.StringIO()
        res = unittest.TextTestRunner(stream=buf, verbosity=0).run(suite)
        unittest_report = dict(
            tests_run=res.testsRun,
            failures=len(res.failures),
            errors=len(res.errors),
            skipped=len(res.skipped),
            was_successful=res.wasSuccessful(),
        )
        if not res.wasSuccessful():
            raise RuntimeError(f'Selftest unittest discovery failed: {unittest_report}')

    return dict(
        valid=True,
        kind='selftest',
        seed=s_int,
        architecture=arch,
        campaign_checks=camp_checks,
        campaign_digest=camp.lineage_digest,
        ablation_checks=mat_checks,
        ablation_digest=mat.matrix_digest,
        unittest=unittest_report,
        cpu_ns=time.process_time_ns() - start_ns,
    )


def _add_shared_campaign_args(parser):
    parser.add_argument('--seed', type=int, default=20260403, help='Deterministic campaign seed')
    parser.add_argument('--generations', type=int, default=3, help='Number of RSI generations (G >= 1)')
    parser.add_argument('--bank-size', type=int, default=6, help='Tasks per split (1..8)')
    parser.add_argument('--width', type=int, default=3, help='Held circuit width (3 or 4)')
    parser.add_argument('--family', type=str, default='modular', help='Task family')
    parser.add_argument('--contract', type=str, default='hybrid', help='Evaluation contract')
    parser.add_argument('--task-max-depth', type=int, default=3, help='Max circuit search depth (1..5)')
    parser.add_argument('--task-budget', type=int, default=500, help='Search budget per task')
    parser.add_argument('--transfer-budget', type=int, default=900, help='Search budget on transfer (w+1)')
    parser.add_argument('--anytime-refine-budget', type=int, default=80, help='Anytime refinement budget')
    parser.add_argument('--mutation-depth', type=int, default=1, help='Policy AST mutation depth (1..3)')
    parser.add_argument('--meta-selection', choices=('first_acceptable','batch'), default='first_acceptable')
    parser.add_argument('--meta-frontier', choices=('original', 'stratified', 'stratified_balanced', 'stratified_slots', 'slots_split', 'slots_ops', 'slots_quota', 'slots_e1'), default='original')
    parser.add_argument('--meta-limit', type=int, default=24, help='Meta-search candidate limit')
    parser.add_argument('--meta-budget', type=int, default=400, help='Meta-search expansion budget')
    parser.add_argument('--max-evals', type=int, default=8, help='Max candidates per batch; legacy mode caps object evaluations only')
    parser.add_argument('--max-conflicts', type=int, default=16, help='Max curated hindsight conflicts')
    parser.add_argument('--min-resolve-ratio', type=float, default=0.30, help='Min hindsight resolve ratio')
    parser.add_argument('--min-effort-gain-ratio', type=float, default=0.02, help='Min effort gain ratio')
    parser.add_argument('--max-task-primitives', type=int, default=4, help='Max task abs_k primitives (0..8)')
    parser.add_argument('--max-meta-primitives', type=int, default=4, help='Max meta mabs_k primitives (0..8)')
    parser.add_argument('--max-new-task-per-gen', type=int, default=1, help='Max new task primitives per gen')
    parser.add_argument('--max-new-meta-per-gen', type=int, default=1, help='Max new meta primitives per gen')
    parser.add_argument('--max-archive-size', type=int, default=6, help='Max policy archive size')
    parser.add_argument('--max-corpus-size', type=int, default=24, help='Max dev corpus ASTs')
    parser.add_argument('--no-verify-vm', action='store_true', help='Disable per-circuit VM verification')
    parser.add_argument('--no-holdout', action='store_true', help='Skip held/transfer holdouts')
    parser.add_argument('--no-baselines', action='store_true', help='Skip HoldoutBaselineSuite')
    parser.add_argument('--baseline-max-nodes', type=int, default=9, help='Baseline bottom-up max nodes')
    parser.add_argument('--baseline-max-gates', type=int, default=4, help='Baseline exact DAG max gates')
    parser.add_argument('--held-bu-budget', type=int, default=5000, help='Baseline bottom-up held budget')
    parser.add_argument('--transfer-bu-budget', type=int, default=8000, help='Baseline bottom-up transfer budget')
    parser.add_argument('--held-dag-budget', type=int, default=10000, help='Baseline exact DAG held budget')
    parser.add_argument('--transfer-dag-budget', type=int, default=15000, help='Baseline exact DAG transfer budget')


def _config_from_args(args, *, preset='full'):
    return RSIConfig.for_ablation(
        preset,
        seed=args.seed, generations=args.generations, bank_size=args.bank_size,
        width=args.width, family=args.family, contract=args.contract,
        task_max_depth=args.task_max_depth, task_budget=args.task_budget,
        transfer_budget=args.transfer_budget, anytime_refine_budget=args.anytime_refine_budget,
        mutation_depth=args.mutation_depth, meta_limit=args.meta_limit,
        meta_frontier=args.meta_frontier, meta_selection=args.meta_selection,
        meta_budget=args.meta_budget, max_evals=args.max_evals,
        max_conflicts=args.max_conflicts, min_resolve_ratio=args.min_resolve_ratio,
        min_effort_gain_ratio=args.min_effort_gain_ratio,
        max_task_primitives=args.max_task_primitives, max_meta_primitives=args.max_meta_primitives,
        max_new_task_per_gen=args.max_new_task_per_gen, max_new_meta_per_gen=args.max_new_meta_per_gen,
        max_archive_size=args.max_archive_size, max_corpus_size=args.max_corpus_size,
        verify_vm=not args.no_verify_vm,
    )


def _write_json_output(payload, output_path, stdout):
    text = json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + chr(10)
    if output_path is None:
        stdout.write(text)
        stdout.flush()
        return
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=str(target.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(text)
            fh.flush()
        os.replace(tmp_name, target)
    except Exception:
        try:
            Path(tmp_name).unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _parse_presets_csv(raw_presets):
    parts = tuple(tok.strip() for tok in str(raw_presets).split(',') if tok.strip())
    return _normalize_presets(parts)


def build_cli_parser():
    """Construct the portable `ArgumentParser` for `rsi_r_2` (`run`, `ablate`, `audit`, `selftest`)."""
    parser = _StrictArgumentParser(
        prog='rsi_r_2',
        description='RSI-R-2.0 Formally Verified Second-Order Recursive Self-Improvement CLI',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    p_run = sub.add_parser('run', help='Execute a multi-generation RSI-R-2.0 campaign')
    _add_shared_campaign_args(p_run)
    p_run.add_argument('--ablation', type=str, default='full', choices=ABLATION_PRESETS)
    p_run.add_argument('--output', type=str, default=None)

    p_ablate = sub.add_parser('ablate', help='Execute a controlled ceteris-paribus ablation matrix')
    _add_shared_campaign_args(p_ablate)
    p_ablate.add_argument('--presets', type=str, default=','.join(ABLATION_PRESETS))
    p_ablate.add_argument('--reference-preset', type=str, default=None)
    p_ablate.add_argument('--output', type=str, default=None)

    p_audit = sub.add_parser('audit', help='Independently audit a saved campaign or ablation JSON file')
    p_audit.add_argument('--input', required=True, type=str)
    p_audit.add_argument('--no-dev-traces', action='store_true')
    p_audit.add_argument('--require-baselines', action='store_true')

    p_self = sub.add_parser('selftest', help='Run residue-free portable architecture and audit selftest')
    p_self.add_argument('--seed', type=int, default=44999)
    p_self.add_argument('--run-tests', action='store_true')
    p_self.add_argument('--verify-vm', action='store_true')
    p_self.add_argument('--output', type=str, default=None)

    return parser


def main(argv=None, *, stdout=None, stderr=None):
    """Portable CLI entry point returning `0` on success, `1` on failure, `2` on usage error."""
    out_stream = sys.stdout if stdout is None else stdout
    err_stream = sys.stderr if stderr is None else stderr
    parser = build_cli_parser()
    try:
        args = parser.parse_args(list(sys.argv[1:]) if argv is None else list(argv))
    except _CLIArgumentError as exc:
        err_stream.write(f'error: {exc}' + chr(10))
        return EXIT_USAGE
    try:
        if args.command == 'run':
            eval_holdout = not args.no_holdout
            inc_base = False if (args.no_holdout and not args.no_baselines) else (not args.no_baselines)
            camp = run_campaign(
                _config_from_args(args, preset=args.ablation),
                evaluate_holdout=eval_holdout, include_baselines=inc_base,
                baseline_max_nodes=args.baseline_max_nodes, baseline_max_gates=args.baseline_max_gates,
                held_bu_budget=args.held_bu_budget, transfer_bu_budget=args.transfer_bu_budget,
                held_dag_budget=args.held_dag_budget, transfer_dag_budget=args.transfer_dag_budget,
            )
            payload = dict(
                kind='campaign',
                lineage_digest=camp.lineage_digest,
                metrics=camp.summary_metrics(),
                campaign=camp.record(),
            )
            _write_json_output(payload, args.output, out_stream)
            return EXIT_OK

        if args.command == 'ablate':
            p_seq = _parse_presets_csv(args.presets)
            eval_holdout = not args.no_holdout
            inc_base = False if (args.no_holdout and not args.no_baselines) else (not args.no_baselines)
            mat = run_ablation_matrix(
                _config_from_args(args, preset='full'),
                presets=p_seq, reference_preset=args.reference_preset,
                evaluate_holdout=eval_holdout, include_baselines=inc_base,
                baseline_max_nodes=args.baseline_max_nodes, baseline_max_gates=args.baseline_max_gates,
                held_bu_budget=args.held_bu_budget, transfer_bu_budget=args.transfer_bu_budget,
                held_dag_budget=args.held_dag_budget, transfer_dag_budget=args.transfer_dag_budget,
            )
            payload = dict(
                kind='ablation_matrix',
                matrix_digest=mat.matrix_digest,
                presets=list(mat.presets),
                reference_preset=mat.reference_preset,
                summary_table=copy.deepcopy(mat.summary_table),
                comparisons_vs_reference=copy.deepcopy(mat.comparisons_vs_reference),
                matrix=mat.record(),
            )
            _write_json_output(payload, args.output, out_stream)
            return EXIT_OK

        if args.command == 'audit':
            in_path = Path(args.input)
            if not in_path.is_file():
                raise ValueError(f'Input artifact does not exist: {in_path}')
            doc = json.loads(in_path.read_text(encoding='utf-8'))
            req_traces = not args.no_dev_traces
            req_base = True if args.require_baselines else None
            if is_ablation_matrix_record(doc):
                checks = audit_ablation_matrix(doc, require_dev_traces=req_traces, require_baselines=req_base)
                report = dict(valid=True, kind='ablation_matrix', checks=checks, matrix_digest=compute_ablation_digest(doc))
            elif isinstance(doc, dict) and doc.get('kind') == 'ablation_matrix' and isinstance(doc.get('matrix'), dict):
                mat_obj = doc['matrix']
                checks = audit_ablation_matrix(mat_obj, require_dev_traces=req_traces, require_baselines=req_base)
                report = dict(valid=True, kind='ablation_matrix', checks=checks, matrix_digest=compute_ablation_digest(mat_obj))
            elif isinstance(doc, dict) and doc.get('kind') == 'campaign' and isinstance(doc.get('campaign'), dict):
                camp_obj = doc['campaign']
                checks = audit_campaign(camp_obj, require_dev_traces=req_traces, require_baselines=req_base)
                report = dict(valid=True, kind='campaign', checks=checks, lineage_digest=compute_lineage_digest(camp_obj))
            else:
                checks = audit_campaign(doc, require_dev_traces=req_traces, require_baselines=req_base)
                report = dict(valid=True, kind='campaign', checks=checks, lineage_digest=compute_lineage_digest(doc))
            out_stream.write(json.dumps(report, indent=2, sort_keys=True) + chr(10))
            out_stream.flush()
            return EXIT_OK

        if args.command == 'selftest':
            report = run_selftest(seed=args.seed, run_tests=args.run_tests, verify_vm=args.verify_vm)
            _write_json_output(report, args.output, out_stream)
            return EXIT_OK

        err_stream.write(f'error: unknown command {args.command!r}' + chr(10))
        return EXIT_USAGE
    except Exception as exc:
        err_stream.write(f'error: {exc}' + chr(10))
        return EXIT_FAILURE


if __name__ == '__main__':
    sys.exit(main())
