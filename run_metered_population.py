#!/usr/bin/env python3
"""Reproducible, per-campaign-resumable measurement of A/H. No F gate yet.
Weighted runs require a passing, version-matching calibration. Raw runs are
explicitly diagnostic. Costs are kept apart from historical semantic parity.
"""
import argparse,concurrent.futures,gzip,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT/'rsi_r_2'))
from campaign import run_campaign,strip_timing_fields,compute_lineage_digest
from rsi import RSIConfig
from resource_meter import VERSION,WEIGHT_KINDS,KINDS,BudgetExhausted
CONFIGS={
'A_R21_no_stitch':dict(use_stitch=False,ablation_name='no_stitch'),
'H_E1_no_stitch':dict(use_stitch=False,ablation_name='no_stitch',meta_frontier='slots_e1',meta_selection='batch'),
}

def sha(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def clean(x):
    if isinstance(x,dict):return {k:clean(v) for k,v in x.items() if k not in ('resource_cost','learning_cost','lineage_digest')}
    if isinstance(x,(tuple,list)):return [clean(v) for v in x]
    return x

def cost_vector(x):return {k:x[k] for k in (*KINDS,'U')}
def work(job):
    out,base,variant,seed,weights,limit,cal_hash=job
    d=Path(out)/variant/str(seed);d.mkdir(parents=True,exist_ok=True)
    cfg=RSIConfig(seed=seed,generations=20,**CONFIGS[variant]);config=cfg.record()
    spec=dict(config=config,version=VERSION,weights=weights,limit=limit,calibration_sha256=cal_hash)
    summary_path=d/'summary.json';p=d/'campaign.json.gz'
    if summary_path.exists() and p.exists():
        saved=json.loads(summary_path.read_text())
        if saved['spec']!=spec:raise ValueError(f'configuration mismatch: {d}')
        if saved['archive_sha256']!=hashlib.sha256(p.read_bytes()).hexdigest():raise ValueError(f'archive mismatch: {d}')
        return str(d),'cached'
    try:
        c=run_campaign(cfg,include_baselines=False,meter_resources=True,meter_weights=weights,generation_u_limit=limit)
    except BudgetExhausted as e:
        (d/'budget_exhausted.json').write_text(json.dumps(dict(spec=spec,error=str(e)),indent=2));return str(d),'budget_exhausted_not_complete'
    r=c.record(); assert compute_lineage_digest(r)==r['lineage_digest']
    oldpath=Path(base)/variant/str(seed)/'campaign.json.gz'
    with gzip.open(oldpath,'rt') as f:old=json.load(f)
    assert old['config']==config
    parity=[sha(strip_timing_fields(clean(a)))==sha(strip_timing_fields(clean(b))) for a,b in zip(r['generations'],old['generations'])]
    if len(parity)!=20:raise ValueError('incomplete historical comparison')
    rows=[dict(generation=i+1,learning=cost_vector(g['learning_cost']),held=cost_vector(g['held']['resource_cost']),transfer=cost_vector(g['transfer']['resource_cost']),historical_semantic_parity=parity[i],learning_cpu_ns=g['learning_cost']['measured_learning_cpu_ns'],rss_mb=g['learning_cost']['rss_mb']) for i,g in enumerate(r['generations'])]
    tmp=p.with_suffix('.tmp')
    with gzip.open(tmp,'wt',compresslevel=3) as z:json.dump(r,z,separators=(',',':'),allow_nan=False)
    tmp.replace(p)
    summary=dict(spec=spec,archive_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),lineage_digest=r['lineage_digest'],metering_digest=sha([{k:v for k,v in x.items() if k not in ('learning_cpu_ns','rss_mb')} for x in rows]),parity=parity,rows=rows,trajectory=r['trajectory'],cpu_ns=r['cpu_ns'])
    tmp=summary_path.with_suffix('.tmp');tmp.write_text(json.dumps(summary,indent=2));tmp.replace(summary_path)
    return str(d),'complete' if all(parity) else 'complete_parity_mismatch'

def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--baseline-root',required=True,help='Phase 0 results_E1 directory');p.add_argument('--seeds',type=int,nargs='+',default=list(range(60332,60352)));p.add_argument('--variants',choices=CONFIGS,nargs='+',default=list(CONFIGS));p.add_argument('--workers',type=int,default=2);p.add_argument('--calibration');p.add_argument('--raw-counters',action='store_true');p.add_argument('--generation-u-limit',type=int);a=p.parse_args()
    if any(s not in range(60332,60352) for s in a.seeds):p.error('only development seeds 60332–60351 are allowed')
    if a.raw_counters:
        if a.calibration or a.generation_u_limit is not None:p.error('raw counters cannot use weights or limits')
        weights=None;cal_hash=None
    else:
        if not a.calibration:p.error('passing calibration required (or explicitly --raw-counters)')
        data=Path(a.calibration).read_bytes();cal=json.loads(data)
        if not cal['passed'] or cal['version']!=VERSION:p.error('calibration did not pass or does not match meter version')
        weights=[cal['weights'][k] for k in WEIGHT_KINDS];cal_hash=hashlib.sha256(data).hexdigest()
    jobs=[(a.out,a.baseline_root,v,s,weights,a.generation_u_limit,cal_hash) for v in a.variants for s in a.seeds]
    with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as pool:
        for f in concurrent.futures.as_completed([pool.submit(work,j) for j in jobs]):print(*f.result(),flush=True)
if __name__=='__main__':main()
