#!/usr/bin/env python3
"""Validate complete A/H runs and export population summaries. Partial data are explicit."""
import argparse,csv,gzip,hashlib,json,math,statistics,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'rsi_r_2'))
from run_metered_population import sha,clean,CONFIGS,cost_vector
from campaign import compute_lineage_digest,strip_timing_fields
from resource_meter import KINDS,WEIGHT_KINDS,VERSION
from rsi import RSIConfig

def require(ok,msg):
    if not ok: raise ValueError(msg)

def read_gzip(p):
    with gzip.open(p,'rt') as f: return json.load(f)

def write_csv(p,rows):
    if not rows:return
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser();p.add_argument('--input',default='results_AH_metered');p.add_argument('--baseline-root',default='historical/results_E1');p.add_argument('--out',default='analysis_AH');a=p.parse_args()
    root=Path(a.input);base=Path(a.baseline_root);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    calbytes=(ROOT/'results/calibration_v4/calibration.json').read_bytes();cal=json.loads(calbytes);weights=[cal['weights'][k] for k in WEIGHT_KINDS];calhash=hashlib.sha256(calbytes).hexdigest()
    rows=[];seeds=[];missing=[];issues=[]
    for variant,kw in CONFIGS.items():
        for seed in range(60332,60352):
            d=root/variant/str(seed);p=d/'campaign.json.gz';s=d/'summary.json'
            if not (p.exists() and s.exists()):missing.append(dict(variant=variant,seed=seed));continue
            sm=json.loads(s.read_text());r=read_gzip(p);old=read_gzip(base/variant/str(seed)/'campaign.json.gz')
            prefix=f'{variant}/{seed}'
            spec=dict(config=RSIConfig(seed=seed,generations=20,**kw).record(),version=VERSION,weights=weights,limit=None,calibration_sha256=calhash)
            require(sm['spec']==spec,prefix+' spec');require(sm['archive_sha256']==hashlib.sha256(p.read_bytes()).hexdigest(),prefix+' archive hash');require(r['config']==old['config']==spec['config'],prefix+' config')
            require(compute_lineage_digest(r)==r['lineage_digest']==sm['lineage_digest'],prefix+' digest')
            require(len(r['generations'])==len(old['generations'])==len(sm['rows'])==20,prefix+' number of generations')
            require(sha([{k:v for k,v in x.items() if k not in ('learning_cpu_ns','rss_mb')} for x in sm['rows']])==sm['metering_digest'],prefix+' meter digest')
            rr=[]
            for i,(g,o,sr) in enumerate(zip(r['generations'],old['generations'],sm['rows'])):
                require(g['generation']==o['generation']==i and sr['generation']==i+1,prefix+' generation number')
                require(g['bank_ids']==o['bank_ids'],prefix+' bank IDs')
                parity=sha(strip_timing_fields(clean(g)))==sha(strip_timing_fields(clean(o)))
                require(parity==sm['parity'][i]==sr['historical_semantic_parity'],prefix+' recorded parity')
                row=dict(variant=variant,seed=seed,generation=i+1,parity=int(parity),policy_id=r['trajectory']['points'][i+1]['policy_id'])
                if not parity:issues.append(dict(variant=variant,seed=seed,generation=i+1))
                for name,block in [('learning',g['learning_cost']),('held',g['held']['resource_cost']),('transfer',g['transfer']['resource_cost'])]:
                    cv=cost_vector(block);require(sr[name]==cv,prefix+' cost vector '+name)
                    require(all(type(cv[k]) is int and cv[k]>=0 for k in (*KINDS,'U')),prefix+' invalid costs')
                    require(cv['U']==sum(cv[k]*w for k,w in zip(WEIGHT_KINDS,weights)),prefix+' U formula '+name)
                    row.update({name+'_'+k:v for k,v in cv.items()})
                row.update(learning_cpu_ns=sr['learning_cpu_ns'],rss_mb=sr['rss_mb'],held_cpu_ns=g['held']['cpu_ns'],transfer_cpu_ns=g['transfer']['cpu_ns'],held_solved=g['held']['solved'],transfer_solved=g['transfer']['solved'],held_expansions=g['held']['total_expansions'],transfer_expansions=g['transfer']['total_expansions'])
                rr.append(row)
            rows.extend(rr);last=rr[-1]
            seeds.append(dict(variant=variant,seed=seed,generations=20,parity_count=sum(x['parity'] for x in rr),campaign_cpu_ns=r['cpu_ns'],learning_cpu_ns=sum(x['learning_cpu_ns'] for x in rr),learning_U=sum(x['learning_U'] for x in rr),learning_vm_steps=sum(x['learning_vm_steps'] for x in rr),learning_obs_ops=sum(x['learning_obs_ops'] for x in rr),learning_qf_lia_ops=sum(x['learning_qf_lia_ops'] for x in rr),learning_obj_exp=sum(x['learning_obj_exp'] for x in rr),learning_meta_exp=sum(x['learning_meta_exp'] for x in rr),learning_U_median=statistics.median(x['learning_U'] for x in rr),learning_U_max=max(x['learning_U'] for x in rr),held_U_G20=last['held_U'],transfer_U_G20=last['transfer_U'],held_U_all20=sum(x['held_U'] for x in rr),transfer_U_all20=sum(x['transfer_U'] for x in rr),held_solved_G20=last['held_solved'],transfer_solved_G20=last['transfer_solved'],held_expansions_G20=last['held_expansions'],transfer_expansions_G20=last['transfer_expansions'],rss_peak_observed_mb=max(x['rss_mb'] for x in rr)))
            print('verified',prefix,'parity',seeds[-1]['parity_count'],flush=True)
    write_csv(out/'generation_costs.csv',rows);write_csv(out/'seed_costs.csv',seeds);write_csv(out/'missing.csv',missing);write_csv(out/'parity_mismatches.csv',issues)
    aa={x['seed']:x for x in seeds if x['variant']=='A_R21_no_stitch'};hh={x['seed']:x for x in seeds if x['variant']=='H_E1_no_stitch'}
    paired=[]
    keys=['learning_U','learning_cpu_ns','held_U_G20','transfer_U_G20','held_solved_G20','transfer_solved_G20','held_expansions_G20','transfer_expansions_G20']
    for seed in sorted(aa.keys()&hh.keys()):
        d={'seed':seed}
        for k in keys:d.update({'A_'+k:aa[seed][k],'H_'+k:hh[seed][k],'delta_'+k:hh[seed][k]-aa[seed][k]})
        paired.append(d)
    write_csv(out/'paired.csv',paired)
    aggregate={}
    for name in CONFIGS:
        group=[x for x in seeds if x['variant']==name];rr=[x for x in rows if x['variant']==name];ag=dict(completed=len(group),generations=len(rr),parity=sum(x['parity'] for x in rr))
        if group:
            for k in ['campaign_cpu_ns','learning_cpu_ns','learning_U','learning_vm_steps','learning_obs_ops','learning_qf_lia_ops','learning_obj_exp','learning_meta_exp','held_U_G20','transfer_U_G20','held_U_all20','transfer_U_all20','held_solved_G20','transfer_solved_G20','held_expansions_G20','transfer_expansions_G20']:
                ag[k]=sum(x[k] for x in group)
            vals=sorted(x['learning_U'] for x in rr);ag.update(U_gen_median=statistics.median(vals),U_gen_p90=vals[math.ceil(.9*len(vals))-1],U_gen_max=max(vals),U_gen_min=min(vals),rss_max_mb=max(x['rss_peak_observed_mb'] for x in group))
            ag['learning_U_to_measured_cpu_ns']=ag['learning_U']/ag['learning_cpu_ns'] if ag['learning_cpu_ns'] else None
        aggregate[name]=ag
    status=dict(version=VERSION,weights=dict(zip(WEIGHT_KINDS,weights)),calibration_sha256=calhash,planned_campaigns=40,completed_campaigns=len(seeds),planned_generations=800,completed_generations=len(rows),parity_mismatches=issues,missing=missing,matched_seeds=len(paired),aggregates=aggregate)
    (out/'status.json').write_text(json.dumps(status,indent=2));print(json.dumps(status,indent=2))
if __name__=='__main__':main()
