"""Sprint 2 preflight: paired actual object-learning assays, not fixture rewards.

This orchestrator is intentionally not called by historical promotion. The
caller supplies the real learner, so no reverse dependency into meta_search
is needed. Outer promotion integration and independent campaign audit remain
separate work. Both arms share the same frozen starting object policy/library,
learning banks, logical caps and expansion caps. Bridge labels are never
passed into the learner.
"""
from core import C, HOLE, SCORE, paths, replace, clear_caches, tuples
from policy import Policy
from resource_meter import Ledger, BudgetExhausted, current, scope, WEIGHT_KINDS, mark, difference
from tasks import evaluate, observational_projection, bank_u, escape_local_check
from stitch import extract_task_candidates, score_and_admit


class SubLedger(Ledger):
    """Independent local ceiling with charge-through to the single outer ledger."""
    def __init__(self, parent, limit):
        if parent is None or parent.weights is None:
            raise ValueError('metered parent required')
        super().__init__(tuple(parent.weights[k] for k in WEIGHT_KINDS), limit)
        self.parent = parent

    def charge(self, kind, n=1):
        if kind not in self.counts or type(n) is not int or n < 0:
            raise ValueError('invalid logical event')
        inc = self.weights.get(kind, 0) * n
        ceiling = self.limit if self.work_limit is None else self.work_limit
        if ceiling is not None and self.spent + inc > ceiling:
            # Local denial must not mark the parent's budget exhausted.
            return super().charge(kind, n)
        try:
            self.parent.charge(kind, n)
        except BudgetExhausted:
            self.denied = dict(self.parent.denied or {}, parent_exhausted=True)
            raise
        super().charge(kind, n)


def object_mutation_roots(policy, depth):
    if depth not in (1, 2):
        raise ValueError('preflight object mutation depth must be 1 or 2')
    components = list(policy.components)
    roots = []
    for i in range(3):
        for path in paths(components[i]):
            edited = components.copy()
            edited[i] = replace(components[i], path, (HOLE, SCORE, depth))
            roots.append(C('policy_bundle', *edited))
    edited = components.copy()
    edited[0] = edited[2] = (HOLE, SCORE, depth)
    roots.append(C('policy_bundle', *edited))
    return tuple(dict.fromkeys(roots))


def compose_mechanism(snapshot, mechanism, lib):
    # Expand before binding: separately learned macro namespaces cannot alias.
    objects = snapshot.expanded_components()[:3]
    meta = mechanism.expanded_components()[3:]
    return lib.bind_policy(Policy(*(objects + meta)), compress=False)


def _bank_identity(bank):
    # Training/bridge IDs may be compared without inspecting hidden labels.
    return tuple(str(t['id']) for t in bank)


def validate_contextual_macro(policy, retained, name, val, *, task_budget, active_limit=2, anytime_refine_budget=80):
    """One-macro empirical admission. Only disjoint prior validation is allowed.

    Compare identical solver views with no visible macro and with a probe of
    the proposed macro; charge all evaluations, including failed proposals.
    No hidden correctness field participates. Positive balance is necessary,
    never sufficient to prove generalization to a future bank.
    """
    before = mark()
    prim = next(p for p in retained.task_primitives if p.name == name)
    bound = retained.bind_policy(policy, compress=False)
    episodes = []
    for t in val:
        kw = dict(dual_library=retained, active_limit=active_limit, budget=task_budget,
                  anytime_refine_budget=anytime_refine_budget, record_traces=False)
        ref = observational_projection(evaluate(bound, (t,), activation_evidence={}, **kw))
        cand = observational_projection(evaluate(bound, (t,), activation_probe_names=(name,), **kw))
        comp = escape_local_check(cand, ref)
        # Equal zero consistency is not itself a loss; the bank as a whole
        # must contain at least one consistent episode.
        local_ok = comp['passed'] or (not ref['consistent'] and not cand['consistent'])
        episodes.append(dict(id=t['id'], activated=name in cand['contextual_memory']['episodes'][t['id']]['visible_productions'],
            ref_U=bank_u(ref), cand_U=bank_u(cand), saving_U=bank_u(ref)-bank_u(cand),
            ref_consistent=ref['consistent'], cand_consistent=cand['consistent'],
            ref_expansions=ref['total_expansions'], cand_expansions=cand['total_expansions'],
            local_ok=local_ok, comparison=comp))
    total = sum(e['saving_U'] for e in episodes)
    active = [e for e in episodes if e['activated']]
    admitted = bool(active and total > 0 and all(e['local_ok'] for e in episodes)
                   and sum(e['cand_consistent'] for e in episodes) > 0
                   and sum(e['cand_expansions']-e['ref_expansions'] for e in episodes) <= 0)
    return dict(name=name, definition=prim.record(), policy_key=bound.key, admitted=admitted,
                episodes=episodes, total_saving_U=total, n_activated=len(active),
                rho_numerator=sum(e['saving_U']>0 for e in active), rho_denominator=len(active),
                mean_saving_numerator=sum(e['saving_U'] for e in active), mean_saving_denominator=len(active),
                total_cost=difference(before))


def contextual_acquisition_step(policy, lib, dev_obs, val, *, task_budget, active_limit, evidence_mode=False, anytime_refine_budget=80):
    """Diagnostic A.2 contract: discover from real inner corpus, guard on inner val.

    This is not yet a production promotion rule. Both arms use the same rule;
    any failed or truncated proposal leaves the input library unchanged.
    """
    before = mark()
    corpus = tuple(tuples(r['term']) for r in dev_obs['rows']
                   if r.get('consistent') and r.get('term') is not None)
    candidates = extract_task_candidates(corpus, lib, policy=policy, max_candidates=6, assay_tasks=())
    selected, decisions, _ = score_and_admit(policy, candidates, max_admit=1)
    proposed = lib
    for c in selected:
        proposed = proposed.add_task_candidate(c)
    discovery_cost = difference(before)
    report = dict(corpus_size=len(corpus), candidates=[c.record() for c in candidates],
                  decisions=decisions, proposed_names=[p.name for p in proposed.task_primitives[len(lib.task_primitives):]],
                  accepted=False, reason='no_proposal', discovery_cost=discovery_cost)
    if proposed != lib and evidence_mode:
        evidence = {}
        for p in proposed.task_primitives[len(lib.task_primitives):]:
            if p.arity <= 2:
                evidence[p.name] = validate_contextual_macro(policy, proposed, p.name, val,
                    task_budget=task_budget, active_limit=active_limit, anytime_refine_budget=anytime_refine_budget)
        accepted = any(e['admitted'] for e in evidence.values())
        report.update(accepted=accepted, reason='empirical_val_gain' if accepted else 'empirical_val_rejected', evidence=evidence)
        if accepted:
            lib = proposed
    elif proposed != lib:
        ref = observational_projection(evaluate(policy, val, dual_library=lib, active_limit=active_limit,
                                      budget=task_budget, record_traces=False))
        cand = observational_projection(evaluate(policy, val, dual_library=proposed, active_limit=active_limit,
                                       budget=task_budget, record_traces=False))
        comp = escape_local_check(cand, ref)
        accepted = comp['passed'] and bank_u(cand) < bank_u(ref) and cand['total_expansions'] <= ref['total_expansions']
        report.update(accepted=accepted, reason='contextual_val_gain' if accepted else 'contextual_val_rejected',
                      val_reference=ref, val_candidate=cand, comparison=comp)
        if accepted:
            lib = proposed
    report['total_cost'] = difference(before)
    return lib, report


def run_productivity_assay(snapshot, reference, candidate, lib, dev, val, bridge, *, learner,
                           learning_u_limit, bridge_u_limit, task_budget=100, bridge_budget=150,
                           depth=2, meta_budget=20, meta_limit=24, max_evals=2, active_limit=2,
                           acquire_library=False, acquisition_u_limit=None, evidence_mode=False,
                           anytime_refine_budget=None):
    parent = current()
    if parent is None or parent.weights is None or parent.denied:
        raise ValueError('assay requires a healthy parent logical ledger')
    if any(type(x) is not int or x <= 0 for x in (learning_u_limit, bridge_u_limit)):
        raise ValueError('positive fixed assay caps required')
    if acquisition_u_limit is not None and (not acquire_library or type(acquisition_u_limit) is not int or acquisition_u_limit <= 0):
        raise ValueError('invalid acquisition reserve')
    dev, val, bridge = tuple(dev), tuple(val), tuple(bridge)
    ids = tuple(_bank_identity(b) for b in (dev,val,bridge))
    if any(not x or len(x) != len(set(x)) for x in ids) or any(set(ids[i]) & set(ids[j]) for i in range(3) for j in range(i)):
        raise ValueError('disjoint nonempty learning and evaluation banks required')
    parent_before = parent.spent
    arm_results = []
    for label, mechanism in (('reference', reference), ('candidate', candidate)):
        learn = SubLedger(parent, learning_u_limit)
        arm_lib = lib
        acquisition = None
        with scope(learn):
            clear_caches()
            initial = compose_mechanism(snapshot, mechanism, lib)
            result = None
            try:
                # Explicit object-only roots: no nested second-order evaluation.
                result = learner(initial, dev, val, archive=(initial,), dual_library=lib,
                    roots_override=object_mutation_roots(initial, depth), freeze_meta=True,
                    allow_second_order=False, active_limit=active_limit, task_budget=task_budget,
                    mutation_depth=depth, meta_budget=meta_budget, meta_limit=meta_limit,
                    max_evals=max_evals, meta_frontier='slots_e1', meta_selection='batch',
                    transactional=True, gate_mode='pareto_u', escape_mode='off',
                    **({'anytime_refine_budget': anytime_refine_budget} if anytime_refine_budget is not None else {}))
            except BudgetExhausted:
                if parent.denied:
                    raise
            if parent.denied:
                raise BudgetExhausted('outer budget denied during assay')
            final = result.promoted if result is not None else initial
            if final.meta_components != initial.meta_components:
                raise AssertionError('frozen mechanism mutated during inner learning')
            if acquire_library and acquisition_u_limit is None:
                # Equal acquisition opportunity, even when only one arm proposes a macro.
                a_start = mark()
                if result is None:
                    acquisition = dict(accepted=False, reason='no_completed_learning', total_cost=difference(a_start))
                else:
                    try:
                        arm_lib, acquisition = contextual_acquisition_step(final, lib,
                            observational_projection(result.promoted_dev), val,
                            task_budget=task_budget, active_limit=active_limit)
                    except BudgetExhausted:
                        if parent.denied:
                            raise
                        acquisition = dict(accepted=False, reason='truncated_acquisition', total_cost=difference(a_start))
                        arm_lib = lib
        acquisition_ledger = None
        if acquire_library and acquisition_u_limit is not None:
            acquisition_ledger = SubLedger(parent, acquisition_u_limit)
            with scope(acquisition_ledger):
                a_start = mark()
                if result is None:
                    acquisition = dict(accepted=False, reason='no_completed_learning', total_cost=difference(a_start))
                else:
                    try:
                        arm_lib, acquisition = contextual_acquisition_step(final, lib,
                            observational_projection(result.promoted_dev), val, task_budget=task_budget,
                            active_limit=active_limit, evidence_mode=evidence_mode,
                            anytime_refine_budget=80 if anytime_refine_budget is None else anytime_refine_budget)
                    except BudgetExhausted:
                        if parent.denied:
                            raise
                        acquisition = dict(accepted=False, reason='truncated_acquisition', total_cost=difference(a_start))
                        arm_lib = lib
        bridge_ledger = SubLedger(parent, bridge_u_limit)
        bridge_result = None
        try:
            with scope(bridge_ledger):
                bridge_result = observational_projection(evaluate(final, bridge, dual_library=arm_lib,
                    active_limit=active_limit, budget=bridge_budget, record_traces=False,
                    **({'activation_evidence': (acquisition or {}).get('evidence', {})} if evidence_mode else {}),
                    **({'anytime_refine_budget': anytime_refine_budget} if anytime_refine_budget is not None else {})))
        except BudgetExhausted:
            if parent.denied:
                raise
        # Publication only, like the outer runner's record serialization; no
        # cognitive decisions or certification take place here.
        with scope(None):
            initial_record, final_record = initial.record(), final.record()
            acquired_record = arm_lib.record() if acquire_library else None
        arm_results.append(dict(arm=label, initial_policy=initial_record, final_policy=final_record,
            learning=learn.record(), bridge_cost=bridge_ledger.record(), bridge_obs=bridge_result,
            learning_returned=result is not None, promoted=bool(result and result.accepted),
            reason=None if result is None else result.promotion_reason,
            evaluated_candidates=0 if result is None else len(result.evaluated_candidates),
            **({'acquisition': acquisition, 'result_library': acquired_record} if acquire_library else {}),
            **({'acquisition_cost': acquisition_ledger.record()} if acquisition_ledger is not None else {})))
    used = parent.spent-parent_before
    if used != sum(a['learning']['U']+a['bridge_cost']['U']+a.get('acquisition_cost',{}).get('U',0) for a in arm_results):
        raise AssertionError('parent/child U accounting mismatch')
    ref, cand = arm_results
    comparison = None
    if ref['bridge_obs'] is not None and cand['bridge_obs'] is not None:
        # Diagnostic comparison only; no promotion is triggered in preflight.
        comp = escape_local_check(cand['bridge_obs'], ref['bridge_obs'])
        comparison = dict(no_coverage_or_occam_regression=comp['passed'],
            candidate_bridge_U=bank_u(cand['bridge_obs']), reference_bridge_U=bank_u(ref['bridge_obs']),
            candidate_consistent=cand['bridge_obs']['consistent'], reference_consistent=ref['bridge_obs']['consistent'])
    comparison_U = parent.spent-parent_before-used
    a3_status = {}
    if acquisition_u_limit is not None:
        complete = all(a['learning_returned'] and a['learning']['denied'] is None
            and a['acquisition_cost']['denied'] is None
            and a['acquisition']['reason'] not in ('no_completed_learning','truncated_acquisition')
            and a['bridge_cost']['denied'] is None and a['bridge_obs'] is not None
            for a in arm_results)
        informative = bool(complete and all(a['evaluated_candidates'] > 0 and a['bridge_obs']['consistent'] > 0
            for a in arm_results))
        a3_status = dict(assay_complete=complete, informative=informative,
            note='Diagnostic only; completed trials with no proposal are not evidence of acquisition.')
    return dict(schema='G2_preflight_real_assay_v1', learning_u_limit=learning_u_limit,
        bridge_u_limit=bridge_u_limit, parent_U=used+comparison_U, comparison_U=comparison_U, bank_ids=ids, arms=arm_results,
        comparison=comparison, mutation_depth=depth, meta_limit=meta_limit, meta_budget=meta_budget,
        max_evals=max_evals, active_limit=active_limit,
        **({'acquisition_u_limit':acquisition_u_limit,'evidence_mode':evidence_mode,'anytime_refine_budget':anytime_refine_budget,**a3_status} if acquisition_u_limit is not None else {}))


def real_v1_verdict(record):
    """Fail-closed observational promotion predicate for paired real assays."""
    arms = record.get('arms', ())
    complete = (len(arms) == 2 and record['shared']['denied'] is None
                and all(a['learning_returned'] and a['learning']['denied'] is None
                        and not a['learning_truncated'] and a['bridge_cost']['denied'] is None
                        and a['bridge_obs'] is not None for a in arms))
    informative = bool(complete and all(a['bridge_obs']['consistent'] > 0 for a in arms))
    if not informative:
        return dict(assay_complete=bool(complete), informative=False, accepted=False,
                    reason='real_v1:uninformative' if complete else 'real_v1:incomplete')
    ref, cand = [a['bridge_obs'] for a in arms]
    cr, cc, ur, uc = ref['consistent'], cand['consistent'], bank_u(ref), bank_u(cand)
    accepted = bool(cc >= cr and (uc < ur or (cc > cr and uc <= ur)))
    return dict(assay_complete=True, informative=True, accepted=accepted,
                reason='real_v1:bridge_productivity' if accepted else 'real_v1:no_strict_gain',
                comparison=dict(ref_consistent=cr,cand_consistent=cc,ref_U=ur,cand_U=uc,delta_U=uc-ur))


def executable_meta_closure(components, extra_ops):
    """Structural dependency closure, preserving definitions rather than inlining."""
    defs = {n: (n, tuple(ps), tuples(body)) for n, ps, body in extra_ops}
    seen = set()
    def visit(node):
        if not isinstance(node, tuple) or not node:
            return
        if node[0] in ('v', 'q', HOLE):
            return
        if node[0] == 'call' and node[1] in defs:
            name = node[1]
            if name not in seen:
                seen.add(name)
                visit(defs[name][2])
        for child in node[2:] if node[0] in ('call', 'partial') else node[1:]:
            visit(child)
    for comp in components:
        visit(comp)
    return tuple(defs[n] for n in sorted(seen))


def compose_mechanism_executable(snapshot, mechanism, lib):
    """Keep the original AST and executable namespace, never inline mabs."""
    # The mechanism must refer to the definitions it was created with. An
    # unrelated library with colliding names is not a valid transplant.
    if executable_meta_closure(mechanism.meta_components, mechanism.extra_ops) != executable_meta_closure(mechanism.meta_components, lib.meta_extra_ops):
        raise ValueError('mechanism/library executable definitions disagree')
    return lib.bind_policy(Policy(*(snapshot.object_components + mechanism.meta_components),
                                  extra_ops=lib.meta_extra_ops), compress=False)


def shareable_object_reference(left, right, lib_left, lib_right):
    """Reference sharing in global object mode; no learned object activation."""
    return (left.object_components == right.object_components
            and lib_left.task_primitives == lib_right.task_primitives
            and executable_meta_closure(left.object_components, left.extra_ops)
                == executable_meta_closure(right.object_components, right.extra_ops))


def real_v1_skip_reason(inc_dev, changed_slots, *, object_acquisition=False):
    if inc_dev['consistent'] <= 0:
        return 'real_v1:skipped_zero_dev_coverage'
    if not object_acquisition and tuple(changed_slots) == (3,):
        return 'real_v1:inactive_library_slot'
    return None


def run_meta_productivity_assay_shared(snapshot, reference, candidate, lib, dev, val, bridge, *, learner, candidate_lib=None):
    """Paired real assay with a single charged reference subaccount.

    Equal executable object views share observations; otherwise evaluate both
    references separately within the same 190M total reference ceiling. No
    additional budget is created by fallback. The active object mode is global
    (G2 keeps object acquisition disabled).
    """
    import copy
    parent = current()
    if parent is None or parent.weights is None or parent.denied:
        raise ValueError('healthy metered parent required')
    trial_lib = lib if candidate_lib is None else candidate_lib
    libs = (lib, trial_lib)
    dev, val, bridge = tuple(dev), tuple(val), tuple(bridge)
    ids = tuple(_bank_identity(b) for b in (dev,val,bridge))
    if tuple(map(len, ids)) != (2,2,2) or len(set(sum(ids, ()))) != 6:
        raise ValueError('exact disjoint 2+2+2 banks required')
    if any(t['width'] != w for b,w in zip((dev,val,bridge),(3,3,4)) for t in b):
        raise ValueError('wrong bank width')
    start = mark(); shared = SubLedger(parent,190_000_000); arms = []; shared_obs = None
    refs = []
    with scope(shared):
        try:
            clear_caches()
            initial = tuple(compose_mechanism_executable(snapshot,m,l) for m,l in zip((reference,candidate),libs))
            can_share = shareable_object_reference(*initial,*libs)
            for pol, arm_lib in zip(initial[:1] if can_share else initial, libs):
                d = observational_projection(evaluate(pol,dev,dual_library=arm_lib,budget=150,
                                      anytime_refine_budget=40,record_traces=True))
                v = observational_projection(evaluate(pol,val,dual_library=arm_lib,budget=150,
                                      anytime_refine_budget=40,record_traces=False))
                refs.append(dict(dev=d,val=v))
            if can_share:
                refs.append(refs[0])
            shared_obs = refs[0] if can_share else None
        except BudgetExhausted:
            if parent.denied: raise
    if len(refs) == 2 and shared.denied is None:
        for label, pol, arm_lib, ref in zip(('reference','candidate'),initial,libs,refs):
            learn = SubLedger(parent,300_000_000); result = None
            with scope(learn):
                try:
                    clear_caches()
                    d,v = copy.deepcopy(ref['dev']),copy.deepcopy(ref['val'])
                    for obs in (d,v):
                        obs['policy_id']=pol.key
                        obs['library_meta_primitives']=[p.name for p in arm_lib.meta_primitives]
                    result = learner(pol,dev,val,archive=(pol,),dual_library=arm_lib,
                        incumbent_dev_summary=d,incumbent_val_summary=v,
                        roots_override=object_mutation_roots(pol,2),freeze_meta=True,
                        allow_second_order=False,task_budget=150,anytime_refine_budget=40,
                        mutation_depth=2,meta_budget=20,meta_limit=24,max_evals=2,
                        meta_frontier='slots_e1',meta_selection='batch',transactional=True,
                        gate_mode='pareto_u',escape_mode='off')
                except BudgetExhausted:
                    if parent.denied: raise
            if parent.denied: raise BudgetExhausted('outer budget denied during shared assay')
            final = result.promoted if result is not None else pol
            if final.meta_components != pol.meta_components: raise AssertionError('inner mechanism mutated')
            truncated = bool(learn.denied is not None or (result and result.search_stats.get('batch_selection',{}).get('budget_exhausted',False)))
            eval_led = SubLedger(parent,205_000_000); obs = None
            if result is not None and not truncated:
                try:
                    with scope(eval_led):
                        obs = observational_projection(evaluate(final,bridge,dual_library=arm_lib,
                            budget=350,anytime_refine_budget=40,record_traces=False))
                except BudgetExhausted:
                    if parent.denied: raise
            with scope(None):
                a = dict(arm=label,initial_policy=pol.record(),final_policy=final.record(),
                         learning=learn.record(),learning_returned=result is not None,
                         learning_truncated=truncated,bridge_cost=eval_led.record(),bridge_obs=obs,
                         evaluated_candidates=0 if result is None else len(result.evaluated_candidates),
                         promoted=bool(result and result.accepted),reason=None if result is None else result.promotion_reason)
            arms.append(a)
    cost = difference(start)
    for k in WEIGHT_KINDS + ('obj_exp','meta_exp','U'):
        expected = shared.record()[k]+sum(a['learning'][k]+a['bridge_cost'][k] for a in arms)
        if cost[k] != expected: raise AssertionError('shared assay counter mismatch: '+k)
    if cost['U'] > 1_200_000_000: raise AssertionError('shared assay over cap')
    record = dict(schema='G2_meta_real_v1_shared_diagnostic',bank_ids=ids,
                  shared=shared.record(),shared_obs=shared_obs,arms=arms,parent_cost=cost,
                  parent_U=cost['U'],shared_limit=190_000_000,learning_u_limit=300_000_000,
                  bridge_u_limit=205_000_000,task_budget=150,bridge_budget=350,
                  anytime_refine_budget=40,depth=2,meta_budget=20,meta_limit=24,max_evals=2)
    if candidate_lib is not None or lib.meta_primitives or lib.task_primitives:
        record['reference_mode'] = 'shared' if len(refs)==2 and shared_obs is not None else 'separate_or_truncated'
        if shared_obs is None: record['separate_obs'] = refs
    record.update(real_v1_verdict(record))
    return record


def audit_real_v1_assay(record, banks, snapshot, reference, candidate, lib, *, candidate_lib=None, skip_reason=None):
    """Independent arithmetic, observational and mechanism-preservation checks.

    This is a record audit, not a repeat of the full inner search. The external
    caller reconstructs the isolated inner banks before passing them here.
    """
    from tasks import audit_observational_summary
    from resource_meter import KINDS
    if skip_reason is not None:
        expected=dict(schema='G2_meta_real_v1_skipped',reason=skip_reason,accepted=False,
                      assay_complete=False,informative=False,parent_U=0)
        if record!=expected: raise ValueError('invalid zero-cost real_v1 skip')
        return 1
    if record.get('schema')!='G2_meta_real_v1_shared_diagnostic':
        raise ValueError('invalid real_v1 assay schema')
    if tuple(tuple(b) for b in record['bank_ids'])!=tuple(_bank_identity(b) for b in banks):
        raise ValueError('real_v1 bank identity mismatch')
    limits=dict(shared_limit=190_000_000,learning_u_limit=300_000_000,bridge_u_limit=205_000_000,
                task_budget=150,bridge_budget=350,anytime_refine_budget=40,depth=2,
                meta_budget=20,meta_limit=24,max_evals=2)
    if any(record.get(k)!=v for k,v in limits.items()):raise ValueError('real_v1 configuration mismatch')
    def cost_check(cost,limit):
        if any(type(cost.get(k)) is not int or cost[k]<0 for k in KINDS+('U',)):
            raise ValueError('invalid real_v1 counter')
        if cost['U']!=sum(cost[k]*w for k,w in zip(WEIGHT_KINDS,(576,373,635))) or cost['U']>limit:
            raise ValueError('invalid real_v1 U or cap')
    cost_check(record['shared'],limits['shared_limit'])
    if record['shared'].get('limit')!=limits['shared_limit']:raise ValueError('real_v1 reference limit mismatch')
    cost_check(record['parent_cost'],1_200_000_000)
    libs=(lib,lib if candidate_lib is None else candidate_lib)
    initial=tuple(compose_mechanism_executable(snapshot,m,l) for m,l in zip((reference,candidate),libs))
    can_share=shareable_object_reference(*initial,*libs)
    checks=3
    shared_obs=record['shared_obs']
    if shared_obs is not None:
        if not can_share:raise ValueError('incompatible shared reference')
        for k,b in zip(('dev','val'),banks[:2]):
            checks+=audit_observational_summary(shared_obs[k],b,dual_library=lib)
            if shared_obs[k]['policy_id']!=initial[0].key:raise ValueError('shared reference policy mismatch')
    separate=record.get('separate_obs',())
    if separate:
        if can_share or len(separate)>2:raise ValueError('invalid separate reference')
        for idx,r in enumerate(separate):
            for k,b in zip(('dev','val'),banks[:2]):
                checks+=audit_observational_summary(r[k],b,dual_library=libs[idx])
                if r[k]['policy_id']!=initial[idx].key:raise ValueError('separate reference policy mismatch')
    arms=record['arms']
    if len(arms) not in (0,2):raise ValueError('invalid number of real_v1 arms')
    if arms and (record['shared']['denied'] is not None or (shared_obs is None and len(separate)!=2)):
        raise ValueError('real_v1 arms without complete initial reference')
    for i,a in enumerate(arms):
        if a['arm']!=('reference','candidate')[i]:raise ValueError('real_v1 arm ordering mismatch')
        start=Policy.from_record(a['initial_policy']);final=Policy.from_record(a['final_policy'])
        if start!=initial[i] or final.meta_components!=start.meta_components or final.extra_ops!=start.extra_ops:
            raise ValueError('real_v1 inner mechanism changed')
        if type(a['evaluated_candidates']) is not int or not 0<=a['evaluated_candidates']<=2:raise ValueError('real_v1 evaluation cap')
        for field,limit in (('learning',300_000_000),('bridge_cost',205_000_000)):
            cost_check(a[field],limit)
            if a[field].get('limit')!=limit:raise ValueError('real_v1 subaccount limit mismatch')
        if a['learning']['denied'] is not None and not a['learning_truncated']:raise ValueError('hidden learning truncation')
        if a['bridge_obs'] is not None:
            if a['learning_truncated'] or not a['learning_returned'] or a['bridge_cost']['denied'] is not None:
                raise ValueError('bridge after incomplete inner learning')
            if a['bridge_obs']['policy_id']!=final.key:raise ValueError('real_v1 bridge policy mismatch')
            checks+=audit_observational_summary(a['bridge_obs'],banks[2],dual_library=libs[i])
            if any(a['bridge_obs']['resource_cost'][k]!=a['bridge_cost'][k] for k in KINDS+('U',)):
                raise ValueError('real_v1 bridge cost mismatch')
    for k in KINDS+('U',):
        if record['parent_cost'][k]!=record['shared'][k]+sum(a['learning'][k]+a['bridge_cost'][k] for a in arms):
            raise ValueError('real_v1 parent counter mismatch')
    if record['parent_U']!=record['parent_cost']['U']:raise ValueError('real_v1 parent U mismatch')
    verdict=real_v1_verdict(record)
    if any(record.get(k)!=v for k,v in verdict.items()) or ('comparison' in record)!=('comparison' in verdict):
        raise ValueError('real_v1 verdict mismatch')
    return checks+len(arms)*3+2
