#!/usr/bin/env python3
"""Read-only population analysis. Incomplete matrices never qualify for Gate 2-Meta."""
import argparse,gzip,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'rsi_r_2')]
from run_capped_population import verify_campaign,file_sha,GEN_LIMIT,CAM_LIMIT,CONFIGS,RSIConfig
from policy import Policy
from stitch import DualLibrary
SEEDS=tuple(range(60332,60352));ARMS=('G2_meta','G2_frozen_meta')

def summarize(base, seeds=SEEDS, arms=ARMS):
    groups={};missing=[]
    for arm in arms:
        rows=[]
        for seed in seeds:
            p=base/arm/str(seed);arc=p/'campaign.json.gz';sm=p/'summary.json'
            if not (arc.exists() and sm.exists()):missing.append(dict(arm=arm,seed=seed));continue
            s=json.loads(sm.read_text());r=json.load(gzip.open(arc,'rt'))
            assert s['archive_sha256']==file_sha(arc) and s['semantic_digest']==r['semantic_digest'];verify_campaign(r)
            cfg=RSIConfig(seed=seed,generations=20,transactional=True,**CONFIGS[arm]);assert r['config']==cfg.record()
            assert r['generation_u_limit']==GEN_LIMIT and r['campaign_u_limit']==CAM_LIMIT
            last=r['transitions'][-1];previous=r['initial_state'];promotions=[];reasons={};variants=set();assays=0;complete=0;informative=0;assay_u=0;mutation_count=0;rollback=0;records=0
            for tr in r['transitions']:
                rec=tr['record'];before=Policy.from_record(previous['policy']);after=Policy.from_record(tr['state']['policy']);lib_before=DualLibrary.from_record(previous['library']);lib_after=DualLibrary.from_record(tr['state']['library'])
                changed=after.meta_components!=before.meta_components or lib_after.meta_primitives!=lib_before.meta_primitives
                mutation_count+=bool(changed)
                if rec is not None:
                    records+=1;sr=rec['meta_search'];ls=rec['library_step'];tel=ls['stitch_telemetry'];rollback+=bool(tel.get('budget_rollback'))
                    for entry in sr['evaluated_candidates']:
                        if arm=='G2_frozen_meta':
                            assert Policy.from_record(entry['policy'],fallback_extra_ops=lib_before.meta_extra_ops).meta_components==before.meta_components
                        ra=entry.get('real_v1_assay')
                        if ra is not None:
                            assays+=1;complete+=ra['assay_complete'];informative+=ra['informative'];assay_u+=ra['parent_U'];reasons[ra['reason']]=reasons.get(ra['reason'],0)+1
                            variants.add(json.dumps(entry['policy']['body'],sort_keys=True))
                            assert entry.get('second_order_assay') is None
                            if entry.get('selected') and entry['accepted']:
                                assert ra['accepted'] and ra['assay_complete'] and ra['informative'];promotions.append(dict(generation=tr['generation'],kind=entry['delta']['kind'],assay=ra['comparison']))
                    ra=tel.get('real_v1_assay')
                    if ra is not None:
                        assays+=1;complete+=ra['assay_complete'];informative+=ra['informative'];assay_u+=ra['parent_U'];reasons[ra['reason']]=reasons.get(ra['reason'],0)+1
                        if ls['admitted_meta']:
                            assert ra['accepted'] and ra['assay_complete'] and ra['informative'];promotions.append(dict(generation=tr['generation'],kind='mabs',assay=ra['comparison'],names=ls['admitted_meta']))
                    if arm=='G2_frozen_meta':assert not ls['admitted_meta']
                previous=tr['state']
            rows.append(dict(seed=seed,transfer_solved=last['transfer']['solved'],transfer_U=last['transfer']['resource_cost']['U'],held_solved=last['held']['solved'],held_U=last['held']['resource_cost']['U'],learning_U=r['learning_U'],commit_failures=r['hard_commit_failures'],meta_mutations=mutation_count,promotions=promotions,assays=assays,assay_complete=complete,assay_informative=informative,assay_U=assay_u,reasons=reasons,distinct_assayed_policy_bodies=len(variants),library_rollbacks=rollback,nonnull_transitions=records))
        totals={k:sum(r[k] for r in rows) for k in ('transfer_solved','transfer_U','held_solved','held_U','learning_U','commit_failures','meta_mutations','assays','assay_complete','assay_informative','assay_U','library_rollbacks','nonnull_transitions')};totals['promoted_seeds']=sum(bool(r['promotions']) for r in rows)
        groups[arm]=dict(completed=len(rows),totals=totals,rows=rows)
    if set(groups)!=set(ARMS) or tuple(seeds)!=SEEDS:return dict(groups=groups,missing=missing)
    t=groups['G2_meta']['totals'];f=groups['G2_frozen_meta']['totals'];full=not missing
    gate=dict(population_complete=full,noninferiority=(t['transfer_solved']>=83 and t['transfer_U']<=11_239_388_593) if full else None,acquisition=(t['promoted_seeds']>=3) if full else None,commit_and_freeze=(t['commit_failures']==f['commit_failures']==f['meta_mutations']==0) if full else None,transplant=None,cold_audit=None,gate_2_meta='NOT_EVALUABLE' if not full else 'PENDING_EXTERNAL_AND_COLD_AUDIT')
    if full and any(gate[k] is False for k in ('noninferiority','acquisition','commit_and_freeze')):gate['gate_2_meta']='NO_GO_QUANTITATIVE'
    return dict(groups=groups,missing=missing,gate=gate)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--population',type=Path,default=ROOT/'results_G2_meta');p.add_argument('--out',type=Path);a=p.parse_args();r=summarize(a.population);s=json.dumps(r,indent=2)
    if a.out:a.out.write_text(s+'\n')
    else:print(s)
