"""Generational RSI-R-2.0 state contracts, guarded Stitch step, and isolated generation step (Subpoint 4.3.1).

Establishes the foundational data contracts and zero-leakage state transitions for
multi-generation second-order Recursive Self-Improvement:
  1. `RSIConfig`: immutable, strictly bounds-validated campaign & ablation configuration
     (`full`, `no_cegar`, `no_stitch`, `no_hindsight`, `no_occam_gate`, `no_meta_queue`,
     `first_order_only`).
  2. `LineageEntry` & `verify_lineage_chain`: tamper-checked genealogical records
     linking each generation's active policy to its parent and universal CEGAR
     6-slot behavioral class IDs.
  3. `update_dev_corpus`: zero-leakage observational corpus accumulator retaining
     only verified ground compound ASTs from `consistent` `development` rows.
  4. `update_policy_archive`: universal CEGAR deduplication and `mabs_k` compression
     across the policy archive, preferring minimal-AST representatives with the
     active incumbent at index `0`.
"""
from resource_meter import mark, difference, current, scope, Ledger, WEIGHT_KINDS, rss_mb, BudgetExhausted
from dataclasses import dataclass, replace as dc_replace
import time

from core import ast_nodes, is_ground_term, tuples, clear_caches
from meta_cegar import BundleQuotientArena
from task_families import MODULAR_FAMILIES, banks, validate_contract_name, make_val_bridge, provision_g2_inner_banks
from circuit import CircuitDAG, verify_task_mask_hygiene
from policy import (
    ANCESTOR, BUNDLE_ARITY, Policy, SLOT_NAMES,
    are_policies_equivalent, classify_policy_delta, universal_signature,
)
from stitch import (
    DualLibrary, EMPTY_LIBRARY, canonicalize_task_ast,
    evolve_dual_library, expand_helper, rewrite_ast, extract_policy_candidates,
)
from tasks import (
    evaluate, observational_projection, paired_obs_comparison, bank_u, bridge_comparison,
)
from meta_search import evolve_policy
from productivity_assay import run_meta_productivity_assay_shared

ABLATION_PRESETS = (
    'full',
    'no_cegar',
    'no_stitch',
    'no_hindsight',
    'no_occam_gate',
    'no_meta_queue',
    'first_order_only',
)

VALID_PROMOTION_KINDS = frozenset((
    'seed',
    'none',
    'object_only',
    'meta_only',
    'joint',
    'library_compressed',
))


def _strict_int(val, name):
    if type(val) is bool or not isinstance(val, int):
        raise ValueError(f'{name} must be a strict int, got {val!r}')
    return int(val)


def _strict_bool(val, name):
    if type(val) is not bool:
        raise ValueError(f'{name} must be a bool, got {val!r}')
    return val


@dataclass(frozen=True)
class RSIConfig:
    """Validated configuration for a single RSI generation or multi-generation campaign."""
    seed: int = 20260403
    generations: int = 3
    bank_size: int = 6
    width: int = 3
    family: str = 'modular'
    contract: str = 'hybrid'
    task_max_depth: int = 3
    task_budget: int = 500
    transfer_budget: int = 900
    anytime_refine_budget: object = 80
    mutation_depth: int = 1
    include_coadaptation: bool = True
    meta_limit: int = 24
    meta_frontier: str = "original"
    meta_selection: str = "first_acceptable"
    gate_mode: str = "legacy"
    use_val_bridge: bool = False
    stitch_guard_mode: str = "legacy"
    transactional: bool = False
    escape_mode: str = "off"
    second_order_mode: str = 'legacy'
    freeze_meta: bool = False
    meta_stitch_mode: str = 'off'
    preserve_policy_occurrences: bool = False
    meta_mutation_depth: int = 1
    meta_budget: int = 400
    max_evals: int = 8
    max_conflicts: int = 16
    min_resolve_ratio: float = 0.30
    min_effort_gain_ratio: float = 0.02
    max_task_primitives: int = 4
    max_meta_primitives: int = 4
    max_new_task_per_gen: int = 1
    max_new_meta_per_gen: int = 1
    max_archive_size: int = 6
    max_corpus_size: int = 24
    verify_vm: bool = True
    ablation_name: str = 'full'
    use_cegar: bool = True
    use_stitch: bool = True
    use_hindsight: bool = True
    use_occam_gate: bool = True
    allow_meta_queue: bool = True
    allow_second_order: bool = True

    def __post_init__(self):
        object.__setattr__(self, 'seed', _strict_int(self.seed, 'seed'))
        gens = _strict_int(self.generations, 'generations')
        if gens < 1:
            raise ValueError(f'generations must be >= 1, got {gens}')
        object.__setattr__(self, 'generations', gens)

        bsz = _strict_int(self.bank_size, 'bank_size')
        if not (1 <= bsz <= 8):
            raise ValueError(f'bank_size must lie in 1..8, got {bsz}')
        object.__setattr__(self, 'bank_size', bsz)

        w = _strict_int(self.width, 'width')
        if w not in (3, 4):
            raise ValueError(f'width must be 3 or 4 (so transfer width+1 lies in 4..5), got {w}')
        object.__setattr__(self, 'width', w)

        if self.family != 'modular' and self.family not in MODULAR_FAMILIES:
            raise ValueError(
                f'Unknown family {self.family!r}; expected "modular" or one of {MODULAR_FAMILIES}'
            )
        validate_contract_name(self.contract)

        t_depth = _strict_int(self.task_max_depth, 'task_max_depth')
        if not (1 <= t_depth <= 5):
            raise ValueError(f'task_max_depth must lie in 1..5, got {t_depth}')
        object.__setattr__(self, 'task_max_depth', t_depth)

        t_bud = _strict_int(self.task_budget, 'task_budget')
        if t_bud < 1:
            raise ValueError(f'task_budget must be >= 1, got {t_bud}')
        object.__setattr__(self, 'task_budget', t_bud)

        tr_bud = _strict_int(self.transfer_budget, 'transfer_budget')
        if tr_bud < 1:
            raise ValueError(f'transfer_budget must be >= 1, got {tr_bud}')
        object.__setattr__(self, 'transfer_budget', tr_bud)

        if self.anytime_refine_budget is not None:
            arb = _strict_int(self.anytime_refine_budget, 'anytime_refine_budget')
            if arb < 1:
                raise ValueError(f'anytime_refine_budget must be >= 1 or None, got {arb}')
            object.__setattr__(self, 'anytime_refine_budget', arb)

        m_depth = _strict_int(self.mutation_depth, 'mutation_depth')
        if not (1 <= m_depth <= 3):
            raise ValueError(f'mutation_depth must lie in 1..3, got {m_depth}')
        object.__setattr__(self, 'mutation_depth', m_depth)

        _strict_bool(self.include_coadaptation, 'include_coadaptation')

        if self.meta_frontier not in ('original', 'stratified', 'stratified_balanced', 'stratified_slots', 'slots_split', 'slots_ops', 'slots_quota', 'slots_e1'):
            raise ValueError('Unknown meta_frontier')
        if self.meta_selection not in ('first_acceptable', 'batch'):
            raise ValueError('Unknown meta_selection')
        if self.gate_mode not in ("legacy", "pareto_u") or self.stitch_guard_mode not in ("legacy", "strict_u"):
            raise ValueError("unknown F gate")
        _strict_bool(self.use_val_bridge, "use_val_bridge")
        _strict_bool(self.transactional, "transactional")
        if self.escape_mode not in ('off','heuristic_v1') or (self.escape_mode!='off' and not (self.gate_mode=='pareto_u' and self.use_val_bridge and self.transactional and self.meta_selection=='batch' and not self.use_stitch)):
            raise ValueError('invalid escape config')
        _strict_bool(self.freeze_meta,'freeze_meta')
        _strict_bool(self.preserve_policy_occurrences,'preserve_policy_occurrences')
        if self.second_order_mode not in ('legacy','real_v1') or self.meta_stitch_mode not in ('off','mabs_real_v1') or _strict_int(self.meta_mutation_depth,'meta_mutation_depth') not in (1,2):
            raise ValueError('invalid G2 config')
        new_mode = self.second_order_mode!='legacy' or self.freeze_meta or self.meta_stitch_mode!='off' or self.preserve_policy_occurrences or self.meta_mutation_depth!=1
        if new_mode and not (self.escape_mode=='heuristic_v1' and self.width==3 and not self.use_stitch):
            raise ValueError('G2 requires F_escape base, width 3, no object Stitch')
        if self.freeze_meta and (self.second_order_mode!='legacy' or self.meta_stitch_mode!='off' or self.preserve_policy_occurrences or self.meta_mutation_depth!=1):
            raise ValueError('frozen_meta config cannot evolve meta')
        if self.second_order_mode=='real_v1' and not self.allow_second_order:
            raise ValueError('real_v1 requires second order enabled')
        if self.meta_mutation_depth!=1 and self.second_order_mode!='real_v1':raise ValueError('meta depth requires real_v1')
        if self.meta_stitch_mode!='off' and not (self.second_order_mode=='real_v1' and self.preserve_policy_occurrences):
            raise ValueError('meta Stitch requires real_v1 and occurrence preservation')
        if self.preserve_policy_occurrences and self.meta_stitch_mode=='off':raise ValueError('occurrences require meta Stitch')
        if self.stitch_guard_mode == "strict_u" and not self.use_val_bridge:
            raise ValueError("strict_u requires val_bridge")
        m_lim = _strict_int(self.meta_limit, 'meta_limit')
        if m_lim < 1:
            raise ValueError(f'meta_limit must be >= 1, got {m_lim}')
        object.__setattr__(self, 'meta_limit', m_lim)

        m_bud = _strict_int(self.meta_budget, 'meta_budget')
        if m_bud < 1:
            raise ValueError(f'meta_budget must be >= 1, got {m_bud}')
        object.__setattr__(self, 'meta_budget', m_bud)

        m_ev = _strict_int(self.max_evals, 'max_evals')
        if m_ev < 1:
            raise ValueError(f'max_evals must be >= 1, got {m_ev}')
        object.__setattr__(self, 'max_evals', m_ev)

        m_conf = _strict_int(self.max_conflicts, 'max_conflicts')
        if m_conf < 0:
            raise ValueError(f'max_conflicts must be >= 0, got {m_conf}')
        object.__setattr__(self, 'max_conflicts', m_conf)

        if type(self.min_resolve_ratio) is bool or not (0.0 <= float(self.min_resolve_ratio) <= 1.0):
            raise ValueError(f'min_resolve_ratio must lie in [0.0, 1.0], got {self.min_resolve_ratio!r}')
        object.__setattr__(self, 'min_resolve_ratio', float(self.min_resolve_ratio))

        if type(self.min_effort_gain_ratio) is bool or not (0.0 <= float(self.min_effort_gain_ratio) <= 1.0):
            raise ValueError(
                f'min_effort_gain_ratio must lie in [0.0, 1.0], got {self.min_effort_gain_ratio!r}'
            )
        object.__setattr__(self, 'min_effort_gain_ratio', float(self.min_effort_gain_ratio))

        max_tp = _strict_int(self.max_task_primitives, 'max_task_primitives')
        max_mp = _strict_int(self.max_meta_primitives, 'max_meta_primitives')
        if not (0 <= max_tp <= 8) or not (0 <= max_mp <= 8):
            raise ValueError('max_task_primitives and max_meta_primitives must lie in 0..8')
        object.__setattr__(self, 'max_task_primitives', max_tp)
        object.__setattr__(self, 'max_meta_primitives', max_mp)

        new_tp = _strict_int(self.max_new_task_per_gen, 'max_new_task_per_gen')
        new_mp = _strict_int(self.max_new_meta_per_gen, 'max_new_meta_per_gen')
        if new_tp < 0 or new_mp < 0:
            raise ValueError('max_new_task_per_gen and max_new_meta_per_gen must be >= 0')
        object.__setattr__(self, 'max_new_task_per_gen', new_tp)
        object.__setattr__(self, 'max_new_meta_per_gen', new_mp)

        arch_sz = _strict_int(self.max_archive_size, 'max_archive_size')
        corp_sz = _strict_int(self.max_corpus_size, 'max_corpus_size')
        if arch_sz < 1 or corp_sz < 1:
            raise ValueError('max_archive_size and max_corpus_size must be >= 1')
        object.__setattr__(self, 'max_archive_size', arch_sz)
        object.__setattr__(self, 'max_corpus_size', corp_sz)

        _strict_bool(self.verify_vm, 'verify_vm')
        if not isinstance(self.ablation_name, str) or not self.ablation_name.strip():
            raise ValueError('ablation_name must be a non-empty string')

        for flag_name in (
            'use_cegar', 'use_stitch', 'use_hindsight',
            'use_occam_gate', 'allow_meta_queue', 'allow_second_order',
        ):
            _strict_bool(getattr(self, flag_name), flag_name)

    def make_empty_library(self):
        """Construct an initial empty `DualLibrary` respecting configured slot caps."""
        return DualLibrary(
            task_primitives=(),
            meta_primitives=(),
            max_task=self.max_task_primitives,
            max_meta=self.max_meta_primitives,
        )

    @classmethod
    def for_ablation(cls, preset='full', **overrides):
        """Construct an `RSIConfig` for one of the canonical `ABLATION_PRESETS`."""
        if preset not in ABLATION_PRESETS:
            raise ValueError(
                f'Unknown ablation preset {preset!r}; expected one of {ABLATION_PRESETS}'
            )
        flags = dict(
            ablation_name=preset,
            use_cegar=(preset != 'no_cegar'),
            use_stitch=(preset not in ('no_stitch', 'first_order_only')),
            use_hindsight=(preset != 'no_hindsight'),
            use_occam_gate=(preset != 'no_occam_gate'),
            allow_meta_queue=(preset not in ('no_meta_queue', 'first_order_only')),
            allow_second_order=(preset != 'first_order_only'),
        )
        flags.update(overrides)
        return cls(**flags)

    def with_overrides(self, **overrides):
        return dc_replace(self, **overrides)

    def record(self):
        return dict(
            seed=self.seed,
            generations=self.generations,
            bank_size=self.bank_size,
            width=self.width,
            family=self.family,
            contract=self.contract,
            task_max_depth=self.task_max_depth,
            task_budget=self.task_budget,
            transfer_budget=self.transfer_budget,
            anytime_refine_budget=self.anytime_refine_budget,
            mutation_depth=self.mutation_depth,
            include_coadaptation=self.include_coadaptation,
            meta_limit=self.meta_limit,
            **({"meta_frontier": self.meta_frontier} if self.meta_frontier != "original" else {}),
            **({"meta_selection": self.meta_selection} if self.meta_selection != "first_acceptable" else {}),
            **({"gate_mode":self.gate_mode} if self.gate_mode != "legacy" else {}),
            **({"use_val_bridge":True} if self.use_val_bridge else {}),
            **({"stitch_guard_mode":self.stitch_guard_mode} if self.stitch_guard_mode != "legacy" else {}),
            **({"transactional":True} if self.transactional else {}),
            **({"escape_mode":self.escape_mode} if self.escape_mode!="off" else {}),
            **({"second_order_mode":self.second_order_mode} if self.second_order_mode!='legacy' else {}),
            **({"freeze_meta":True} if self.freeze_meta else {}),
            **({"meta_stitch_mode":self.meta_stitch_mode} if self.meta_stitch_mode!='off' else {}),
            **({"preserve_policy_occurrences":True} if self.preserve_policy_occurrences else {}),
            **({"meta_mutation_depth":self.meta_mutation_depth} if self.meta_mutation_depth!=1 else {}),
            meta_budget=self.meta_budget,
            max_evals=self.max_evals,
            max_conflicts=self.max_conflicts,
            min_resolve_ratio=self.min_resolve_ratio,
            min_effort_gain_ratio=self.min_effort_gain_ratio,
            max_task_primitives=self.max_task_primitives,
            max_meta_primitives=self.max_meta_primitives,
            max_new_task_per_gen=self.max_new_task_per_gen,
            max_new_meta_per_gen=self.max_new_meta_per_gen,
            max_archive_size=self.max_archive_size,
            max_corpus_size=self.max_corpus_size,
            verify_vm=self.verify_vm,
            ablation_name=self.ablation_name,
            use_cegar=self.use_cegar,
            use_stitch=self.use_stitch,
            use_hindsight=self.use_hindsight,
            use_occam_gate=self.use_occam_gate,
            allow_meta_queue=self.allow_meta_queue,
            allow_second_order=self.allow_second_order,
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        return cls(**dict(rec))


@dataclass(frozen=True)
class LineageEntry:
    """Immutable genealogical record for a seed or generation-output policy."""
    generation: int
    policy_id: str
    parent_id: object
    accepted: bool
    promotion_kind: str
    promotion_reason: str
    changed_slots: tuple = ()
    changed_slot_names: tuple = ()
    universal_cids: tuple = ()
    policy_nodes: int = 1
    task_primitives: tuple = ()
    meta_primitives: tuple = ()

    def __post_init__(self):
        gen = _strict_int(self.generation, 'generation')
        if gen < -1:
            raise ValueError(f'generation must be >= -1, got {gen}')
        object.__setattr__(self, 'generation', gen)

        if not isinstance(self.policy_id, str) or not self.policy_id:
            raise ValueError('policy_id must be a non-empty string')

        if self.promotion_kind not in VALID_PROMOTION_KINDS:
            raise ValueError(
                f'Invalid promotion_kind {self.promotion_kind!r}; expected one of {sorted(VALID_PROMOTION_KINDS)}'
            )
        if gen == -1 and self.promotion_kind != 'seed':
            raise ValueError('generation == -1 requires promotion_kind == "seed"')
        if self.promotion_kind == 'seed':
            if gen != -1 or self.parent_id is not None:
                raise ValueError('seed LineageEntry must have generation == -1 and parent_id is None')
        else:
            if not isinstance(self.parent_id, str) or not self.parent_id:
                raise ValueError('Non-seed LineageEntry requires a non-empty string parent_id')

        _strict_bool(self.accepted, 'accepted')
        if not isinstance(self.promotion_reason, str) or not self.promotion_reason:
            raise ValueError('promotion_reason must be a non-empty string')

        slots = tuple(_strict_int(s, 'changed_slot') for s in self.changed_slots)
        if any(not (0 <= s < BUNDLE_ARITY) for s in slots) or len(set(slots)) != len(slots):
            raise ValueError(f'Invalid changed_slots {slots!r}')
        slots_sorted = tuple(sorted(slots))
        expected_names = tuple(SLOT_NAMES[s] for s in slots_sorted)
        if self.changed_slot_names and tuple(self.changed_slot_names) != expected_names:
            raise ValueError(
                f'changed_slot_names {self.changed_slot_names!r} mismatches {expected_names!r}'
            )
        if not self.accepted and slots_sorted:
            raise ValueError(
                f'LineageEntry has accepted=False with non-empty changed_slots {slots_sorted}'
            )
        if self.promotion_kind == 'none':
            if self.accepted or slots_sorted:
                raise ValueError('promotion_kind == "none" requires accepted=False and empty changed_slots')
        elif self.promotion_kind == 'seed':
            if not self.accepted or slots_sorted:
                raise ValueError('promotion_kind == "seed" requires accepted=True and empty changed_slots')
        elif self.promotion_kind == 'library_compressed':
            if not self.accepted or slots_sorted:
                raise ValueError(
                    'promotion_kind == "library_compressed" requires accepted=True and empty changed_slots'
                )
        elif self.promotion_kind == 'object_only':
            if not self.accepted or not slots_sorted or any(s >= 3 for s in slots_sorted):
                raise ValueError(
                    f'promotion_kind == "object_only" requires accepted=True and slots in 0..2, got {slots_sorted}'
                )
        elif self.promotion_kind == 'meta_only':
            if not self.accepted or not slots_sorted or any(s < 3 for s in slots_sorted):
                raise ValueError(
                    f'promotion_kind == "meta_only" requires accepted=True and slots in 3..5, got {slots_sorted}'
                )
        elif self.promotion_kind == 'joint':
            if (not self.accepted
                    or not any(s < 3 for s in slots_sorted)
                    or not any(s >= 3 for s in slots_sorted)):
                raise ValueError(
                    f'promotion_kind == "joint" requires accepted=True and both object & meta slots, got {slots_sorted}'
                )

        object.__setattr__(self, 'changed_slots', slots_sorted)
        object.__setattr__(self, 'changed_slot_names', expected_names)

        cids = tuple(_strict_int(c, 'cid') for c in self.universal_cids)
        if cids and len(cids) != BUNDLE_ARITY:
            raise ValueError(f'universal_cids must be empty or length {BUNDLE_ARITY}, got {len(cids)}')
        object.__setattr__(self, 'universal_cids', cids)

        p_nodes = _strict_int(self.policy_nodes, 'policy_nodes')
        if p_nodes < 1:
            raise ValueError(f'policy_nodes must be >= 1, got {p_nodes}')
        object.__setattr__(self, 'policy_nodes', p_nodes)

        object.__setattr__(self, 'task_primitives', tuple(str(x) for x in self.task_primitives))
        object.__setattr__(self, 'meta_primitives', tuple(str(x) for x in self.meta_primitives))

    @classmethod
    def root_for_policy(cls, policy=ANCESTOR, *, dual_library=EMPTY_LIBRARY, arena=None):
        lib = EMPTY_LIBRARY if dual_library is None else dual_library
        bound = lib.bind_policy(policy, compress=False)
        cids = universal_signature(bound, arena=arena)
        return cls(
            generation=-1,
            policy_id=bound.key,
            parent_id=None,
            accepted=True,
            promotion_kind='seed',
            promotion_reason='initial_ancestor',
            changed_slots=(),
            changed_slot_names=(),
            universal_cids=cids,
            policy_nodes=ast_nodes(bound.body),
            task_primitives=tuple(p.name for p in lib.task_primitives),
            meta_primitives=tuple(p.name for p in lib.meta_primitives),
        )

    @classmethod
    def from_step(
        cls,
        *,
        generation,
        policy,
        parent_policy,
        accepted,
        promotion_kind,
        promotion_reason,
        changed_slots=(),
        dual_library=EMPTY_LIBRARY,
        arena=None,
    ):
        if int(generation) < 0:
            raise ValueError('Step generation must be >= 0')
        lib = EMPTY_LIBRARY if dual_library is None else dual_library
        bound = lib.bind_policy(policy, compress=False)
        cids = universal_signature(bound, arena=arena)
        return cls(
            generation=int(generation),
            policy_id=bound.key,
            parent_id=parent_policy.key,
            accepted=bool(accepted),
            promotion_kind=promotion_kind,
            promotion_reason=promotion_reason,
            changed_slots=tuple(changed_slots),
            universal_cids=cids,
            policy_nodes=ast_nodes(bound.body),
            task_primitives=tuple(p.name for p in lib.task_primitives),
            meta_primitives=tuple(p.name for p in lib.meta_primitives),
        )

    def record(self):
        return dict(
            generation=self.generation,
            policy_id=self.policy_id,
            parent_id=self.parent_id,
            accepted=self.accepted,
            promotion_kind=self.promotion_kind,
            promotion_reason=self.promotion_reason,
            changed_slots=list(self.changed_slots),
            changed_slot_names=list(self.changed_slot_names),
            universal_cids=list(self.universal_cids),
            policy_nodes=self.policy_nodes,
            task_primitives=list(self.task_primitives),
            meta_primitives=list(self.meta_primitives),
        )

    @classmethod
    def from_record(cls, rec):
        if isinstance(rec, cls):
            return rec
        return cls(
            generation=rec['generation'],
            policy_id=rec['policy_id'],
            parent_id=rec.get('parent_id'),
            accepted=rec['accepted'],
            promotion_kind=rec['promotion_kind'],
            promotion_reason=rec['promotion_reason'],
            changed_slots=tuple(rec.get('changed_slots', ())),
            changed_slot_names=tuple(rec.get('changed_slot_names', ())),
            universal_cids=tuple(rec.get('universal_cids', ())),
            policy_nodes=rec['policy_nodes'],
            task_primitives=tuple(rec.get('task_primitives', ())),
            meta_primitives=tuple(rec.get('meta_primitives', ())),
        )


def verify_lineage_chain(entries):
    """Verify causal parent-to-child continuity and generation indexing of a lineage sequence."""
    norm = tuple(LineageEntry.from_record(e) for e in entries)
    if not norm:
        raise ValueError('Lineage chain cannot be empty')
    root = norm[0]
    if root.generation != -1 or root.promotion_kind != 'seed' or root.parent_id is not None:
        raise ValueError('Lineage chain must start with seed entry at generation == -1')

    known_ids = {root.policy_id}
    prev_id = root.policy_id
    for expected_gen, entry in enumerate(norm[1:]):
        if entry.generation != expected_gen:
            raise ValueError(
                f'Expected lineage generation {expected_gen}, got {entry.generation}'
            )
        if entry.parent_id not in known_ids:
            raise ValueError(
                f'Generation {expected_gen} references unknown parent_id {entry.parent_id!r}'
            )
        if entry.parent_id != prev_id:
            raise ValueError(
                f'Generation {expected_gen} parent_id {entry.parent_id!r} != prior incumbent {prev_id!r}'
            )
        if not entry.accepted and entry.changed_slots:
            raise ValueError(
                f'Generation {expected_gen} has accepted=False with non-empty changed_slots {entry.changed_slots}'
            )
        known_ids.add(entry.policy_id)
        prev_id = entry.policy_id
    return len(norm)


def _validate_corpus_circuit(term, extra_defs):
    term = tuples(term)
    if not is_ground_term(term):
        raise ValueError(f'Corpus circuit cannot contain unfilled holes: {term!r}')
    if not isinstance(term, tuple) or ast_nodes(term) < 3:
        return None
    # Verify exact lexical/operator closure via `CircuitDAG.from_ast`
    CircuitDAG.from_ast(term, extra_defs=extra_defs)
    return term


def update_dev_corpus(
    existing_corpus,
    evaluation_summary=None,
    *,
    dual_library=EMPTY_LIBRARY,
    max_corpus_size=24,
):
    """Accumulate verified compound `consistent` `development` ASTs with zero hidden-row access.

    1. Strips all hidden-row ground-truth fields (`observational_projection`) FIRST.
    2. Validates every existing and newly synthesized AST against `CircuitDAG.from_ast`
       (rejecting any holey or maltyped ASTs, and ignoring leaf literals/variables of size < 3).
    3. Deduplicates exact AST tuples while refreshing recency so newly synthesized
       circuits stay at the tail, then retains the most recent `max_corpus_size` ASTs.
    """
    cap = _strict_int(max_corpus_size, 'max_corpus_size')
    if cap < 1:
        raise ValueError(f'max_corpus_size must be >= 1, got {cap}')

    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    extra_defs = lib.task_extra_defs

    ordered = []
    index_map = {}

    def push_term(raw_term):
        valid = _validate_corpus_circuit(raw_term, extra_defs)
        if valid is None:
            return
        if valid in index_map:
            ordered.remove(valid)
        ordered.append(valid)
        index_map[valid] = True

    for prev in existing_corpus:
        push_term(prev)

    if evaluation_summary is not None:
        obs_sum = observational_projection(evaluation_summary)
        for row in obs_sum.get('rows', ()):
            if bool(row.get('consistent')) and row.get('term') is not None:
                push_term(row['term'])

    if len(ordered) > cap:
        ordered = ordered[-cap:]
    return tuple(ordered)


def update_policy_archive(
    archive,
    candidate_policies=(),
    *,
    dual_library=EMPTY_LIBRARY,
    compress=True,
    max_archive_size=6,
    arena=None,
):
    """Bind, optionally `mabs_k`-compress, and universally deduplicate the policy archive.

    Guarantees:
      1. Candidate/promoted policies are prioritized ahead of older archive policies,
         keeping the active incumbent at index `0`.
      2. Every policy is bound to `dual_library` (and compressed via `mabs_k` when
         `compress=True`, verified by universal `QF_LIA` equivalence inside `bind_policy`).
      3. Policies sharing an identical universal 6-slot CEGAR signature (`cids`) are
         merged into a single representative, keeping the **smallest-AST** (`ast_nodes`)
         realization at the highest priority slot!
    """
    cap = _strict_int(max_archive_size, 'max_archive_size')
    if cap < 1:
        raise ValueError(f'max_archive_size must be >= 1, got {cap}')

    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    if isinstance(candidate_policies, Policy):
        cand_seq = (candidate_policies,)
    else:
        cand_seq = tuple(candidate_policies)
    arch_seq = (archive,) if isinstance(archive, Policy) else tuple(archive)

    shared_arena = (
        arena if (arena is not None and arena.extra_ops == lib.meta_extra_ops)
        else BundleQuotientArena(extra_ops=lib.meta_extra_ops)
    )

    ordered_cids = []
    best_by_cids = {}

    for raw_pol in cand_seq + arch_seq:
        if raw_pol is None:
            continue
        bound_pol = lib.bind_policy(raw_pol, compress=compress)
        cids = universal_signature(bound_pol, arena=shared_arena)
        sz = ast_nodes(bound_pol.body)
        prev = best_by_cids.get(cids)
        if prev is None:
            ordered_cids.append(cids)
            best_by_cids[cids] = (sz, bound_pol)
        elif sz < prev[0]:
            # Keep priority slot in `ordered_cids` while upgrading representative to smaller AST!
            best_by_cids[cids] = (sz, bound_pol)

    selected = tuple(best_by_cids[cids][1] for cids in ordered_cids[:cap])
    return selected


# ---------------------------------------------------------------------------
# Subpoint 4.3.1.b: Validation-Guarded Stitch DualLibrary Step
# ---------------------------------------------------------------------------

def check_library_val_guard(
    cand_val,
    ref_val,
    *,
    use_occam_gate=True,
    min_effort_gain_ratio=0.02,
    guard_mode="legacy",
):
    """Evaluate Paired Occam Non-Regression Guard for newly proposed `abs_k` primitives.

    Strictly zero-leakage (`paired_obs_comparison` projects through `observational_projection`):
      1. `cand_consistent < ref_consistent` -> REJECT (`val_coverage_regression`).
      2. When `use_occam_gate=True`:
         - `delta_common_dag_gates > 0` on mutually consistent tasks -> REJECT (`val_occam_gate_bloat`).
         - Equal `consistent` and `delta_common_dag_gates == 0`, but `delta_common_compressed_nodes > 0`
           -> REJECT (`val_occam_node_bloat`).
      3. Otherwise -> ACCEPT (`val_improved:<reason>` if strictly better, else `val_non_regressing`).
    """
    comp = paired_obs_comparison(
        cand_val, ref_val, min_effort_gain_ratio=min_effort_gain_ratio
    )
    if comp.cand_consistent < comp.ref_consistent:
        return False, 'val_coverage_regression', comp
    if use_occam_gate:
        if comp.common_ids and comp.delta_common_dag_gates > 0:
            return False, 'val_occam_gate_bloat', comp
        if (comp.cand_consistent == comp.ref_consistent
                and comp.delta_common_dag_gates == 0
                and comp.delta_common_compressed_nodes > 0):
            return False, 'val_occam_node_bloat', comp
    if guard_mode not in ('legacy', 'strict_u'):
        raise ValueError('unknown library guard')
    if guard_mode == 'strict_u':
        if not (comp.cand_consistent > comp.ref_consistent or comp.delta_common_compressed_nodes < 0):
            return False, 'val_strict_no_gain', comp
        if 100*bank_u(cand_val) > 110*bank_u(ref_val):
            return False, 'val_strict_cost_regression', comp
        return True, 'val_improved:strict_u', comp
    if comp.accepted:
        return True, f'val_improved:{comp.reason}', comp
    return True, ('val_non_regressing' if use_occam_gate else 'val_non_regressing_unoccam'), comp


@dataclass(frozen=True)
class LibraryStepResult:
    """Complete, zero-leakage auditable outcome of `guarded_library_step`."""
    policy: Policy
    dual_library: DualLibrary
    policy_archive: tuple
    dev_corpus: tuple
    admitted_task: tuple
    admitted_meta: tuple
    proposed_task: tuple
    reverted_task: bool
    compressed_policy: bool
    guard_passed: bool
    guard_reason: str
    validation_summary: object
    validation_comparison: object
    stitch_telemetry: dict
    cpu_ns: int

    def record(self):
        return dict(
            policy=self.policy.record(),
            library=self.dual_library.record(),
            archive_ids=[p.key for p in self.policy_archive],
            dev_corpus_size=len(self.dev_corpus),
            admitted_task=list(self.admitted_task),
            admitted_meta=list(self.admitted_meta),
            proposed_task=list(self.proposed_task),
            reverted_task=self.reverted_task,
            compressed_policy=self.compressed_policy,
            guard_passed=self.guard_passed,
            guard_reason=self.guard_reason,
            validation_obs=(
                None if self.validation_summary is None
                else observational_projection(self.validation_summary)
            ),
            validation_comparison=(
                None if self.validation_comparison is None
                else self.validation_comparison.record()
            ),
            stitch_telemetry=dict(self.stitch_telemetry),
            cpu_ns=self.cpu_ns,
        )


def _rewrite_corpus_with_primitives(corpus, new_primitives, dual_library):
    """Rewrite `corpus` ASTs with newly kept `TaskPrimitive`s for hierarchical reuse."""
    if not new_primitives or not corpus:
        return corpus
    extra_defs = dual_library.task_extra_defs
    out = []
    seen = set()
    for term in corpus:
        cur = canonicalize_task_ast(term)
        for prim in new_primitives:
            rew, u = rewrite_ast(cur, prim.name, prim.params, prim.body)
            if u > 0:
                if expand_helper(rew, prim.name, prim.params, prim.body) != cur:
                    raise AssertionError('Task corpus rewrite failed round-trip check')
                cur = rew
        if ast_nodes(cur) >= 3:
            CircuitDAG.from_ast(cur, extra_defs=extra_defs)
            if cur not in seen:
                seen.add(cur)
                out.append(cur)
    return tuple(out)


def bind_meta_stitch_policy(policy, lib, added_names):
    """Compress only meta slots with newly certified metaprimitives."""
    comps=list(policy.components)
    for prim in lib.meta_primitives:
        if prim.name in added_names:
            for i in range(3,6):
                comps[i],_ = rewrite_ast(comps[i],prim.name,prim.params,prim.body)
    out=Policy(*comps,extra_ops=lib.meta_extra_ops)
    if not are_policies_equivalent(out,policy):raise ValueError('meta Stitch changed universal behavior')
    return out


def provision_real_v1_banks(cfg,generation,bridge_bank):
    """Outside learner scope: provision only inner banks from the fixed splits."""
    outer=banks(cfg.seed,generation,cfg.bank_size,cfg.width,cfg.task_max_depth,cfg.contract,cfg.family)
    return provision_g2_inner_banks(cfg.seed,generation,outer,bridge_bank,
        family=cfg.family,max_depth=cfg.task_max_depth,contract=cfg.contract)


def guarded_meta_stitch_step(active_policy,lib_before,pre_archive,clean_corpus,baseline_val_summary,
                            baseline_dev_summary,cfg,assay_banks,check,start_ns):
    """A single bounded real-assay acquisition of mabs; no object discovery."""
    if cfg.freeze_meta or cfg.use_stitch or cfg.meta_stitch_mode!='mabs_real_v1':raise ValueError('invalid meta Stitch route')
    if baseline_dev_summary is None or assay_banks is None:raise ValueError('meta Stitch requires real dev and inner banks')
    tel=dict(added_task=[],added_meta=[],task_candidates=[],task_decisions=[],meta_candidates=[],meta_decisions=[],vm_library_calls=0)
    final_lib=lib_before;final_policy=active_policy;final_archive=pre_archive;added=();ok=True
    if baseline_dev_summary['consistent']<=0:
        reason='real_v1:skipped_zero_dev_coverage'
    elif cfg.max_new_meta_per_gen<=0 or lib_before.meta_slots_remaining<=0:
        reason='meta_stitch:no_capacity'
    else:
        candidates=extract_policy_candidates(pre_archive,lib_before,executor=active_policy,assay_targets=(),
            max_candidates=2,preserve_occurrences=cfg.preserve_policy_occurrences,check=check)
        tel['meta_candidates']=[c.record() for c in candidates]
        trial=None
        for candidate in candidates:
            proposed=lib_before.add_meta_candidate(candidate)
            if proposed!=lib_before:
                trial=proposed
                break
        if trial is None:
            reason='meta_stitch:no_candidate'
        else:
            proposed_names=tuple(p.name for p in trial.meta_primitives[len(lib_before.meta_primitives):])
            trial_policy=bind_meta_stitch_policy(active_policy,trial,proposed_names)
            # Charge certification before the independent inner assay. Retain
            # the full trial definition even on rejection for cold audit.
            tel['trial_library']=trial.record();tel['trial_policy']=trial_policy.record()
            assay=run_meta_productivity_assay_shared(active_policy,active_policy,trial_policy,lib_before,
                *assay_banks,learner=evolve_policy,candidate_lib=trial)
            tel['real_v1_assay']=assay;ok=assay['accepted'];reason=assay['reason']
            if ok:
                final_lib=trial;final_policy=trial_policy;added=proposed_names;tel['added_meta']=list(added)
                final_archive=update_policy_archive(pre_archive,candidate_policies=(final_policy,),dual_library=final_lib,
                    compress=False,max_archive_size=cfg.max_archive_size)
    return LibraryStepResult(policy=final_policy,dual_library=final_lib,policy_archive=final_archive,dev_corpus=clean_corpus,
        admitted_task=(),admitted_meta=added,proposed_task=(),reverted_task=False,
        compressed_policy=ast_nodes(final_policy.body)<ast_nodes(active_policy.body),guard_passed=ok,guard_reason=reason,
        validation_summary=baseline_val_summary,validation_comparison=None,stitch_telemetry=tel,cpu_ns=time.process_time_ns()-start_ns)


def guarded_library_step(
    policy,
    dual_library=EMPTY_LIBRARY,
    *,
    dev_corpus=(),
    development_bank=(),
    validation_bank=(),
    bridge_bank=(),
    policy_archive=(),
    baseline_val_summary=None,
    baseline_dev_summary=None,
    assay_banks=None,
    config=None,
    use_stitch=None,
    use_occam_gate=None,
    allow_second_order=None,
    max_new_task=None,
    max_new_meta=None,
    max_archive_size=None,
    max_corpus_size=None,
    contract=None,
    task_max_depth=None,
    task_budget=None,
    anytime_refine_budget=...,
    min_effort_gain_ratio=None,
    verify_vm=None,
    arena=None,
    check=lambda: None,
):
    """Run Stitch `evolve_dual_library` guarded by Paired Occam Non-Regression on `validation`.

    Invariants:
      1. If `use_stitch` is `False`, short-circuits immediately (`vm_library_calls == 0`,
         `guard_reason == 'stitch_disabled'`), binding `policy` and deduplicating `policy_archive`.
      2. Discovers candidate `abs_k` from `dev_corpus` (micro-assayed on `development_bank[:2]`
         via `solver_view`) and `mabs_k` from `policy_archive`, governed in `VM` by `policy.library`.
      3. Whenever new `abs_k` primitives are proposed and `validation_bank` is non-empty,
         evaluates `validation_bank` under `trial_lib` and applies `check_library_val_guard`:
           - If validation regresses (`cand_consistent < ref_consistent`, or gate/node bloat
             under `use_occam_gate=True`), rolls back ONLY the new `abs_k` primitives
             (`reverted_task = True`) while preserving any newly admitted `mabs_k`.
      4. Compresses `policy` and `policy_archive` with `bind_policy(..., compress=True)`
         and `update_policy_archive(..., compress=True)`, verifying universal CEGAR equivalence.
    """
    start_ns = time.process_time_ns()
    check()

    cfg = config
    eff_stitch = (cfg.use_stitch if cfg is not None else True) if use_stitch is None else _strict_bool(use_stitch, 'use_stitch')
    eff_occam = (cfg.use_occam_gate if cfg is not None else True) if use_occam_gate is None else _strict_bool(use_occam_gate, 'use_occam_gate')
    eff_second = (cfg.allow_second_order if cfg is not None else True) if allow_second_order is None else _strict_bool(allow_second_order, 'allow_second_order')
    eff_max_task = (cfg.max_new_task_per_gen if cfg is not None else 1) if max_new_task is None else _strict_int(max_new_task, 'max_new_task')
    raw_max_meta = (cfg.max_new_meta_per_gen if cfg is not None else 1) if max_new_meta is None else _strict_int(max_new_meta, 'max_new_meta')
    eff_max_meta = raw_max_meta if eff_second else 0
    eff_arch_sz = (cfg.max_archive_size if cfg is not None else 6) if max_archive_size is None else _strict_int(max_archive_size, 'max_archive_size')
    eff_corp_sz = (cfg.max_corpus_size if cfg is not None else 24) if max_corpus_size is None else _strict_int(max_corpus_size, 'max_corpus_size')
    eff_contract = (cfg.contract if cfg is not None else None) if contract is None else contract
    eff_depth = (cfg.task_max_depth if cfg is not None else 3) if task_max_depth is None else _strict_int(task_max_depth, 'task_max_depth')
    eff_budget = (cfg.task_budget if cfg is not None else 500) if task_budget is None else _strict_int(task_budget, 'task_budget')
    eff_refine = (cfg.anytime_refine_budget if cfg is not None else 80) if anytime_refine_budget is ... else anytime_refine_budget
    eff_effort_ratio = (cfg.min_effort_gain_ratio if cfg is not None else 0.02) if min_effort_gain_ratio is None else float(min_effort_gain_ratio)
    eff_verify_vm = (cfg.verify_vm if cfg is not None else True) if verify_vm is None else _strict_bool(verify_vm, 'verify_vm')

    lib_before = EMPTY_LIBRARY if dual_library is None else dual_library
    active_policy = lib_before.bind_policy(policy, compress=False)
    clean_corpus = update_dev_corpus(
        dev_corpus, dual_library=lib_before, max_corpus_size=eff_corp_sz
    )
    pre_archive = update_policy_archive(
        policy_archive,
        candidate_policies=(active_policy,),
        dual_library=lib_before,
        compress=False,
        max_archive_size=eff_arch_sz,
        arena=arena,
    )

    if cfg is not None and cfg.meta_stitch_mode=='mabs_real_v1' and use_stitch is None:
        return guarded_meta_stitch_step(active_policy,lib_before,pre_archive,clean_corpus,baseline_val_summary,
                                        baseline_dev_summary,cfg,assay_banks,check,start_ns)
    if not eff_stitch:
        empty_tel = dict(
            added_task=[],
            added_meta=[],
            task_candidates=[],
            task_decisions=[],
            meta_candidates=[],
            meta_decisions=[],
            vm_library_calls=0,
        )
        return LibraryStepResult(
            policy=active_policy,
            dual_library=lib_before,
            policy_archive=pre_archive,
            dev_corpus=clean_corpus,
            admitted_task=(),
            admitted_meta=(),
            proposed_task=(),
            reverted_task=False,
            compressed_policy=False,
            guard_passed=True,
            guard_reason='stitch_disabled',
            validation_summary=baseline_val_summary,
            validation_comparison=None,
            stitch_telemetry=empty_tel,
            cpu_ns=time.process_time_ns() - start_ns,
        )

    assay_slice = tuple(development_bank)[:2] if development_bank else ()
    trial_lib, telemetry = evolve_dual_library(
        active_policy,
        lib_before,
        task_corpus=clean_corpus,
        assay_tasks=assay_slice,
        policy_corpus=pre_archive,
        max_new_task=max(0, eff_max_task),
        max_new_meta=max(0, eff_max_meta),
        check=check,
    )

    proposed_task = tuple(telemetry['added_task'])
    admitted_meta = tuple(telemetry['added_meta'])
    val_bank_tuple = tuple(validation_bank)

    reverted_task = False
    val_comp = None

    if proposed_task and not val_bank_tuple and cfg is not None and cfg.stitch_guard_mode == "strict_u":
        raise ValueError("strict Stitch requires validation bank")
    if proposed_task and val_bank_tuple:
        if baseline_val_summary is not None:
            ref_val = baseline_val_summary
        else:
            ref_val = evaluate(
                active_policy,
                val_bank_tuple,
                dual_library=lib_before,
                contract=eff_contract,
                max_depth=eff_depth,
                budget=eff_budget,
                anytime_refine_budget=eff_refine,
                record_traces=False,
                verify_vm=eff_verify_vm,
                check=check,
            )

        cand_val = evaluate(
            trial_lib.bind_policy(active_policy, compress=False),
            val_bank_tuple,
            dual_library=trial_lib,
            contract=eff_contract,
            max_depth=eff_depth,
            budget=eff_budget,
            anytime_refine_budget=eff_refine,
            record_traces=False,
            verify_vm=eff_verify_vm,
            check=check,
        )

        guard_passed, guard_reason, val_comp = check_library_val_guard(
            cand_val,
            ref_val,
            use_occam_gate=eff_occam,
            min_effort_gain_ratio=eff_effort_ratio,
            guard_mode=cfg.stitch_guard_mode if cfg is not None else 'legacy',
        )
        if cfg is not None and cfg.stitch_guard_mode == 'strict_u':
            telemetry['strict_val_candidate_obs'] = observational_projection(cand_val)
            telemetry['strict_val_trial_library'] = trial_lib.record()
        if guard_passed and cfg is not None and cfg.stitch_guard_mode == 'strict_u':
            if not bridge_bank:
                raise ValueError('strict Stitch requires bridge bank')
            def bridge_eval(lib):
                return evaluate(lib.bind_policy(active_policy, compress=False), bridge_bank,
                    dual_library=lib, contract=eff_contract, max_depth=eff_depth,
                    budget=cfg.transfer_budget, anytime_refine_budget=eff_refine,
                    record_traces=False, verify_vm=eff_verify_vm, check=check)
            bridge = bridge_comparison(bridge_eval(trial_lib), bridge_eval(lib_before), library=True)
            telemetry['bridge_comparison'] = bridge
            if not bridge['passed']:
                guard_passed, guard_reason = False, 'val_bridge_strict_regression'
        if guard_passed:
            final_lib = trial_lib
            admitted_task = proposed_task
            final_val_summary = cand_val
        else:
            # Roll back ONLY `task_primitives`, preserving any valid `meta_primitives`!
            final_lib = DualLibrary(
                task_primitives=lib_before.task_primitives,
                meta_primitives=trial_lib.meta_primitives,
                max_task=lib_before.max_task,
                max_meta=lib_before.max_meta,
            )
            admitted_task = ()
            reverted_task = True
            final_val_summary = ref_val
    else:
        final_lib = trial_lib
        admitted_task = proposed_task
        final_val_summary = baseline_val_summary
        guard_passed = True
        if proposed_task:
            guard_reason = 'no_validation_bank'
        elif admitted_meta:
            guard_reason = 'meta_only_admitted'
        else:
            guard_reason = 'no_new_primitives'

    # Bind & compress active policy + policy archive with `final_lib` (`mabs_k` universal equivalence!)
    final_policy = final_lib.bind_policy(active_policy, compress=True)
    if not are_policies_equivalent(final_policy, active_policy):
        raise AssertionError('Guarded library step violated universal policy equivalence')
    compressed_flag = ast_nodes(final_policy.body) < ast_nodes(active_policy.body)

    next_arena = (
        arena if (arena is not None and arena.extra_ops == final_lib.meta_extra_ops)
        else BundleQuotientArena(extra_ops=final_lib.meta_extra_ops)
    )
    final_archive = update_policy_archive(
        pre_archive,
        candidate_policies=(final_policy,),
        dual_library=final_lib,
        compress=True,
        max_archive_size=eff_arch_sz,
        arena=next_arena,
    )

    prev_task_len = len(lib_before.task_primitives)
    new_task_prims = final_lib.task_primitives[prev_task_len:]
    final_corpus = _rewrite_corpus_with_primitives(clean_corpus, new_task_prims, final_lib)

    return LibraryStepResult(
        policy=final_policy,
        dual_library=final_lib,
        policy_archive=final_archive,
        dev_corpus=final_corpus,
        admitted_task=admitted_task,
        admitted_meta=admitted_meta,
        proposed_task=proposed_task,
        reverted_task=reverted_task,
        compressed_policy=compressed_flag,
        guard_passed=guard_passed,
        guard_reason=guard_reason,
        validation_summary=final_val_summary,
        validation_comparison=val_comp,
        stitch_telemetry=telemetry,
        cpu_ns=time.process_time_ns() - start_ns,
    )


# ---------------------------------------------------------------------------
# Subpoint 4.3.1.c1: Net Lineage Resolution & Zero-Leakage GenerationResult
# ---------------------------------------------------------------------------

def resolve_generation_lineage(
    generation,
    parent_policy,
    meta_result,
    library_result,
    *,
    arena=None,
):
    """Compute the net `LineageEntry` across `evolve_policy` and `guarded_library_step`.

    Covers all 4 `(meta_result.accepted) x (library_result.compressed_policy)` regimes:
      1. `False x False`: `accepted=False`, `promotion_kind='none'`, `changed_slots=()`.
      2. `False x True`:  `accepted=True`,  `promotion_kind='library_compressed'`,
                          `changed_slots=()` (pure universal-equivalence AST compression).
      3. `True  x False`: `accepted=True`,  `promotion_kind=net_delta.kind`
                          (`'object_only'`, `'meta_only'`, or `'joint'`),
                          `changed_slots=net_delta.changed_slots`.
      4. `True  x True`:  `accepted=True`,  `promotion_kind=net_delta.kind`,
                          `changed_slots=net_delta.changed_slots`, reason annotated
                          with `+mabs_compressed`.
    """
    gen = _strict_int(generation, 'generation')
    if gen < 0:
        raise ValueError(f'Step generation must be >= 0, got {gen}')
    if not isinstance(parent_policy, Policy):
        raise ValueError('parent_policy must be a Policy instance')
    if not isinstance(library_result, LibraryStepResult):
        raise ValueError('library_result must be a LibraryStepResult instance')

    if not are_policies_equivalent(parent_policy, meta_result.incumbent, arena=arena):
        raise ValueError('parent_policy is not universally equivalent to meta_result.incumbent')
    if not are_policies_equivalent(library_result.policy, meta_result.promoted, arena=arena):
        raise ValueError('library_result.policy is not universally equivalent to meta_result.promoted')

    final_lib = library_result.dual_library
    eff_arena = (
        arena if (arena is not None and arena.extra_ops == final_lib.meta_extra_ops)
        else BundleQuotientArena(extra_ops=final_lib.meta_extra_ops)
    )
    net_delta = classify_policy_delta(library_result.policy, parent_policy, arena=eff_arena)

    meta_acc = _strict_bool(meta_result.accepted, 'meta_result.accepted')
    if meta_acc and net_delta.kind == 'identical':
        raise ValueError(
            'meta_result claims accepted=True, but final policy is universally identical to parent_policy'
        )
    if (not meta_acc) and net_delta.kind != 'identical':
        raise ValueError(
            f'meta_result claims accepted=False, but final policy changed behavioral class ({net_delta.kind})'
        )

    comp_flag = _strict_bool(library_result.compressed_policy, 'library_result.compressed_policy')
    actual_comp = ast_nodes(library_result.policy.body) < ast_nodes(meta_result.promoted.body)
    if comp_flag != actual_comp:
        raise ValueError('library_result.compressed_policy disagrees with AST node counts')

    if meta_acc:
        accepted = True
        promotion_kind = net_delta.kind
        changed_slots = net_delta.changed_slots
        promotion_reason = (
            f'{meta_result.promotion_reason}+mabs_compressed'
            if comp_flag else meta_result.promotion_reason
        )
    elif comp_flag:
        accepted = True
        promotion_kind = 'library_compressed'
        changed_slots = ()
        promotion_reason = (
            f'mabs_policy_compression:{",".join(library_result.admitted_meta)}'
            if library_result.admitted_meta else 'mabs_policy_compression'
        )
    else:
        accepted = False
        promotion_kind = 'none'
        changed_slots = ()
        promotion_reason = meta_result.promotion_reason

    return LineageEntry.from_step(
        generation=gen,
        policy=library_result.policy,
        parent_policy=parent_policy,
        accepted=accepted,
        promotion_kind=promotion_kind,
        promotion_reason=promotion_reason,
        changed_slots=changed_slots,
        dual_library=final_lib,
        arena=eff_arena,
    )


def _clean_holdout_summary(summary):
    """Prepare ex-post holdout (`held` or `transfer`) summary for JSON serialization."""
    clean = {k: v for k, v in summary.items() if k != 'traces'}
    clean['rows'] = [dict(r) for r in summary.get('rows', ())]
    return clean


@dataclass(frozen=True)
class GenerationResult:
    """Immutable, zero-leakage output contract for one RSI generation (`g >= 0`).

    Guarantees:
      - `development_summary` and `validation_summary` are ALWAYS projected through
        `observational_projection` inside `.record()` and `.summary_metrics()`,
        physically stripping hidden-row fields (`solved`, `overfit_count`, `row['solved']`).
      - `held_summary` and `transfer_summary` are strictly optional (`None` during
        pure observational learning, or populated ex-post in read-only holdout mode).
    """
    generation: int
    config: RSIConfig
    incumbent_policy: Policy
    policy: Policy
    initial_library: DualLibrary
    dual_library: DualLibrary
    policy_archive: tuple
    dev_corpus: tuple
    lineage_entry: LineageEntry
    meta_search: object
    library_step: LibraryStepResult
    development_summary: dict
    validation_summary: dict
    held_summary: object = None
    transfer_summary: object = None
    bank_ids: dict = None
    cpu_ns: int = 0
    learning_cost: object = None

    def __post_init__(self):
        gen = _strict_int(self.generation, 'generation')
        if gen < 0:
            raise ValueError(f'generation must be >= 0, got {gen}')
        object.__setattr__(self, 'generation', gen)

        if not isinstance(self.config, RSIConfig):
            raise ValueError('config must be an RSIConfig instance')
        if not isinstance(self.incumbent_policy, Policy) or not isinstance(self.policy, Policy):
            raise ValueError('incumbent_policy and policy must be Policy instances')
        if not isinstance(self.initial_library, DualLibrary) or not isinstance(self.dual_library, DualLibrary):
            raise ValueError('initial_library and dual_library must be DualLibrary instances')
        if not isinstance(self.lineage_entry, LineageEntry):
            raise ValueError('lineage_entry must be a LineageEntry instance')
        if not isinstance(self.library_step, LibraryStepResult):
            raise ValueError('library_step must be a LibraryStepResult instance')

        if self.lineage_entry.generation != gen:
            raise ValueError(
                f'lineage_entry.generation ({self.lineage_entry.generation}) != generation ({gen})'
            )
        if self.lineage_entry.policy_id != self.policy.key:
            raise ValueError('lineage_entry.policy_id disagrees with policy.key')
        if self.lineage_entry.parent_id != self.incumbent_policy.key:
            raise ValueError('lineage_entry.parent_id disagrees with incumbent_policy.key')
        if self.library_step.policy != self.policy:
            raise ValueError('library_step.policy disagrees with GenerationResult.policy')
        if self.library_step.dual_library != self.dual_library:
            raise ValueError('library_step.dual_library disagrees with GenerationResult.dual_library')

        arch = tuple(self.policy_archive)
        if not arch or arch[0] != self.policy:
            raise ValueError('policy_archive must be non-empty with active policy at index 0')
        object.__setattr__(self, 'policy_archive', arch)
        object.__setattr__(self, 'dev_corpus', tuple(self.dev_corpus))

        if not isinstance(self.development_summary, dict) or not isinstance(self.validation_summary, dict):
            raise ValueError('development_summary and validation_summary must be dicts')
        if (self.held_summary is None) != (self.transfer_summary is None):
            raise ValueError('held_summary and transfer_summary must both be dicts or both be None')
        if self.held_summary is not None and (
            not isinstance(self.held_summary, dict) or not isinstance(self.transfer_summary, dict)
        ):
            raise ValueError('held_summary and transfer_summary must be dicts when provided')

        norm_bids = {}
        if self.bank_ids is not None:
            for split_name, ids in dict(self.bank_ids).items():
                id_tuple = tuple(str(x) for x in ids)
                if len(set(id_tuple)) != len(id_tuple):
                    raise ValueError(f'Duplicate task ID in bank_ids[{split_name!r}]')
                norm_bids[str(split_name)] = id_tuple
        object.__setattr__(self, 'bank_ids', norm_bids)

        cpu = _strict_int(self.cpu_ns, 'cpu_ns')
        if cpu < 0:
            raise ValueError('cpu_ns must be >= 0')
        object.__setattr__(self, 'cpu_ns', cpu)

    @property
    def accepted(self):
        return self.lineage_entry.accepted

    @property
    def promotion_kind(self):
        return self.lineage_entry.promotion_kind

    @property
    def promotion_reason(self):
        return self.lineage_entry.promotion_reason

    @property
    def holdout_evaluated(self):
        return self.held_summary is not None and self.transfer_summary is not None

    def summary_metrics(self):
        """Return orthogonal penalty-free generation metrics (zero hidden-row leakage on dev/val)."""
        dev_obs = observational_projection(self.development_summary)
        val_obs = observational_projection(self.validation_summary)
        metrics = dict(
            generation=self.generation,
            ablation_name=self.config.ablation_name,
            policy_id=self.policy.key,
            parent_id=self.incumbent_policy.key,
            accepted=self.accepted,
            promotion_kind=self.promotion_kind,
            promotion_reason=self.promotion_reason,
            changed_slots=list(self.lineage_entry.changed_slots),
            policy_nodes=ast_nodes(self.policy.body),
            num_task_primitives=len(self.dual_library.task_primitives),
            num_meta_primitives=len(self.dual_library.meta_primitives),
            archive_size=len(self.policy_archive),
            dev_corpus_size=len(self.dev_corpus),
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
            holdout_evaluated=self.holdout_evaluated,
            held_solved=None,
            held_consistent=None,
            held_overfit_count=None,
            held_solved_dag_gates=None,
            held_solved_compressed_nodes=None,
            held_mean_dag_gates_solved=None,
            transfer_solved=None,
            transfer_consistent=None,
            transfer_overfit_count=None,
            transfer_solved_dag_gates=None,
            transfer_solved_compressed_nodes=None,
            transfer_mean_dag_gates_solved=None,
        )
        if self.holdout_evaluated:
            h = self.held_summary
            tr = self.transfer_summary
            metrics.update(
                held_solved=int(h['solved']),
                held_consistent=int(h['consistent']),
                held_overfit_count=int(h['overfit_count']),
                held_solved_dag_gates=int(h['solved_dag_gates']),
                held_solved_compressed_nodes=int(h['solved_compressed_nodes']),
                held_mean_dag_gates_solved=h['mean_dag_gates_solved'],
                transfer_solved=int(tr['solved']),
                transfer_consistent=int(tr['consistent']),
                transfer_overfit_count=int(tr['overfit_count']),
                transfer_solved_dag_gates=int(tr['solved_dag_gates']),
                transfer_solved_compressed_nodes=int(tr['solved_compressed_nodes']),
                transfer_mean_dag_gates_solved=tr['mean_dag_gates_solved'],
            )
        return metrics

    def record(self):
        return dict(
            generation=self.generation,
            config=self.config.record(),
            incumbent_policy=self.incumbent_policy.record(),
            policy=self.policy.record(),
            initial_library=self.initial_library.record(),
            dual_library=self.dual_library.record(),
            policy_archive=[p.record() for p in self.policy_archive],
            dev_corpus=list(self.dev_corpus),
            lineage_entry=self.lineage_entry.record(),
            meta_search=(
                self.meta_search.record()
                if hasattr(self.meta_search, 'record') else dict(self.meta_search)
            ),
            library_step=self.library_step.record(),
            development_obs=observational_projection(self.development_summary),
            validation_obs=observational_projection(self.validation_summary),
            held=None if self.held_summary is None else _clean_holdout_summary(self.held_summary),
            transfer=None if self.transfer_summary is None else _clean_holdout_summary(self.transfer_summary),
            bank_ids={k: list(v) for k, v in self.bank_ids.items()},
            metrics=self.summary_metrics(),
            cpu_ns=self.cpu_ns,
            **({} if self.learning_cost is None else {"learning_cost": self.learning_cost}),
        )


# ---------------------------------------------------------------------------
# Subpoint 4.3.1.c2: Observational Generational Learning Phase
# ---------------------------------------------------------------------------

def _sync_summary_metadata(summary, policy, dual_library):
    """Synchronize `policy_id` and `library_*_primitives` when only `mabs_k` syntax changed."""
    tp_names = [p.name for p in dual_library.task_primitives]
    mp_names = [p.name for p in dual_library.meta_primitives]
    if (summary.get('policy_id') == policy.key
            and summary.get('library_task_primitives') == tp_names
            and summary.get('library_meta_primitives') == mp_names):
        return summary
    synced = dict(summary)
    synced['policy_id'] = policy.key
    synced['library_task_primitives'] = tp_names
    synced['library_meta_primitives'] = mp_names
    return synced


def _resolve_learning_banks(
    gen,
    cfg,
    *,
    task_banks=None,
    development_bank=None,
    validation_bank=None,
):
    """Extract `(dev_bank, val_bank)` ONLY, without reading `held` or `transfer`."""
    if (development_bank is None) != (validation_bank is None):
        raise ValueError(
            'development_bank and validation_bank must both be provided or both be None'
        )
    if development_bank is not None:
        dev_b = list(development_bank)
        val_b = list(validation_bank)
    elif task_banks is not None:
        if not isinstance(task_banks, dict) or 'development' not in task_banks or 'validation' not in task_banks:
            raise ValueError('task_banks must be a dict containing "development" and "validation"')
        dev_b = list(task_banks['development'])
        val_b = list(task_banks['validation'])
    else:
        generated = banks(
            cfg.seed,
            gen,
            cfg.bank_size,
            cfg.width,
            max_depth=cfg.task_max_depth,
            contract=cfg.contract,
            family=cfg.family,
        )
        dev_b = list(generated['development'])
        val_b = list(generated['validation'])

    if not dev_b or not val_b:
        raise ValueError('development_bank and validation_bank must be non-empty')
    dev_ids = {str(t['id']) for t in dev_b}
    val_ids = {str(t['id']) for t in val_b}
    if len(dev_ids) != len(dev_b) or len(val_ids) != len(val_b):
        raise ValueError('Duplicate task IDs inside development_bank or validation_bank')
    if not dev_ids.isdisjoint(val_ids):
        raise ValueError('development_bank and validation_bank must have disjoint task IDs')
    return dev_b, val_b


def evolve_generation(
    generation,
    incumbent_policy=ANCESTOR,
    *,
    config=None,
    dual_library=None,
    policy_archive=(),
    dev_corpus=(),
    task_banks=None,
    development_bank=None,
    validation_bank=None,
    held_bank=None,
    transfer_bank=None,
    incumbent_dev_summary=None,
    incumbent_val_summary=None,
    evaluate_holdout=False,
    extra_roots=(),
    roots_override=None,
    check=lambda: None,
    escape_tried_sigs=(),
):
    """Execute one generational RSI transition (`evolve_policy` -> `guarded_library_step` -> freeze -> holdouts).

    Strict Physical Isolation Boundary:
      - Steps 1..4 execute ONLY on `(development, validation)` via observational
        views, freezing `(final_policy, final_lib, final_archive, final_corpus, lineage_entry)`
        before `held` or `transfer` are ever resolved or touched.
      - Step 5 (`evaluate_holdout=True` only) resolves and validates `(held, transfer)`
        for anti-contamination and runs read-only `evaluate_frozen_holdouts`.
    """
    if current() is not None:
        clear_caches()
        # Calibration fixtures are process-global memoized. Normalize their state.
        from meta_search import _calibration_library_fixtures, _calibration_hindsight_fixtures
        _calibration_library_fixtures.cache_clear()
        _calibration_hindsight_fixtures.cache_clear()
    learning_mark = mark()
    start_ns = time.process_time_ns()
    check()

    gen = _strict_int(generation, 'generation')
    if gen < 0:
        raise ValueError(f'generation must be >= 0, got {gen}')
    _strict_bool(evaluate_holdout, 'evaluate_holdout')
    if (held_bank is None) != (transfer_bank is None):
        raise ValueError(
            'held_bank and transfer_bank must both be provided or both be None'
        )

    cfg = RSIConfig() if config is None else RSIConfig.from_record(config)
    if not isinstance(incumbent_policy, Policy):
        raise ValueError('incumbent_policy must be a Policy instance')

    init_lib = cfg.make_empty_library() if dual_library is None else dual_library
    if not isinstance(init_lib, DualLibrary):
        raise ValueError('dual_library must be a DualLibrary instance or None')

    bound_incumbent = init_lib.bind_policy(incumbent_policy, compress=False)
    init_archive = update_policy_archive(
        policy_archive,
        candidate_policies=(bound_incumbent,),
        dual_library=init_lib,
        compress=False,
        max_archive_size=cfg.max_archive_size,
    )
    init_corpus = update_dev_corpus(
        dev_corpus,
        dual_library=init_lib,
        max_corpus_size=cfg.max_corpus_size,
    )

    provision_start = time.process_time_ns()
    assay_banks=None
    # External task generation is not a cognitive operation; its CPU is reported separately.
    with scope(None):
        dev_b, val_b = _resolve_learning_banks(
            gen, cfg, task_banks=task_banks, development_bank=development_bank,
            validation_bank=validation_bank,
        )
        if cfg.use_val_bridge and (task_banks is not None or held_bank is not None or transfer_bank is not None or development_bank is not None or validation_bank is not None):
            raise ValueError('F bridge currently requires canonical generated banks')
        bridge_b = make_val_bridge(cfg.seed, cfg.bank_size, cfg.width,
            max_depth=cfg.task_max_depth, contract=cfg.contract, family=cfg.family) if cfg.use_val_bridge else ()
        if bridge_b:
            seen_ids = {t['id'] for t in (*dev_b, *val_b)}
            seen_truth = {tuple(t['expected']) for t in (*dev_b, *val_b)}
            if any(t['id'] in seen_ids or tuple(t['expected']) in seen_truth for t in bridge_b):
                raise ValueError('bridge conflicts with learning bank')
        if cfg.second_order_mode=='real_v1':
            assay_banks=provision_real_v1_banks(cfg,gen,bridge_b)
    provision_cpu_ns = time.process_time_ns() - provision_start

    # A finite commit escrow is an explicit part of the experimental capped policy.
    # Its use is reported separately from the hard ceiling.
    if cfg.transactional and current() is not None and current().limit is not None and cfg.meta_selection == 'batch':
        current().reserve_commit(min(250_000_000, current().limit // 10))
    if cfg.transactional and current() is not None:
        current().phase = "meta_search"
    # 1. Evolutionary 1st- and 2nd-order policy synthesis on `(dev_b, val_b)`
    meta_res = evolve_policy(
        bound_incumbent,
        dev_b,
        val_b,
        archive=init_archive,
        dual_library=init_lib,
        incumbent_dev_summary=incumbent_dev_summary,
        incumbent_val_summary=incumbent_val_summary,
        contract=cfg.contract,
        task_max_depth=cfg.task_max_depth,
        task_budget=cfg.task_budget,
        anytime_refine_budget=cfg.anytime_refine_budget,
        mutation_depth=cfg.mutation_depth,
        include_coadaptation=cfg.include_coadaptation,
        meta_limit=cfg.meta_limit,
        meta_frontier=cfg.meta_frontier,
        meta_selection=cfg.meta_selection,
        prefer_meta=bool(gen % 2),
        gate_mode=cfg.gate_mode,
        bridge_bank=bridge_b,
        bridge_budget=cfg.transfer_budget,
        transactional=cfg.transactional,
        escape_mode=cfg.escape_mode,escape_tried_sigs=escape_tried_sigs,
        meta_budget=cfg.meta_budget,
        max_evals=cfg.max_evals,
        max_conflicts=cfg.max_conflicts,
        min_resolve_ratio=cfg.min_resolve_ratio,
        min_effort_gain_ratio=cfg.min_effort_gain_ratio,
        use_cegar=cfg.use_cegar,
        use_hindsight=cfg.use_hindsight,
        use_occam_gate=cfg.use_occam_gate,
        allow_meta_queue=cfg.allow_meta_queue,
        allow_second_order=cfg.allow_second_order and not cfg.freeze_meta,
        freeze_meta=cfg.freeze_meta,
        second_order_mode=cfg.second_order_mode,
        meta_mutation_depth=cfg.meta_mutation_depth,
        assay_banks=assay_banks,
        extra_roots=extra_roots,
        roots_override=roots_override,
        verify_vm=cfg.verify_vm,
        check=check,
    )

    if cfg.transactional and current() is not None:
        current().phase = "policy_commit"
    mid_policy = meta_res.promoted
    mid_dev_summary = meta_res.promoted_dev
    mid_val_summary = meta_res.promoted_val
    mid_archive = update_policy_archive(
        init_archive,
        candidate_policies=(mid_policy,),
        dual_library=init_lib,
        compress=False,
        max_archive_size=cfg.max_archive_size,
    )

    # 2. Accumulate observational `consistent` ASTs from `development` ONLY
    accum_corpus = update_dev_corpus(
        init_corpus,
        mid_dev_summary,
        dual_library=init_lib,
        max_corpus_size=cfg.max_corpus_size,
    )

    # 3. Prepare the policy checkpoint before the optional Stitch transaction.
    # All cognitive checkpoint work is charged. On exhaustion the library
    # transaction is discarded and the already-certified policy survives.
    checkpoint = None
    if cfg.transactional and (cfg.use_stitch or cfg.meta_stitch_mode!='off'):
        idle = guarded_library_step(mid_policy, init_lib, dev_corpus=accum_corpus,
            development_bank=dev_b, validation_bank=val_b, policy_archive=mid_archive,
            baseline_val_summary=mid_val_summary, config=cfg, use_stitch=False, check=check)
        idle_lineage = resolve_generation_lineage(gen, bound_incumbent, meta_res, idle,
            arena=BundleQuotientArena(extra_ops=idle.dual_library.meta_extra_ops))
        checkpoint = (idle, idle.policy, idle.dual_library, idle.policy_archive,
            _sync_summary_metadata(mid_dev_summary, idle.policy, idle.dual_library),
            _sync_summary_metadata(mid_val_summary, idle.policy, idle.dual_library),
            idle.dev_corpus, idle_lineage)
    if cfg.transactional and current() is not None:
        current().phase = "library_commit" if cfg.use_stitch or cfg.meta_stitch_mode!='off' else "policy_commit"
    try:
        if checkpoint is not None and current() is not None and current().denied:
            raise BudgetExhausted('skip new library work after prior budget denial')
        # 3. Validation-guarded Stitch DualLibrary evolution & `mabs_k` policy compression
        lib_res = guarded_library_step(
            mid_policy,
            init_lib,
            dev_corpus=accum_corpus,
            development_bank=dev_b,
            validation_bank=val_b,
            bridge_bank=bridge_b,
            policy_archive=mid_archive,
            baseline_val_summary=mid_val_summary,
            baseline_dev_summary=mid_dev_summary,
            assay_banks=assay_banks,
            config=cfg,
            check=check,
        )

        final_policy = lib_res.policy
        final_lib = lib_res.dual_library
        final_archive = lib_res.policy_archive

        # If new `abs_k` task primitives were admitted & kept, refresh `development_summary`
        # under `(final_policy, final_lib)` so traces, compressed ASTs, and corpus reflect `final_lib`!
        if lib_res.admitted_task:
            final_dev_summary = evaluate(
                final_policy,
                dev_b,
                dual_library=final_lib,
                contract=cfg.contract,
                max_depth=cfg.task_max_depth,
                budget=cfg.task_budget,
                anytime_refine_budget=cfg.anytime_refine_budget,
                record_traces=True,
                verify_vm=cfg.verify_vm,
                check=check,
            )
            final_corpus = update_dev_corpus(
                lib_res.dev_corpus,
                final_dev_summary,
                dual_library=final_lib,
                max_corpus_size=cfg.max_corpus_size,
            )
            final_val_summary = _sync_summary_metadata(
                lib_res.validation_summary, final_policy, final_lib
            )
        else:
            final_dev_summary = _sync_summary_metadata(mid_dev_summary, final_policy, final_lib)
            final_val_summary = _sync_summary_metadata(
                lib_res.validation_summary if lib_res.validation_summary is not None else mid_val_summary,
                final_policy,
                final_lib,
            )
            final_corpus = lib_res.dev_corpus

        # 4. Freeze net genealogical LineageEntry
        shared_arena = BundleQuotientArena(extra_ops=final_lib.meta_extra_ops)
        lineage_entry = resolve_generation_lineage(
            gen,
            bound_incumbent,
            meta_res,
            lib_res,
            arena=shared_arena,
        )

    except BudgetExhausted:
        if checkpoint is None:
            raise
        (lib_res, final_policy, final_lib, final_archive, final_dev_summary,
            final_val_summary, final_corpus, lineage_entry) = checkpoint
        lib_res = dc_replace(lib_res, guard_reason='u_budget:library_rollback',
            stitch_telemetry=dict(lib_res.stitch_telemetry, budget_rollback=True))

    bank_ids = dict(
        development=tuple(str(t['id']) for t in dev_b),
        validation=tuple(str(t['id']) for t in val_b),
    )

    if bridge_b:
        bank_ids["val_bridge"] = tuple(str(t["id"]) for t in bridge_b)
    learning_cpu_ns = time.process_time_ns() - start_ns
    learning_resources = difference(learning_mark)
    # 5. Post-freeze read-only evaluation on `held` (w) and `transfer` (w+1)
    if evaluate_holdout:
        with scope(None):
            held_b, trans_b = _resolve_holdout_banks(
                gen, cfg, dev_bank=dev_b, val_bank=val_b, task_banks=task_banks,
                held_bank=held_bank, transfer_bank=transfer_bank,
            )
        parent = current()
        weights = None if parent is None or parent.weights is None else tuple(parent.weights[k] for k in WEIGHT_KINDS)
        # Diagnostic holdouts do not consume the learner's budget.
        with scope(None if parent is None else Ledger(weights)):
            held_summary, transfer_summary = evaluate_frozen_holdouts(
                final_policy, final_lib, cfg=cfg, held_bank=held_b, transfer_bank=trans_b, check=check,
            )
        bank_ids['held'] = tuple(str(t['id']) for t in held_b)
        bank_ids['transfer'] = tuple(str(t['id']) for t in trans_b)
    else:
        held_summary = None
        transfer_summary = None

    return GenerationResult(
        generation=gen,
        config=cfg,
        incumbent_policy=bound_incumbent,
        policy=final_policy,
        initial_library=init_lib,
        dual_library=final_lib,
        policy_archive=final_archive,
        dev_corpus=final_corpus,
        lineage_entry=lineage_entry,
        meta_search=meta_res,
        library_step=lib_res,
        development_summary=final_dev_summary,
        validation_summary=final_val_summary,
        held_summary=held_summary,
        transfer_summary=transfer_summary,
        bank_ids=bank_ids,
        cpu_ns=time.process_time_ns() - start_ns,
        learning_cost=dict(cpu_ns=learning_cpu_ns, **({} if learning_resources is None else dict(learning_resources, rss_mb=rss_mb(), provisioning_cpu_ns=provision_cpu_ns, measured_learning_cpu_ns=learning_cpu_ns-provision_cpu_ns, **({"budget_exhausted": bool(current().denied), "denied_event": current().denied} if cfg.transactional else {})))),
    )


# ---------------------------------------------------------------------------
# Subpoint 4.3.1.c3a: Anti-Contamination Holdout Resolution & Read-Only Eval
# ---------------------------------------------------------------------------

def _validate_holdout_split(split_tasks, expected_width, split_name):
    """Verify width, ground-truth length, mask hygiene, unique IDs, and unique truth tables."""
    if not split_tasks:
        raise ValueError(f'{split_name} must be non-empty')
    seen_ids = set()
    seen_tts = set()
    expected_rows = 1 << int(expected_width)

    for task in split_tasks:
        if not isinstance(task, dict) or 'id' not in task or 'expected' not in task or 'width' not in task:
            raise ValueError(f'Invalid task dict in {split_name}: missing id, width, or expected')
        tid = str(task['id'])
        if tid in seen_ids:
            raise ValueError(f'Duplicate task ID {tid!r} inside {split_name}')
        seen_ids.add(tid)

        w = _strict_int(task['width'], f'{split_name}.width')
        if w != int(expected_width):
            raise ValueError(
                f'{split_name} task {tid!r} has width {w}, expected {expected_width}'
            )
        tt = tuple(int(b) for b in task['expected'])
        if len(tt) != expected_rows or any(b not in (0, 1) for b in tt):
            raise ValueError(f'Invalid expected truth table on task {tid!r} in {split_name}')
        if tt in seen_tts:
            raise ValueError(f'Duplicate truth table inside {split_name} on task {tid!r}')
        seen_tts.add(tt)
        verify_task_mask_hygiene(task)

    return seen_ids, seen_tts


def _resolve_holdout_banks(
    gen,
    cfg,
    *,
    dev_bank,
    val_bank,
    task_banks=None,
    held_bank=None,
    transfer_bank=None,
):
    """Resolve and strictly audit `(held_bank, transfer_bank)` for zero contamination.

    Enforces:
      1. Parity: `held_bank` and `transfer_bank` must both be provided or both be `None`
         (and similarly in `task_banks` when present).
      2. Widths: `held` has width `cfg.width`; `transfer` has width `cfg.width + 1`.
      3. Mask hygiene: partial-table tasks never leak hidden row bits into `visible_expected`.
      4. 4-way ID disjointness across `development`, `validation`, `held`, and `transfer`.
      5. Truth-table (`expected`) anti-contamination: `held` truth tables are pairwise
         unique and 100% disjoint from `development` and `validation` truth tables!
    """
    if not isinstance(cfg, RSIConfig):
        cfg = RSIConfig.from_record(cfg)
    gen = _strict_int(gen, 'generation')

    if (held_bank is None) != (transfer_bank is None):
        raise ValueError(
            'held_bank and transfer_bank must both be provided or both be None'
        )

    if held_bank is not None:
        held_b = list(held_bank)
        trans_b = list(transfer_bank)
    elif task_banks is not None and ('held' in task_banks or 'transfer' in task_banks):
        if not ('held' in task_banks and 'transfer' in task_banks):
            raise ValueError('task_banks must provide both "held" and "transfer" or neither')
        held_b = list(task_banks['held'])
        trans_b = list(task_banks['transfer'])
    else:
        generated = banks(
            cfg.seed,
            gen,
            cfg.bank_size,
            cfg.width,
            max_depth=cfg.task_max_depth,
            contract=cfg.contract,
            family=cfg.family,
        )
        held_b = list(generated['held'])
        trans_b = list(generated['transfer'])

    held_ids, held_tts = _validate_holdout_split(held_b, cfg.width, 'held_bank')
    trans_ids, _trans_tts = _validate_holdout_split(trans_b, cfg.width + 1, 'transfer_bank')

    dev_ids = {str(t['id']) for t in dev_bank}
    val_ids = {str(t['id']) for t in val_bank}
    if len(dev_ids) != len(dev_bank) or len(val_ids) != len(val_bank) or not dev_ids.isdisjoint(val_ids):
        raise ValueError('Invalid or overlapping IDs in development_bank / validation_bank')

    if not held_ids.isdisjoint(dev_ids | val_ids):
        raise ValueError('Task ID collision between held_bank and development/validation banks')
    if not trans_ids.isdisjoint(dev_ids | val_ids | held_ids):
        raise ValueError('Task ID collision between transfer_bank and other splits')

    train_tts = {
        tuple(int(b) for b in t['expected'])
        for t in tuple(dev_bank) + tuple(val_bank)
        if 'expected' in t and int(t.get('width', cfg.width)) == cfg.width
    }
    if not held_tts.isdisjoint(train_tts):
        raise ValueError(
            'Truth-table contamination: held_bank shares expected function with development_bank or validation_bank'
        )

    return held_b, trans_b


def evaluate_frozen_holdouts(
    policy,
    dual_library=EMPTY_LIBRARY,
    *,
    cfg,
    held_bank,
    transfer_bank,
    check=lambda: None,
):
    """Evaluate a frozen `(policy, dual_library)` pair on `held` (w) and `transfer` (w+1).

    Strictly read-only:
      - Synthesizes via `tasks.evaluate` (`solver_view(task)` only during search;
        `record_traces=False` so zero holdout traces ever enter Hindsight).
      - Applies `cfg.task_budget` on `held_bank` (`width == w`) and `cfg.transfer_budget`
        on `transfer_bank` (`width == w + 1`).
      - Never mutates `policy`, `dual_library`, `held_bank`, or `transfer_bank`.
    """
    if not isinstance(policy, Policy):
        raise ValueError('policy must be a Policy instance')
    lib = EMPTY_LIBRARY if dual_library is None else dual_library
    if not isinstance(lib, DualLibrary):
        raise ValueError('dual_library must be a DualLibrary instance or None')
    if not isinstance(cfg, RSIConfig):
        cfg = RSIConfig.from_record(cfg)

    _validate_holdout_split(held_bank, cfg.width, 'held_bank')
    _validate_holdout_split(transfer_bank, cfg.width + 1, 'transfer_bank')

    bound_pol = lib.bind_policy(policy, compress=False)

    held_summary = evaluate(
        bound_pol,
        held_bank,
        dual_library=lib,
        contract=cfg.contract,
        max_depth=cfg.task_max_depth,
        budget=cfg.task_budget,
        anytime_refine_budget=cfg.anytime_refine_budget,
        record_traces=False,
        verify_vm=cfg.verify_vm,
        check=check,
    )
    transfer_summary = evaluate(
        bound_pol,
        transfer_bank,
        dual_library=lib,
        contract=cfg.contract,
        max_depth=cfg.task_max_depth,
        budget=cfg.transfer_budget,
        anytime_refine_budget=cfg.anytime_refine_budget,
        record_traces=False,
        verify_vm=cfg.verify_vm,
        check=check,
    )

    held_summary = _sync_summary_metadata(held_summary, bound_pol, lib)
    transfer_summary = _sync_summary_metadata(transfer_summary, bound_pol, lib)
    return held_summary, transfer_summary
