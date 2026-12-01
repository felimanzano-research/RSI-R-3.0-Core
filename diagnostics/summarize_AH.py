#!/usr/bin/env python3
"""Fast manifest-level population report. The runner has already rechecked the full semantic record.
For a second, cold reconstruction from campaign JSON, use report_AH_metered.py.
"""
import argparse,csv,hashlib,json,math,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
VARIANTS=['A_R21_no_stitch','H_E1_no_stitch'];KINDS=['vm_steps','obs_ops','qf_lia_ops','obj_exp','meta_exp','U'];W={'vm_steps':576,'obs_ops':373,'qf_lia_ops':635}
def sha(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def csv_write(p,rows,keys=None):
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=keys or list(rows[0]));w.writeheader();w.writerows(rows)
def run(root,output):
    out=Path(output);out.mkdir(parents=True,exist_ok=True);root=Path(root);rows=[];seeds=[];missing=[];aggregates={}
    calhash=hashlib.sha256((ROOT/'results/calibration_v4/calibration.json').read_bytes()).hexdigest()
    for variant in VARIANTS:
        for seed in range(60332,60352):
            d=root/variant/str(seed);p=d/'campaign.json.gz';s=d/'summary.json'
            if not (p.exists() and s.exists()):missing.append(dict(variant=variant,seed=seed));continue
            sm=json.loads(s.read_text());spec=sm['spec'];assert spec['version']=='F0-events-v3' and spec['weights']==list(W.values()) and spec['limit'] is None and spec['calibration_sha256']==calhash
            assert spec['config']['seed']==seed and spec['config']['generations']==20
            assert hashlib.sha256(p.read_bytes()).hexdigest()==sm['archive_sha256']
            assert len(sm['rows'])==len(sm['parity'])==20 and len(sm['trajectory']['points'])==21
            assert sha([{k:v for k,v in x.items() if k not in ('learning_cpu_ns','rss_mb')} for x in sm['rows']])==sm['metering_digest']
            rr=[]
            for i,r in enumerate(sm['rows']):
                assert r['generation']==i+1 and r['historical_semantic_parity']==sm['parity'][i]
                t=sm['trajectory']['points'][i+1];row=dict(variant=variant,seed=seed,generation=i+1,parity=int(r['historical_semantic_parity']),policy_id=t['policy_id'])
                for name in ['learning','held','transfer']:
                    cv=r[name];assert all(type(cv[k]) is int and cv[k]>=0 for k in KINDS);assert cv['U']==sum(cv[k]*w for k,w in W.items());row.update({name+'_'+k:cv[k] for k in KINDS})
                row.update(learning_cpu_ns=r['learning_cpu_ns'],rss_mb=r['rss_mb'],held_solved=t['held_solved'],transfer_solved=t['transfer_solved'],held_expansions=t['held_expansions'],transfer_expansions=t['transfer_expansions']);rr.append(row)
            rows.extend(rr);last=rr[-1];rec=dict(variant=variant,seed=seed,generations=20,parity_count=sum(x['parity'] for x in rr),campaign_cpu_ns=sm['cpu_ns'],learning_cpu_ns=sum(x['learning_cpu_ns'] for x in rr))
            rec.update({'learning_'+k:sum(x['learning_'+k] for x in rr) for k in KINDS});rec.update(learning_U_median=statistics.median(x['learning_U'] for x in rr),learning_U_max=max(x['learning_U'] for x in rr),held_U_G20=last['held_U'],transfer_U_G20=last['transfer_U'],held_U_all20=sum(x['held_U'] for x in rr),transfer_U_all20=sum(x['transfer_U'] for x in rr),held_solved_G20=last['held_solved'],transfer_solved_G20=last['transfer_solved'],held_expansions_G20=last['held_expansions'],transfer_expansions_G20=last['transfer_expansions'],rss_peak_observed_mb=max(x['rss_mb'] for x in rr));seeds.append(rec)
    if rows:csv_write(out/'generation_costs.csv',rows)
    if seeds:csv_write(out/'seed_costs.csv',seeds)
    csv_write(out/'missing.csv',missing,['variant','seed'])
    aa={x['seed']:x for x in seeds if x['variant']==VARIANTS[0]};hh={x['seed']:x for x in seeds if x['variant']==VARIANTS[1]};paired=[]
    keys=['learning_U','learning_cpu_ns','held_U_G20','transfer_U_G20','held_solved_G20','transfer_solved_G20','held_expansions_G20','transfer_expansions_G20']
    for seed in sorted(aa.keys()&hh.keys()):
        d={'seed':seed}
        for k in keys:d.update({'A_'+k:aa[seed][k],'H_'+k:hh[seed][k],'delta_'+k:hh[seed][k]-aa[seed][k]})
        paired.append(d)
    if paired:csv_write(out/'paired.csv',paired)
    for name in VARIANTS:
        group=[x for x in seeds if x['variant']==name];rr=[x for x in rows if x['variant']==name];ag=dict(completed=len(group),generations=len(rr),parity=sum(x['parity'] for x in rr))
        if group:
            for k in ['campaign_cpu_ns','learning_cpu_ns',*['learning_'+k for k in KINDS],'held_U_G20','transfer_U_G20','held_U_all20','transfer_U_all20','held_solved_G20','transfer_solved_G20','held_expansions_G20','transfer_expansions_G20']:ag[k]=sum(x[k] for x in group)
            vals=sorted(x['learning_U'] for x in rr);ag.update(U_gen_median=statistics.median(vals),U_gen_p90=vals[math.ceil(.9*len(vals))-1],U_gen_max=max(vals),U_gen_min=min(vals),rss_max_mb=max(x['rss_peak_observed_mb'] for x in group));ag['learning_U_to_measured_cpu_ns']=ag['learning_U']/ag['learning_cpu_ns']
        aggregates[name]=ag
    status=dict(verification='archive SHA256, meter digest, config subset and all summary cost formulae; full semantic parity checked by original runner',version='F0-events-v3',weights=W,planned_campaigns=40,completed_campaigns=len(seeds),planned_generations=800,completed_generations=len(rows),parity=sum(x['parity'] for x in rows),missing=missing,matched_seeds=len(paired),aggregates=aggregates)
    (out/'status.json').write_text(json.dumps(status,indent=2));return status
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--input',default='results_AH_metered');p.add_argument('--out',default='analysis_AH');a=p.parse_args();print(json.dumps(run(a.input,a.out),indent=2))
