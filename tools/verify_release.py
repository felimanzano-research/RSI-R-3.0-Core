#!/usr/bin/env python3
"""Publication-only verifier; no learning, mutations or cold audits are executed."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import re
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
SEEDS = set(range(60332, 60352))
ARMS = ('A_capped', 'H_capped', 'F_bridge', 'F_escape', 'G2_meta', 'G2_frozen_meta')
FIELDS = ('transfer_solved', 'transfer_U', 'held_solved', 'held_U', 'learning_U', 'campaign_exhausted')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def load(p):
    return json.loads(p.read_text())


def verify_manifest(root, relative):
    seen = set()
    for line in (root / relative).read_text().splitlines():
        h, name = line.split(maxsplit=1)
        name = name.lstrip('*')
        p = (root / name).resolve()
        require(p.is_relative_to(root.resolve()), f'Unsafe path: {name}')
        require(p not in seen, f'Duplicate manifest entry: {name}')
        require(digest(p) == h, f'Hash mismatch: {name}')
        seen.add(p)
    return len(seen)


def table():
    with (ROOT / 'paper/per_seed.csv').open(newline='') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ('seed', *FIELDS):
            r[k] = int(r[k])
    require(len(rows) == 120, 'Expected 120 selected rows')
    require({(r['arm'], r['seed']) for r in rows} == {(a, s) for a in ARMS for s in SEEDS}, 'Arm/seed mismatch')
    require(Counter(r['source'] for r in rows) == {'AH_reused': 38, 'capped': 82}, 'Reuse mismatch')
    agg = {a: {k: sum(r[k] for r in rows if r['arm'] == a) for k in FIELDS} for a in ARMS}
    require(agg == load(ROOT / 'paper/aggregate.json'), 'Aggregate table mismatch')
    f = load(ROOT / 'analysis_F_escape/summary.json')
    b = load(ROOT / 'analysis_F_bridge/summary.json')
    p = load(ROOT / 'logs/V22_integration/population_full.json')
    refs = {'A_capped': f['paired']['A_capped']['reference'], 'H_capped': f['paired']['H_capped']['reference'], 'F_bridge': b['aggregate_complete'], 'F_escape': f['aggregate'], **{a: p['groups'][a]['totals'] for a in ARMS[-2:]}}
    for a in ARMS:
        for k in FIELDS[:-1]:
            require(agg[a][k] == refs[a][k], f'Archived aggregate mismatch: {a} {k}')
    for a in ARMS[-2:]:
        for r in p['groups'][a]['rows']:
            orig = next(x for x in rows if x['arm'] == a and x['seed'] == r['seed'])
            require(all(orig[k] == r[k] for k in FIELDS[:-1]), f'G2 seed mismatch {a}/{r["seed"]}')
    return rows, agg


def historical_certificate():
    c = load(ROOT / 'logs/V22_integration/phaseC_pass.json')
    require(c['status'] == 'pass' and c['dag']['acyclic'], 'Certificate failed')
    require(c['identity']['python'] == [3, 13, 5], 'Unexpected archived interpreter')
    require(len(c['identity']['sources']) == 31 and len(c['identity']['tests']) == 90, 'Certificate scope mismatch')
    for group in ('sources', 'tests'):
        for name, h in c['identity'][group].items():
            require(digest(ROOT / name) == h, f'Certificate hash mismatch: {name}')
    require(len(c['runs']) == 10, 'Incomplete Phase C sequence')
    counts = []
    for i, run in enumerate(c['runs']):
        require(run['exit'] == 0 and run['command'] == c['identity']['commands'][i], 'Phase C command or exit mismatch')
        path = ROOT / run['log']
        require(digest(path) == run['sha256'], f'Phase C log hash mismatch: {path.name}')
        if i < 8:
            m = re.search(r'Ran (\d+) tests? in', path.read_text())
            require(m is not None, f'Missing test count: {path.name}')
            counts.append(int(m.group(1)))
    require(counts == [122, 8, 11, 5, 10, 7, 7, 9], f'Test count mismatch: {counts}')
    for i, arm, u, h in [(9, 'F_bridge', 6257793564, '3d5ed07acf13a15e9f29939fc93cf664f95b846723d312f6943704827789a970'), (10, 'F_escape', 6257793605, 'e5800bcb925781ace2824c2717e7dc2914e4e4cbd879bf457694025386686c0c')]:
        d = load(ROOT / f'logs/V22_integration/phaseC/{i:02}.log')
        require(d['arm'] == arm and d['learning_U'] == u and d['logical_sha256'] == d['semantic_digest'] == h, 'Historical parity mismatch')
    return sum(counts)


def decisions(agg):
    L = ROOT / 'logs/V22_integration'
    g1 = load(ROOT / 'analysis_F_escape/gate1_verdict.json')
    require(g1['gate1'] == 'GO' and all(g1['quantitative_gates'].values()) and g1['cold_audit_passed'], 'Gate 1 mismatch')
    final = load(L / 'gate2_meta_final.json')
    g = final['gate']
    require(g == {'population_complete': True, 'noninferiority': True, 'acquisition': False, 'commit_and_freeze': True, 'transplant': None, 'cold_audit': True, 'gate_2_meta': 'NO_GO_ACQUISITION', 'transplant_status': 'NOT_EVALUABLE_NO_ACQUIRED_MECHANISM'}, 'Gate 2-Meta verdict mismatch')
    require(final['eligible_transplant_seeds'] == [], 'Unexpected eligible transplant')
    require(agg['G2_meta']['transfer_solved'] >= 83 and agg['G2_meta']['transfer_U'] <= 11239388593, 'Transfer gate mismatch')
    a = final['audits']
    require({(x['arm'], x['seed']) for x in a} == {(arm, s) for arm in ARMS[-2:] for s in (60332,60341,60351)} and len(a) == 6, 'Audit population mismatch')
    require(all(x['exit'] == 0 and x['passed'] and x['hard_commit_failures'] == 0 for x in a), 'Cold audit failed')
    require(sum(x['semantic_checks'] for x in a) == 1631784 and sum(x['cost_identities'] for x in a) == 2855, 'Cold audit count mismatch')
    for x in a:
        prefix = L / f'cold_{x["arm"]}_{x["seed"]}'
        require(prefix.with_suffix('.exit').read_text().strip() == '0', 'Cold exit mismatch')
        raw = load(prefix.with_suffix('.json'))
        # Audit records may contain additional detail; compare the exact aggregate fields when present.
        for k in ('semantic_checks', 'cost_identities', 'hard_commit_failures', 'generations'):
            if k in raw:
                require(raw[k] == x[k], f'Cold record mismatch: {prefix.name}/{k}')
    inner = load(L / 'inner_outcomes.json')
    require(inner['scopes'] == {'complete': 526, 'incomplete': 6}, 'Assay completion mismatch')
    require(inner['pairs'] == {'complete:0,0': 412, 'complete:1,1': 106, 'incomplete:0,0': 6, 'complete:0,1': 6, 'complete:1,0': 2}, 'Assay pairs mismatch')
    require(sum(v['meta_exp:20'] for v in inner['arms'].values()) == 1064 and sum(v['promoted'] for v in inner['arms'].values()) == 0, 'Inner search mismatch')
    require(inner['meta_stitch']['meta_stitch:no_candidate'] == 233 and inner['meta_stitch']['rolled_back'] == 68 and inner['meta_stitch']['admitted_count'] == 0, 'Meta Stitch mismatch')
    s = load(L / 'sensitivity_full.json')['counts']
    require(s['assay_records'] == 924 and s['real_v1:inactive_library_slot'] == 392 and s['both_arms_started'] == 532 and s['complete_same_bridge'] == 526 and s['accepted'] == s['promotions'] == 0, 'Sensitivity totals mismatch')
    support = load(L / 'transplant_bank_support.json')
    require(len(support['rows']) == 20 and all(r['unique_w3'] == 40 and r['new_banks']['dev']['available'] == 0 and r['new_banks']['val']['available'] == 0 and r['new_banks']['bridge']['available'] == 6 for r in support['rows']), 'Bank support mismatch')
    return g['gate_2_meta']


def full(rows, ah):
    require(ah is not None, '--full requires --ah-root')
    ah = ah.resolve()
    manifests = {m: verify_manifest(ROOT, m) for m in ['release/SHA256SUMS_G2_campaigns.txt', 'release/SHA256SUMS_Gate1_campaigns.txt', 'SHA256SUMS_G2_V22_INTEGRATION.txt']}
    manifests['AH/SHA256SUMS.txt'] = verify_manifest(ah, 'SHA256SUMS.txt')
    require(manifests['SHA256SUMS_G2_V22_INTEGRATION.txt'] == 624 and manifests['AH/SHA256SUMS.txt'] == 344, 'Original manifest counts mismatch')
    reuse = {(r['capped_arm'], r['seed']): r for r in load(ROOT / 'results_F_capped/reused_controls.json')}
    require(len(reuse) == 38, 'Reuse map mismatch')
    for r in rows:
        a, seed = r['arm'], r['seed']
        if r['source'] == 'AH_reused':
            x = reuse[a, seed]
            base = ah / 'results_AH_metered' / x['source_arm'] / str(seed)
            s = load(base / 'summary.json')
            require(s['spec']['config']['seed'] == seed and s['metering_digest'] == x['metering_digest'] and s['archive_sha256'] == x['archive_sha256'], f'Reuse identity mismatch {a}/{seed}')
            rr = s['rows']; t = s['trajectory']['points'][-1]; end = rr[-1]
            d = dict(transfer_solved=t['transfer_solved'], held_solved=t['held_solved'], transfer_U=end['transfer']['U'], held_U=end['held']['U'], learning_U=sum(y['learning']['U'] for y in rr), campaign_exhausted=0)
            require(d['learning_U'] == x['learning_U'], 'Reuse learning mismatch')
        else:
            folder = 'results_F_capped' if a in ('H_capped','F_bridge') else 'results_F_escape' if a == 'F_escape' else 'results_G2_meta'
            base = ROOT / folder / a / str(seed)
            s = load(base / 'summary.json')
            require(s['seed'] == s['config']['seed'] == seed, f'Seed mismatch: {a}/{seed}')
            rr = s['rows']; end = rr[-1]
            d = {k: end[k] for k in ('transfer_solved','held_solved','transfer_U','held_U')}
            d['learning_U'] = s['learning_U']; d['campaign_exhausted'] = sum(y['status'] == 'campaign_exhausted' for y in rr)
            require(sum(y['learning_U'] for y in rr) == d['learning_U'], 'Learning sum mismatch')
        require(len(rr) == 20 and s['archive_sha256'] == r['archive_sha256'] == digest(base / 'campaign.json.gz'), f'Campaign hash mismatch {a}/{seed}')
        require(all(d[k] == r[k] for k in FIELDS), f'Summary mismatch {a}/{seed}')
    primary = list((ROOT / 'results_G2_meta').glob('*/*/campaign.json.gz')) + list((ROOT / 'results_F_capped').glob('*/*/campaign.json.gz')) + list((ROOT / 'results_F_escape').glob('*/*/campaign.json.gz')) + list((ah / 'results_AH_metered').glob('*/*/campaign.json.gz'))
    require(len(primary) == 122 and all(int(p.parent.name) in SEEDS for p in primary), 'Unexpected primary campaign or seed')
    return {'manifests': manifests, 'selected_campaigns': len(rows), 'raw_primary_campaigns': len(primary), 'reused_controls': len(reuse), 'reserved_population_records': 0}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--full', action='store_true')
    p.add_argument('--ah-root', type=Path)
    a = p.parse_args()
    n = verify_manifest(ROOT, 'SHA256SUMS_REPO.txt')
    rows, agg = table()
    result = {'status': 'PASS', 'light_manifest_files': n, 'selected_rows': len(rows), 'archived_phaseC_tests': historical_certificate(), 'archived_gate2_meta': decisions(agg), 'new_learning_runs': 0, 'fresh_tests_or_cold_audits': 0}
    if a.full:
        result['raw_verification'] = full(rows, a.ah_root)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
