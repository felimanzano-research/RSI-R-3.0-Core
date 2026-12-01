#!/usr/bin/env python3
"""Read-only analysis of real_v1 inner search exposure and meta Stitch outcomes."""
import argparse, collections, gzip, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def analyze(pop):
    n=0; counters=collections.defaultdict(collections.Counter); pairs=collections.Counter(); lib=collections.Counter(); scopes=collections.Counter(); rows=[]
    for seed in range(60332,60352):
        d=pop/'G2_meta'/str(seed); p=d/'campaign.json.gz'
        if not (p.exists() and (d/'summary.json').exists()): continue
        n+=1; r=json.load(gzip.open(p,'rt')); seedlib=collections.Counter()
        for tr in r['transitions']:
            rec=tr['record']
            if rec is None:continue
            ls=rec['library_step'];tel=ls['stitch_telemetry'];seedlib[str(ls.get('guard_reason'))]+=1
            seedlib['proposed_count']+=len(tel.get('meta_candidates',[]));seedlib['admitted_count']+=len(ls.get('admitted_meta',[]));seedlib['rolled_back']+=bool(tel.get('budget_rollback'))
            sr=rec['meta_search']
            for e in sr['evaluated_candidates']:
                a=e.get('real_v1_assay')
                if a is None or not a.get('arms'):continue
                A,E=a['arms'];scope='complete' if a['assay_complete'] else 'incomplete';scopes[scope]+=1
                for label,b in zip(('reference','candidate'),(A,E)):
                    c=counters[scope+'_'+label];c['arms']+=1;c['eval_count:'+str(b['evaluated_candidates'])]+=1;c['reason:'+str(b['reason'])]+=1;c['meta_exp:'+str(b['learning']['meta_exp'])]+=1;c['promoted']+=bool(b['promoted']);c['bridge_returned']+=b['bridge_obs'] is not None;c['denial_learning']+=b['learning']['denied'] is not None;c['denial_bridge']+=b['bridge_cost']['denied'] is not None
                pairs[scope+':'+str(A['evaluated_candidates'])+','+str(E['evaluated_candidates'])]+=1
        lib.update(seedlib);rows.append(dict(seed=seed,library=dict(seedlib)))
    return dict(completed_seeds=n,scopes=dict(scopes),arms={k:dict(v) for k,v in sorted(counters.items())},pairs=dict(pairs),meta_stitch=dict(lib),rows=rows)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');p.add_argument('--out',type=Path);a=p.parse_args();r=analyze(a.population);s=json.dumps(r,indent=2)
    if a.out:a.out.write_text(s+'\n')
    else:print(s)
