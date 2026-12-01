import sys,json,gzip,collections,concurrent.futures
from pathlib import Path
ROOT=Path('/mnt/data/checkpoint_release');sys.path.insert(0,str(ROOT/'rsi_r_2'))
from policy import Policy
from stitch import DualLibrary
from hindsight import HindsightFilter
from resource_meter import Ledger,scope
from tasks import evaluate,paired_obs_comparison,bridge_comparison,bank_u
from task_families import banks,make_val_bridge
W=(576,373,635); SEEDS=[60339,60344,60348,60351]
def load(seed):return json.load(gzip.open(ROOT/f'results_F_capped/F_bridge/{seed}/campaign.json.gz','rt'))
def pols(m):
 lib=DualLibrary.from_record(m['dual_library']);inc=Policy.from_record(m['incumbent'],fallback_extra_ops=lib.meta_extra_ops);b=list(inc.body);b[2]=('v','undecided');b[4]=0;return lib,inc,Policy.from_body(b,extra_ops=lib.meta_extra_ops)
def audit(seed):
 p=load(seed); counts=collections.Counter(); verdicts=[]; exceptions=[]; gs=[]
 for t in p['transitions']:
  g=t['generation'];r=t['record']
  if g<=3 or not r:continue
  m=r['meta_search'];d=m['search_stats']['candidate_diagnostics']; counts['records']+=1
  for e in d['closed_events']:
   if e['body'][2]==['v','undecided']:counts[e['stage']+(' P0' if e['body'][4]==0 else ' Pother')]+=1
  for e in d['filter_decisions']:
   if e['body'][2]==['v','undecided']:counts[e['reason']+(' P0' if e['body'][4]==0 else ' Pother')]+=1
  for e in m['evaluated_candidates']:
   if e['policy']['queue']==['v','undecided']:exceptions.append(dict(g=g,body=e['policy']['body'],reason=e['reason'],dev=e['dev_comparison'],val=e['val_comparison'],hindsight=e['hindsight_verdict']))
  target=m['incumbent']['body'][:];target[2]=['v','undecided'];target[4]=0
  if any(e['body']==target and e['reason']=='hindsight_rejected' for e in d['filter_decisions']):
   gs.append(g);lib,inc,cand=pols(m)
   h=HindsightFilter(m['curated_conflicts'],extra_ops=lib.meta_extra_ops,incumbent=inc,min_resolve_ratio=.3,max_premature_deferrals=0,allow_unchanged_queue_prune=True)
   v=h.evaluate_policy(cand).record();assert not v['passed'];verdicts.append(dict(g=g,**v))
 return dict(seed=seed,counts=dict(counts),exceptions=exceptions,verdicts=verdicts,selected=[gs[0],gs[len(gs)//2],gs[-1]])
def assay(job):
 seed,g=job;p=load(seed);cfg=p['config'];r=next(t['record'] for t in p['transitions'] if t['generation']==g);m=r['meta_search'];lib,inc,cand=pols(m)
 b=banks(seed,g,cfg['bank_size'],cfg['width'],max_depth=cfg['task_max_depth'],contract=cfg['contract'],family=cfg['family']);b['val_bridge']=make_val_bridge(seed,cfg['bank_size'],cfg['width'],max_depth=cfg['task_max_depth'],contract=cfg['contract'],family=cfg['family'])
 out=dict(seed=seed,g=g,inc=inc.record(),candidate=cand.record(),banks={})
 for key,bank in [('development',b['development']),('validation',b['validation']),('val_bridge',b['val_bridge'])]:
  assert [t['id'] for t in bank]==r['bank_ids'][key]
  sums=[]
  for pol in (inc,cand):
   with scope(Ledger(W)):
    s=evaluate(pol,bank,dual_library=lib,contract=cfg['contract'],max_depth=cfg['task_max_depth'],budget=cfg['transfer_budget'] if key=='val_bridge' else cfg['task_budget'],anytime_refine_budget=cfg['anytime_refine_budget'],verify_vm=cfg['verify_vm'])
   sums.append(s)
  ref,can=sums
  if key!='val_bridge':
   old=m['incumbent_dev_obs' if key=='development' else 'incumbent_val_obs'];assert all(ref[k]==old[k] for k in ['consistent','total_expansions']);assert bank_u(ref)==bank_u(old),(seed,g,key,bank_u(ref),bank_u(old))
   comp=paired_obs_comparison(can,ref,min_effort_gain_ratio=cfg['min_effort_gain_ratio'],gate_mode='pareto_u').record()
  else:
   comp=bridge_comparison(can,ref);comp={k:v for k,v in comp.items() if not k.endswith('_obs')}
  out['banks'][key]=dict(ref={k:ref[k] for k in ['consistent','total_expansions','resource_cost']},cand={k:can[k] for k in ['consistent','total_expansions','resource_cost']},comparison=comp)
 return out
if __name__=='__main__':
 audits=[audit(s) for s in SEEDS];Path('/mnt/data/autopsia_trazas.json').write_text(json.dumps(audits,indent=2));print('AUDIT',[(x['seed'],x['selected'],collections.Counter(v['reason'] for v in x['verdicts']),[(e['g'],e['reason']) for e in x['exceptions']]) for x in audits],flush=True)
 jobs=[(a['seed'],g) for a in audits for g in a['selected']];results=[]
 with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
  for f in concurrent.futures.as_completed([ex.submit(assay,j) for j in jobs]):
   r=f.result();results.append(r);Path('/mnt/data/autopsia_contrafactual.json').write_text(json.dumps(results,indent=2));print(r['seed'],r['g'],[(k,v['comparison'].get('accepted',v['comparison'].get('passed')),v['comparison'].get('reason'),v['ref']['consistent'],v['cand']['consistent'],v['ref']['resource_cost']['U'],v['cand']['resource_cost']['U']) for k,v in r['banks'].items()],flush=True)
