"""Non-read-once modular Boolean circuit task families and zero-leakage solver views (Point 2.2)."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import itertools
import random

from core import C, V
from circuit import CircuitDAG, verify_task_mask_hygiene

CONTRACTS = ('extensional', 'mcsp', 'inductive', 'hybrid')
MODULAR_FAMILIES = ('mux_routing', 'arith_carry', 'cmp_equiv', 'shared_dag')


def validate_contract_name(contract):
    if contract not in CONTRACTS:
        raise ValueError(f'Unknown evaluation contract {contract!r}; expected one of {CONTRACTS}')
    return contract


def uses_mcsp(contract):
    return validate_contract_name(contract) in ('mcsp', 'hybrid')


def uses_inductive(contract):
    return validate_contract_name(contract) in ('inductive', 'hybrid')


def macro_not(x):
    return C('op_diff', 1, x)


def macro_mux(s, a, b):
    return C('op_or', C('op_and', s, a), C('op_diff', b, s))


def macro_eq2(a, b):
    return macro_not(C('op_xor', a, b))


def macro_prop_carry(a, b, cin):
    return C('op_or', C('op_and', a, b), C('op_and', cin, C('op_xor', a, b)))


def macro_carry3(a, b, cin):
    return C('op_or', C('op_and', a, b), C('op_and', cin, C('op_or', a, b)))


LATENT_MOTIFS = {
    'mux': macro_mux,
    'eq2': macro_eq2,
    'prop_carry': macro_prop_carry,
    'carry3': macro_carry3,
}


@lru_cache(maxsize=8)
def read_once_masks(width):
    """Exact pin-counting enumeration of ALL read-once functions over `{op_and, op_or, op_xor, op_diff}`."""
    width = int(width)
    rows = 1 << width
    full_mask = (1 << rows) - 1

    # Subset `0` has constants `{0, full_mask}`
    by_subset = {0: {0, full_mask}}
    for k in range(width):
        bit_pos = width - 1 - k
        m = 0
        for r in range(rows):
            if (r >> bit_pos) & 1:
                m |= (1 << r)
        # Single-variable subset `(1 << k)` with optional unary `op_diff(1, f)` / `op_xor(1, f)`
        by_subset[1 << k] = {m, full_mask ^ m}

    for pop in range(2, width + 1):
        for subset in range(1, 1 << width):
            if subset.bit_count() != pop:
                continue
            funcs = set()
            sub = (subset - 1) & subset
            while sub > 0:
                other = subset ^ sub
                if sub < other and sub in by_subset and other in by_subset:
                    for f1 in by_subset[sub]:
                        for f2 in by_subset[other]:
                            cands = (
                                f1 & f2,
                                f1 | f2,
                                f1 ^ f2,
                                f1 & (full_mask ^ f2),
                                f2 & (full_mask ^ f1),
                            )
                            for g in cands:
                                funcs.add(g)
                                funcs.add(full_mask ^ g)
                sub = (sub - 1) & subset
            by_subset[subset] = funcs

    all_ro = set()
    for s_funcs in by_subset.values():
        all_ro.update(s_funcs)
    return frozenset(all_ro)


def _truth_tuple_to_mask(bits):
    m = 0
    for idx, b in enumerate(bits):
        if b:
            m |= (1 << idx)
    return m


def _essential_var_count(bits, width):
    rows = 1 << width
    cnt = 0
    for k in range(width):
        step = 1 << (width - 1 - k)
        if any(bits[r] != bits[r ^ step] for r in range(rows) if (r & step) == 0):
            cnt += 1
    return cnt


@dataclass(frozen=True)
class BlueprintEntry:
    family: str
    width: int
    expected: tuple
    truth_mask: int
    reference_term: tuple
    dag_gates: int
    tree_gates: int
    shared_gates: int
    depth: int
    essential_vars: int


def _yield_family_blueprints(width, max_depth):
    vars_v = [V(f'x{i}') for i in range(width)]
    lits = vars_v + [macro_not(v) for v in vars_v]

    # 1. `mux_routing`: `mux(s, a, b)` over variables & negated leaves
    for s in vars_v + [macro_not(v) for v in vars_v]:
        for a in lits:
            for b in lits:
                if a == b:
                    continue
                yield 'mux_routing', macro_mux(s, a, b)
    if max_depth >= 4 and width >= 4:
        for s0, s1, a, b, c in itertools.permutations(vars_v, min(5, width)):
            yield 'mux_routing', macro_mux(s0, macro_mux(s1, a, b), c)

    # 2. `arith_carry`: carry, propagate-carry, and carry-xor-sum motifs
    for a, b, c in itertools.permutations(vars_v, 3):
        yield 'arith_carry', macro_carry3(a, b, c)
        yield 'arith_carry', macro_prop_carry(a, b, c)
        for na in (a, macro_not(a)):
            yield 'arith_carry', C('op_xor', C('op_and', na, b), C('op_or', b, c))
            yield 'arith_carry', C('op_xor', a, C('op_diff', b, C('op_and', a, c)))

    # 3. `cmp_equiv`: equality / conditional equivalence motifs
    for a, b, c in itertools.permutations(vars_v, 3):
        yield 'cmp_equiv', C('op_and', macro_eq2(a, b), C('op_or', b, c))
        yield 'cmp_equiv', C('op_xor', macro_eq2(a, b), C('op_and', a, c))
        yield 'cmp_equiv', C('op_diff', macro_eq2(a, c), C('op_and', b, c))
    if width >= 4:
        for a, b, c, d in itertools.permutations(vars_v, 4):
            yield 'cmp_equiv', C('op_and', macro_eq2(a, b), macro_eq2(c, d))
            yield 'cmp_equiv', C('op_or', C('op_and', a, b), macro_eq2(c, d))

    # 4. `shared_dag`: explicit CSE wire-sharing `w = x_i ^ x_j` or `w = x_i & x_j` reused twice!
    for i in range(width):
        for j in range(i + 1, width):
            w_xor = C('op_xor', vars_v[i], vars_v[j])
            for k in range(width):
                if k in (i, j):
                    continue
                vk = vars_v[k]
                yield 'shared_dag', macro_mux(w_xor, vk, vars_v[i])
                yield 'shared_dag', macro_mux(w_xor, macro_not(vk), vars_v[i])
                yield 'shared_dag', macro_mux(w_xor, vk, macro_not(vars_v[i]))
                yield 'shared_dag', C('op_or', C('op_and', w_xor, vk), C('op_diff', vars_v[i], w_xor))


@lru_cache(maxsize=16)
def modular_catalog(width, max_depth=3):
    """Build deterministic catalog of certified non-read-once modular blueprints per family."""
    width = int(width)
    max_depth = int(max_depth)
    ro_masks = read_once_masks(width) if width <= 4 else frozenset()

    by_fam = {f: {} for f in MODULAR_FAMILIES}
    for fam, term in _yield_family_blueprints(width, max_depth):
        dag = CircuitDAG.from_ast(term)
        if dag.depth > max_depth or dag.dag_gates < 2:
            continue
        tt = dag.eval_truth_table(width)
        tmask = _truth_tuple_to_mask(tt)
        if ro_masks and tmask in ro_masks:
            continue
        ess = _essential_var_count(tt, width)
        if ess < min(3, width):
            continue
        prev = by_fam[fam].get(tt)
        entry = BlueprintEntry(
            family=fam,
            width=width,
            expected=tt,
            truth_mask=tmask,
            reference_term=term,
            dag_gates=dag.dag_gates,
            tree_gates=dag.tree_gates,
            shared_gates=dag.shared_gates,
            depth=dag.depth,
            essential_vars=ess,
        )
        if prev is None or (entry.dag_gates, entry.tree_gates, entry.depth) < (
            prev.dag_gates, prev.tree_gates, prev.depth
        ):
            by_fam[fam][tt] = entry

    return {fam: tuple(entries.values()) for fam, entries in by_fam.items()}


def stratified_inductive_mask(expected, width, seed, hidden_pairs=None):
    """Hold out balanced `(0-row, 1-row)` test pairs while preserving essential-variable sensitivity."""
    rows = 1 << width
    full_mask = (1 << rows) - 1
    zeros = [idx for idx, b in enumerate(expected) if int(b) == 0]
    ones = [idx for idx, b in enumerate(expected) if int(b) == 1]
    if not zeros or not ones:
        raise ValueError('Cannot build stratified inductive mask for constant truth table')

    n_pairs = (1 if width <= 3 else 2) if hidden_pairs is None else max(1, int(hidden_pairs))
    n_pairs = min(n_pairs, len(zeros), len(ones), (rows // 2) - 1)
    rng = random.Random(f'mask:{width}:{seed}:{expected}')

    best_mask = None
    orig_ess = _essential_var_count(expected, width)
    for _ in range(32):
        hz = rng.sample(zeros, n_pairs)
        ho = rng.sample(ones, n_pairs)
        cand_mask = full_mask
        for r in hz + ho:
            cand_mask &= ~(1 << r)
        # Check observed sensitivity preserves as many essential variables as possible
        obs_ess = 0
        for v_idx in range(width):
            step = 1 << (width - 1 - v_idx)
            if any(
                expected[a] != expected[a ^ step]
                for a in range(rows)
                if (a & step) == 0 and ((cand_mask >> a) & 1) and ((cand_mask >> (a ^ step)) & 1)
            ):
                obs_ess += 1
        if obs_ess >= orig_ess:
            best_mask = cand_mask
            break
        if best_mask is None:
            best_mask = cand_mask

    vis = tuple(int(expected[r]) if ((best_mask >> r) & 1) else 0 for r in range(rows))
    return best_mask, vis


def solver_view(task):
    """Physically strip `'expected'` and return a zero-leakage observational task dict."""
    verify_task_mask_hygiene(task)
    width = int(task['width'])
    contract = validate_contract_name(task.get('contract', 'hybrid'))
    rows = 1 << width
    full_mask = (1 << rows) - 1
    obs_mask = task.get('observed_mask')

    if obs_mask is None:
        if uses_inductive(contract):
            raise ValueError(f'Contract {contract!r} requires observed_mask on task {task.get("id")!r}')
        active_mask = full_mask
        vis = tuple(int(b) for b in task['expected'])
    else:
        active_mask = int(obs_mask) & full_mask
        vis = tuple(int(b) for b in task['visible_expected'])

    out = dict(
        id=str(task['id']),
        width=width,
        family=task.get('family', 'modular'),
        contract=contract,
        observed_mask=active_mask,
        visible_expected=vis,
    )
    if 'expected' in out:
        raise AssertionError('expected leaked into solver_view')
    return out


def identifiability(sv, *, catalog_max_depth=None):
    """Count compatible truth tables, not programs; depends ONLY on visible data.

    Catalog restriction is a diagnostic prior, not the full synthesizer grammar.
    No inference about the hidden labels or generator likelihood is made.
    """
    if 'expected' in sv:
        raise ValueError('identifiability requires a solver_view')
    width = int(sv['width'])
    rows = 1 << width
    mask = int(sv['observed_mask'])
    visible = tuple(sv['visible_expected'])
    if not 0 < mask < (1 << rows) or len(visible) != rows:
        raise ValueError('Invalid observation mask or visible table')
    if any(b not in (0, 1) or (b and not (mask >> i) & 1) for i, b in enumerate(visible)):
        raise ValueError('Invalid visible truth table')
    missing = rows - mask.bit_count()
    out = dict(rows=rows, observed=rows-missing, hidden=missing,
               regime='fully_specified' if missing == 0 else 'induction',
               unrestricted_completions=1 << missing,
               unrestricted_identifiable=(missing == 0))
    if catalog_max_depth is not None:
        cat = modular_catalog(width, max_depth=catalog_max_depth)
        fam = sv.get('family', 'modular')
        if fam != 'modular' and fam not in cat:
            raise ValueError('Unknown catalog family')
        target = _truth_tuple_to_mask(visible)
        compatible = {b.truth_mask for f, entries in cat.items()
                      if fam == 'modular' or fam == f for b in entries
                      if (b.truth_mask & mask) == target}
        out.update(catalog_depth=catalog_max_depth, catalog_completions=len(compatible),
                   catalog_identifiable=len(compatible) == 1)
    return out


def fully_specified_task(task, *, contract='extensional'):
    """External experiment builder only: same target, all rows disclosed deliberately."""
    if contract not in ('extensional', 'mcsp'):
        raise ValueError('Fully specified task requires extensional or mcsp contract')
    verify_task_mask_hygiene(task)
    return dict(id=str(task['id']), width=int(task['width']), family=task.get('family', 'modular'),
                expected=tuple(task['expected']), contract=contract)


def make_bank(
    seed,
    count=6,
    width=3,
    *,
    excluded=(),
    family='modular',
    max_depth=3,
    contract='hybrid',
):
    """Sample `count` distinct certified modular tasks disjoint from `excluded` truth tables."""
    validate_contract_name(contract)
    width = int(width)
    count = int(count)
    max_depth = int(max_depth)
    cat = modular_catalog(width, max_depth=max_depth)

    if family == 'modular':
        fams = MODULAR_FAMILIES
    elif family in MODULAR_FAMILIES:
        fams = (family,)
    else:
        raise ValueError(f'Unknown task family {family!r}')

    excl_set = {tuple(int(b) for b in tt) for tt in excluded}
    rng = random.Random(f'bank:{seed}:{width}:{max_depth}:{family}')

    buckets = {}
    for f in fams:
        avail = [bp for bp in cat[f] if bp.expected not in excl_set]
        rng.shuffle(avail)
        buckets[f] = avail

    chosen = []
    seen_tt = set(excl_set)
    cursors = {f: 0 for f in fams}
    while len(chosen) < count:
        progressed = False
        for f in fams:
            if len(chosen) >= count:
                break
            b_list = buckets[f]
            while cursors[f] < len(b_list) and b_list[cursors[f]].expected in seen_tt:
                cursors[f] += 1
            if cursors[f] < len(b_list):
                bp = b_list[cursors[f]]
                cursors[f] += 1
                seen_tt.add(bp.expected)
                chosen.append(bp)
                progressed = True
        if not progressed:
            break

    if len(chosen) < count:
        raise ValueError(
            f'Exhausted distinct modular tasks for width={width}, max_depth={max_depth}, '
            f'family={family!r}, contract={contract!r} (found {len(chosen)}/{count})'
        )

    tasks_out = []
    for idx, bp in enumerate(chosen):
        tid = hashlib.sha256(
            f'{seed}:{width}:{family}:{contract}:{idx}:{bp.expected}'.encode('utf-8')
        ).hexdigest()[:16]
        t_dict = dict(
            id=tid,
            width=width,
            family=bp.family,
            contract=contract,
            expected=bp.expected,
        )
        if uses_inductive(contract):
            omask, vis = stratified_inductive_mask(bp.expected, width, f'{seed}:{idx}')
            t_dict['observed_mask'] = omask
            t_dict['visible_expected'] = vis
            verify_task_mask_hygiene(t_dict)
        tasks_out.append(t_dict)
    return tasks_out


def banks(seed, generation, count, width, max_depth=3, contract='hybrid', family='modular'):
    """Generate strictly isolated `(development, validation, held, transfer)` task banks.

    Invariants:
      1. `held` (`width`) and `transfer` (`width + 1`) depend ONLY on `seed` (fixed across `generation`).
      2. `held`, `validation`, and `development` have pairwise disjoint truth tables `expected`
         and pairwise disjoint task `id`s!
    """
    validate_contract_name(contract)
    held = make_bank(
        f'held:{seed}', count=count, width=width,
        family=family, max_depth=max_depth, contract=contract,
    )
    held_tt = [t['expected'] for t in held]
    validation = make_bank(
        f'val:{seed}:{generation}', count=count, width=width,
        excluded=held_tt, family=family, max_depth=max_depth, contract=contract,
    )
    val_tt = [t['expected'] for t in validation]
    development = make_bank(
        f'dev:{seed}:{generation}', count=count, width=width,
        excluded=held_tt + val_tt, family=family, max_depth=max_depth, contract=contract,
    )
    transfer = make_bank(
        f'transfer:{seed}', count=count, width=int(width) + 1,
        family=family, max_depth=max_depth, contract=contract,
    )
    return dict(
        development=development,
        validation=validation,
        held=held,
        transfer=transfer,
    )


def make_val_bridge(seed, count=6, width=3, *, max_depth=3, contract='hybrid', family='modular'):
    """External fixed w+1 bank, excluded from the diagnostic transfer bank.

    Call outside the learner ledger. Different width makes collision with
    w-wide learning/held truth tables impossible; IDs are checked explicitly.
    """
    reference = banks(seed, 0, count, width, max_depth, contract, family)
    bridge = make_bank(f'val_bridge_v1:{seed}', count=count, width=width+1,
                       excluded=[t['expected'] for t in reference['transfer']],
                       max_depth=max_depth, contract=contract, family=family)
    ids = {t['id'] for b in reference.values() for t in b}
    truth = {tuple(t['expected']) for b in reference.values() for t in b}
    if any(t['id'] in ids or tuple(t['expected']) in truth for t in bridge):
        raise ValueError('val_bridge contamination')
    return tuple(bridge)


def provision_g2_inner_banks(seed, generation, outer_banks, outer_bridge, *, family='modular', max_depth=3, contract='hybrid'):
    """External provisioner: full truth tables used only to exclude collisions.

    Returns new training/validation/bridge tasks; never return outer holdouts
    to a learner. Call before entering the metered decision scope.
    """
    required = ('development','validation','held','transfer')
    outer = tuple(t for name in required for t in outer_banks[name]) + tuple(outer_bridge)
    excluded = [t['expected'] for t in outer]
    seen_ids = {t['id'] for t in outer}
    salt = f'g2_meta_inner_v1:{seed}:{generation}'
    result = []
    for label,width in (('dev',3),('val',3),('bridge',4)):
        bank = make_bank(f'{salt}:{label}', 2, width, excluded=excluded,
                         family=family, max_depth=max_depth, contract=contract)
        if any(t['id'] in seen_ids for t in bank):
            raise ValueError('inner bank ID collision')
        seen_ids.update(t['id'] for t in bank)
        excluded.extend(t['expected'] for t in bank)
        result.append(tuple(bank))
    return tuple(result)
