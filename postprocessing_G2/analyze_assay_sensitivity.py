#!/usr/bin/env python3
"""Read-only actual-assay diagnostics; never counts incomplete population as Gate 2."""
import argparse,collections,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import file_sha,verify_campaign
from policy import Policy
from stitch import DualLibrary

def analyze(pop):
    out=[];counts=collections.Counter();by_kind=collections.defaultdict(collections.Counter);per_seed=[]
    for seed in range(60332,60352):
        d=pop/'G2_meta'/str(seed);p=d/'campaign.json.gz';s=d/'summary.json'
        if not (p.exists() and s.exists()):continue
        r=json.load(gzip.open(p,'rt'));assert json.loads(s.read_text())['archive_sha256']==file_sha(p);verify_campaign(r)
        seen=set();seen_complete=set();sd=collections.Counter()
        for tr in r['transitions']:
            rec=tr['record'];counts['transitions']+=1
            if rec is None:counts['null_transitions']+=1;continue
            counts['nonnull_transitions']+=1
            sr=rec['meta_search'];ls=rec['library_step'];tel=ls['stitch_telemetry'];b=sr.get('search_stats',{}).get('batch_selection',{})
            if b.get('budget_exhausted'):counts['outer_batch_truncated']+=1
            if tel.get('budget_rollback'):counts['library_rollback']+=1
            if tel.get('meta_candidates'):counts['meta_stitch_candidate_generations']+=1;counts['meta_stitch_candidates']+=len(tel['meta_candidates'])
            entries=[]
            for i,e in enumerate(sr['evaluated_candidates']):
                k=e['delta']['kind'];counts['evaluated_'+k]+=1
                if k in ('meta_only','joint'):counts['meta_related_evaluated']+=1
                a=e.get('real_v1_assay')
                if a is None:continue
                slots=tuple(e['delta']['changed_slots']);label=','.join(str(x) for x in slots if x>=3)
                pol=Policy.from_record(e['policy']);sig=json.dumps(pol.meta_components,sort_keys=True)
                entries.append((a,label,k,sig,bool(e.get('selected') and e['accepted']),i))
            a=tel.get('real_v1_assay')
            if a is not None:entries.append((a,'mabs','mabs',json.dumps(tel['trial_library'],sort_keys=True),bool(ls['admitted_meta']),None))
            for a,label,k,sig,won,i in entries:
                c=by_kind[label];counts['assay_records']+=1;c['assay_records']+=1;sd['assay_records']+=1;seen.add(sig)
                for ctr in (counts,c,sd):
                    ctr[a['reason']]+=1;ctr['assay_U']+=a['parent_U'];ctr['complete']+=bool(a['assay_complete']);ctr['informative']+=bool(a['informative']);ctr['accepted']+=bool(a['accepted']);ctr['promotions']+=won
                if a['assay_complete']:seen_complete.add(sig)
                if not a.get('arms'):continue
                A,E=a['arms'];obj_ref=Policy.from_record(A['final_policy']).object_components;obj_cand=Policy.from_record(E['final_policy']).object_components
                different=obj_ref!=obj_cand
                for ctr in (counts,c,sd):
                    ctr['both_arms_started']+=1;ctr['different_final_object_AST']+=different;ctr['different_inner_learning_U']+=A['learning']['U']!=E['learning']['U'];ctr['different_candidate_counts']+=A['evaluated_candidates']!=E['evaluated_candidates'];ctr['different_learning_promotion']+=A['promoted']!=E['promoted']
                    ctr['learning_ref_U']+=A['learning']['U'];ctr['learning_candidate_U']+=E['learning']['U']
                    ctr['ref_inner_promoted']+=bool(A['promoted']);ctr['candidate_inner_promoted']+=bool(E['promoted']);ctr['candidate_learning_U_lower']+=E['learning']['U']<A['learning']['U'];ctr['candidate_learning_U_higher']+=E['learning']['U']>A['learning']['U'];ctr['candidate_learning_U_equal']+=E['learning']['U']==A['learning']['U'];ctr['candidate_learning_saving_U_net']+=A['learning']['U']-E['learning']['U']
                if a['assay_complete']:
                    cr,cc=A['bridge_obs']['consistent'],E['bridge_obs']['consistent'];ur,uc=A['bridge_cost']['U'],E['bridge_cost']['U']
                    for ctr in (counts,c,sd):
                        ctr['complete_same_bridge']+=(cr,ur)==(cc,uc);ctr['complete_same_final_object_AST']+=not different;ctr['complete_diff_bridge']+=(cr,ur)!=(cc,uc);ctr['complete_candidate_U_lower']+=uc<ur;ctr['complete_candidate_coverage_higher']+=cc>cr
                else:cr=cc=ur=uc=None
                out.append(dict(seed=seed,generation=tr['generation'],evaluation_index=i,kind=k,meta_slots=label,reason=a['reason'],complete=a['assay_complete'],informative=a['informative'],promoted=won,parent_U=a['parent_U'],same_final_object_AST=not different,ref_learning_U=A['learning']['U'],cand_learning_U=E['learning']['U'],ref_inner_candidates=A['evaluated_candidates'],cand_inner_candidates=E['evaluated_candidates'],ref_bridge_consistent=cr,cand_bridge_consistent=cc,ref_bridge_U=ur,cand_bridge_U=uc))
        per_seed.append(dict(seed=seed,distinct_meta_repr=len(seen),distinct_complete_meta_repr=len(seen_complete),counts=dict(sd)))
    return dict(completed_seeds=len(per_seed),counts=dict(counts),by_meta_slots={k:dict(v) for k,v in sorted(by_kind.items())},per_seed=per_seed,comparisons=out)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');p.add_argument('--out',type=Path);a=p.parse_args();r=analyze(a.population);s=json.dumps(r,indent=2)
    if a.out:a.out.write_text(s+'\n')
    else:print(s)
