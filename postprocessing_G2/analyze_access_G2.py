#!/usr/bin/env python3
"""Access diagnostics by syntactic slot delta, with no learner or semantic re-evaluation."""
import argparse,collections,gzip,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def group(body,inc):
    if not isinstance(body,list) or body[:2]!=['call','policy_bundle'] or len(body)!=8:return 'unknown'
    slots=[i for i in range(6) if body[i+2]!=inc[i+2]]
    if not slots:return 'identical_syntax'
    m=any(i>=3 for i in slots);o=any(i<3 for i in slots)
    if not m:return 'object_only_syntax'
    if o:return 'joint_syntax'
    return 'library_only_syntax' if slots==[3] else 'active_meta_only_syntax'

def analyze(pop):
    result={}
    for arm in ('G2_meta','G2_frozen_meta'):
        f=collections.defaultdict(collections.Counter);d=collections.defaultdict(collections.Counter);p=collections.defaultdict(collections.Counter);unique=collections.defaultdict(set);n=0;g=0
        for seed in range(60332,60352):
            q=pop/arm/str(seed);a=q/'campaign.json.gz'
            if not (a.exists() and (q/'summary.json').exists()):continue
            r=json.load(gzip.open(a,'rt'));n+=1
            for tr in r['transitions']:
                rec=tr['record']
                if rec is None:continue
                g+=1;sr=rec['meta_search'];diag=sr['search_stats']['candidate_diagnostics'];inc=sr['incumbent']['body']
                for x in diag['filter_decisions']:
                    k=group(x['body'],inc);f[k]['events']+=1;f[k]['passed']+=bool(x['passed']);f[k]['reason:'+x['reason']]+=1
                for x in diag['dispositions']:
                    k=group(x['body'],inc);d[k]['events']+=1;d[k]['evaluated']+=bool(x['evaluated']);d[k]['accepted']+=bool(x['accepted']);d[k]['selected']+=bool(x['selected']);d[k]['reason:'+x['reason']]+=1
                    if x['evaluated'] and k in ('active_meta_only_syntax','joint_syntax'):unique[k].add(json.dumps(x['body'][5:],sort_keys=True))
                b=sr['search_stats']['batch_selection'];plan={x['index']:x for x in b['plan']};finished=b.get('completed_indices',b['planned'])
                for idx in b['planned']:
                    v=plan.get(idx);k=v['kind'] if v else 'escape';p[k]['planned']+=1;p[k]['completed']+=idx in finished
        result[arm]=dict(completed_campaigns=n,nonnull_generations=g,filter_events={k:dict(v) for k,v in sorted(f.items())},dispositions={k:dict(v) for k,v in sorted(d.items())},batch_plan_by_semantic_kind={k:dict(v) for k,v in sorted(p.items())},distinct_evaluated_meta_AST={k:len(v) for k,v in unique.items()})
    return dict(note='Filter and disposition counts are events, not unique policies. Syntactic slot differences are not CEGAR equivalence classes. Batch plan uses recorded semantic kind.',arms=result)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');p.add_argument('--out',type=Path);a=p.parse_args();r=analyze(a.population);s=json.dumps(r,indent=2)
    if a.out:a.out.write_text(s+'\n')
    else:print(s)
