#!/usr/bin/env python3
"""Read verified, published campaigns only; partial prefixes never enter G20 sums."""
import collections,csv,gzip,json,statistics,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import CONFIGS,RSIConfig,verify_campaign,file_sha,WEIGHTS,GEN_LIMIT,CAM_LIMIT
from resource_meter import WEIGHT_KINDS

SEEDS=range(60332,60352)
METRICS=('transfer_solved','transfer_U','held_solved','held_U','learning_U')

def check_costs(o):
    n=0
    if isinstance(o,dict):
        if 'U' in o and all(k in o for k in WEIGHT_KINDS):
            assert all(type(o[k]) is int and o[k]>=0 for k in (*WEIGHT_KINDS,'U'))
            assert o['U']==sum(o[k]*w for k,w in zip(WEIGHT_KINDS,WEIGHTS));n+=1
        for v in o.values():n+=check_costs(v)
    elif isinstance(o,(list,tuple)):
        for v in o:n+=check_costs(v)
    return n

def analyze_campaign(r):
    transitions=r['transitions'];last=transitions[-1];previous=r['seed_transfer'];costchecks=check_costs(r)
    statuses=collections.Counter();reason=collections.Counter();details=[];counts=collections.Counter();u=collections.Counter()
    for t in transitions:
        statuses[t['status']]+=1;counts['budget_denials']+=int(t['denied'] is not None);rec=t['record']
        if rec is None:
            counts['null_transitions']+=1;previous=t['transfer'];continue
        counts['recorded_generations']+=1
        m=rec['meta_search'];tel=m['escape_telemetry'];status=tel['evaluation_status'];reason[tel['stage_reason'] or status]+=1
        counts['evaluated_candidates']+=len(m['evaluated_candidates']);assert len(m['evaluated_candidates'])<=r['config']['max_evals']
        counts['escape_pool_detected']+=tel['pool_detected_count'];counts['escape_pool_unique']+=tel['pool_unique_count']
        counts['escape_pool_cap_hits']+=int(tel['pool_unique_count']==512)
        counts['escape_scheduled']+=int(tel['selected_candidate'] is not None);counts['escape_completed']+=int(status.startswith('completed_'))
        counts['escape_accepted']+=int(status=='completed_accepted');counts['escape_rejected']+=int(status=='completed_rejected');counts['escape_truncated']+=int(status=='truncated_u_budget')
        counts['escape_budget_before_start']+=int(tel['stage_reason']=='budget_before_start');counts['escape_budget_during']+=int(tel['stage_reason']=='budget_during_evaluation')
        counts['escape_promotions']+=int(tel['won_selection']);u['escape_candidate_U']+=tel['u_spent_escape'];u['escape_shared_ref_U']+=tel['shared_bridge_ref_U']
        if not tel['won_selection']:u['escape_no_promotion_U']+=tel['u_spent_escape']
        if tel['won_selection']:
            u['escape_promoted_U']+=tel['u_spent_escape']
            counts['escape_promotions_transfer_U_increase']+=int(t['transfer']['resource_cost']['U']>previous['resource_cost']['U'])
            counts['escape_promotions_transfer_solved_loss']+=int(t['transfer']['solved']<previous['solved'])
            counts['escape_promotions_local_U_increase']+=int(any(tel['u_deltas'].get(k,0)>0 for k in ('dev','val')))
        if tel['selected_candidate'] is not None:
            details.append(dict(seed=r['config']['seed'],generation=t['generation']+1,status=status,reason=tel['stage_reason'],won=tel['won_selection'],signature=tel['selected_candidate']['sig'],changed_slots=tel['selected_candidate']['changed_slots'],pool=tel['pool_unique_count'],tried_before=len(tel['tried_sigs_before']),tried_after=len(tel['tried_sigs_after']),candidate_U=tel['u_spent_escape'],shared_ref_U=tel['shared_bridge_ref_U'],delta_U=tel['u_deltas'],transfer_U_before=previous['resource_cost']['U'],transfer_U_after=t['transfer']['resource_cost']['U'],transfer_solved_before=previous['solved'],transfer_solved_after=t['transfer']['solved']))
        for e in m['evaluated_candidates']:
            if e.get('selected'):
                for name in ('dev','val'):
                    c=e.get(name+'_comparison')
                    if c and c['reason'] in ('dag_parsimony_gain','ast_compression_gain'):
                        counts['regressive_compression']+=int(c['delta_expansions']>0 or e['cand_'+name+'_obs']['resource_cost']['U']>m['incumbent_'+name+'_obs']['resource_cost']['U'])
        previous=t['transfer']
    out=dict(seed=r['config']['seed'],generations=len(transitions),transfer_solved=last['transfer']['solved'],transfer_U=last['transfer']['resource_cost']['U'],held_solved=last['held']['solved'],held_U=last['held']['resource_cost']['U'],learning_U=r['learning_U'],hard_commit_failures=r['hard_commit_failures'],peak_transfer=max([r['seed_transfer']['solved']]+[x['transfer']['solved'] for x in transitions]),cpu_ns=r['cpu_ns'],costchecks=costchecks)
    keys=('null_transitions','recorded_generations','budget_denials','evaluated_candidates','escape_pool_detected','escape_pool_unique','escape_pool_cap_hits','escape_scheduled','escape_completed','escape_accepted','escape_rejected','escape_truncated','escape_budget_before_start','escape_budget_during','escape_promotions','escape_promotions_transfer_U_increase','escape_promotions_transfer_solved_loss','escape_promotions_local_U_increase','regressive_compression')
    out.update({k:counts[k] for k in keys});out.update({k:u[k] for k in ('escape_candidate_U','escape_shared_ref_U','escape_no_promotion_U','escape_promoted_U')});out['transition_statuses']=dict(statuses);out['escape_reasons']=dict(reason)
    return out,details

def main():
    out=ROOT/'analysis_F_escape';out.mkdir(exist_ok=True)
    baseline={}
    for x in csv.DictReader(open(ROOT/'analysis_F/seeds.csv')):
        if x['arm'] in ('A_capped','H_capped'):baseline[x['arm'],int(x['seed'])]={k:int(x[k]) for k in METRICS}
    b=json.load(open(ROOT/'analysis_F_bridge/summary.json'))
    for x in b['complete']:baseline['F_bridge',x['seed']]={k:x[k] for k in METRICS}
    rows=[];events=[]
    for seed in SEEDS:
        d=ROOT/'results_F_escape'/'F_escape'/str(seed);p=d/'campaign.json.gz';s=d/'summary.json'
        if not p.exists() or not s.exists():continue
        sm=json.loads(s.read_text());assert sm['archive_sha256']==file_sha(p)
        with gzip.open(p,'rt') as f:r=json.load(f)
        verify_campaign(r);assert sm['semantic_digest']==r['semantic_digest'];assert r['generation_u_limit']==GEN_LIMIT and r['campaign_u_limit']==CAM_LIMIT
        assert r['config']==RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS['F_escape']).record()
        x,e=analyze_campaign(r);rows.append(x);events.extend(e)
    sums={k:sum(r[k] for r in rows) for k in rows[0] if k!='seed' and isinstance(rows[0][k],int)} if rows else dict.fromkeys(METRICS,0)
    sums['seeds']=len(rows);sums['peak_regressed']=sum(r['peak_transfer']>r['transfer_solved'] for r in rows)
    statuses=collections.Counter();reasons=collections.Counter()
    for r in rows:statuses.update(r['transition_statuses']);reasons.update(r['escape_reasons'])
    paired={}
    for arm in ('A_capped','H_capped','F_bridge'):
        if not rows:continue
        base=[baseline[arm,r['seed']] for r in rows]
        agg={k:sum(x[k] for x in base) for k in METRICS};ratios=[r['transfer_U']/x['transfer_U'] for r,x in zip(rows,base)]
        pair=[dict(seed=r['seed'],transfer_solved_delta=r['transfer_solved']-x['transfer_solved'],transfer_U_delta=r['transfer_U']-x['transfer_U'],transfer_U_ratio=ratio,held_solved_delta=r['held_solved']-x['held_solved'],held_U_delta=r['held_U']-x['held_U'],learning_U_delta=r['learning_U']-x['learning_U']) for r,x,ratio in zip(rows,base,ratios)]
        paired[arm]=dict(reference=agg,transfer_U_ratio=sums['transfer_U']/agg['transfer_U'],median_transfer_U_ratio=statistics.median(ratios),transfer_U_lower=sum(x<1 for x in ratios),transfer_U_equal=sum(x==1 for x in ratios),transfer_U_higher=sum(x>1 for x in ratios),pairs=pair)
    full=len(rows)==20
    gates=dict(transfer_solved=sums['transfer_solved']>=83,transfer_U=sums['transfer_U']<=11239388593,regressive_compression=sums.get('regressive_compression',0)==0,hard_commit_failures=sums.get('hard_commit_failures',0)==0,peak_regressed=sums['peak_regressed']<5) if full else None
    eligible_audit=bool(full and all(gates.values()))
    # Preselect without looking at outcomes beyond existence of escape promotion.
    promoted=[r['seed'] for r in rows if r['escape_promotions']>0];cold=[]
    if eligible_audit and len(promoted)>=2:
        cold=[promoted[0],promoted[-1]];cold.append(min((r['seed'] for r in rows if r['seed'] not in cold),key=lambda s:(abs(s-60341.5),s)))
    result=dict(complete=rows,aggregate=sums,transition_statuses=dict(statuses),escape_reasons=dict(reasons),paired=paired,escape_events=events,quantitative_gates=gates,full_arm_evaluable=full,eligible_cold_audit=eligible_audit,cold_seeds=cold,gate1='PENDING_COLD_AUDIT' if eligible_audit and cold else 'NO_GO_QUANTITATIVE' if full and not eligible_audit else 'BLOCKED_INSUFFICIENT_PROMOTED_SEEDS' if eligible_audit else 'PENDING_INCOMPLETE')
    (out/'summary.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    if rows:
        fields=[k for k in rows[0] if not isinstance(rows[0][k],dict)]
        with (out/'seeds.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    print(json.dumps({k:v for k,v in result.items() if k not in ('complete','escape_events','paired')},indent=2),flush=True)
if __name__=='__main__':main()
