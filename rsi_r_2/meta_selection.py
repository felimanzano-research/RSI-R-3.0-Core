"""Deterministic batch scheduling and selection; no task/oracle access."""

def evaluation_plan(candidates, cap, prefer_meta=False, *, diverse=False, escape_candidate=None):
    """(index, changed slots, compound, kind). One global cap; alternate order,
    prefer underrepresented slots and complexity, borrow unused opportunities.
    Joint counts as object; its extra assay remains inside that candidate."""
    if escape_candidate is not None:
        ordinary=evaluation_plan(candidates, cap-1, prefer_meta, diverse=diverse)
        ordinary.insert(min(1,len(ordinary)),escape_candidate)
        return ordinary
    pending=list(candidates); result=[]; slots=[0]*6; complexity=[0,0]; orders=[0,0]; families={}
    while pending and len(result)<cap:
        preferred=(int(prefer_meta)+len(result))%2
        def rank(c):
            i, changed, compound, kind=c[:4]
            order=int(kind=='meta_only')
            return (orders[order], order!=preferred, min(slots[s] for s in changed),
                    complexity[int(compound)],
                    sum(families.get(o,0) for o in c[4])/max(1,len(c[4])) if diverse else 0, i)
        item=min(pending,key=rank); pending.remove(item); i,changed,compound,kind=item[:4]
        result.append(i); orders[int(kind=='meta_only')]+=1; complexity[int(compound)]+=1
        for s in changed: slots[s]+=1
        if diverse:
            for o in item[4]: families[o]=families.get(o,0)+1
    return result


def select_winner(logs, prefer_meta=False, *, object_ranking_mode="val_legacy", second_order_mode="legacy"):
    """Rank only gate-passing candidates. Alternate order precedence; within
    object order rank coverage, effort, compactness; within meta order rank
    improved slot count. Stable evaluation index breaks ties."""
    eligible=[(i,e) for i,e in enumerate(logs) if e['accepted']]
    if not eligible:return None
    def key(pair):
        i,e=pair; meta=e['delta']['kind']=='meta_only'
        if meta:
            if second_order_mode == 'real_v1':
                a=e['real_v1_assay']['comparison']
                score=(-a['cand_consistent'],a['delta_U'],a['cand_U'],e['policy']['nodes'])
            elif second_order_mode == 'legacy':
                a=e['second_order_assay']; score=(-len(a['improved_slots']),0,0,0)
            else:
                raise ValueError('unknown second-order ranking')
        elif object_ranking_mode == 'three_bank_u':
            b=e['bridge_comparison'];v=e['cand_val_obs'];d=e['cand_dev_obs']
            score=(-b['cand_consistent'],-v['consistent'],d['resource_cost']['U']+v['resource_cost']['U']+b['cand_U'],v['total_expansions'],e['policy']['nodes'])
        else:
            c=e['val_comparison']; score=(-c['cand_consistent'],c['cand_expansions'],c['delta_common_dag_gates'],c['delta_common_compressed_nodes'])
        return (meta!=prefer_meta,*score,i)
    return min(eligible,key=key)[0]


def select_escape_candidate(escape_pool, tried_sigs):
    available=[c for c in escape_pool if c['sig'] not in tried_sigs]
    return min(available,key=lambda c:(c['nodes'],-len(c['changed_slots']),-c['resolved_count'],c['discovery_index'])) if available else None


def next_escape_memory(tried, selected, finished, changed):
    """Only a completed terminal evaluation is remembered; any promotion resets."""
    if changed:return ()
    if finished and selected is not None and selected['sig'] not in tried:
        return tuple(tried)+(selected['sig'],)
    return tuple(tried)
