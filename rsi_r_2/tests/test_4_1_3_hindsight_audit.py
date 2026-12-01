"""Subpoint 4.1.3 tests: `audit_hindsight` tamper detection and `MetaCEGAR` + `HindsightFilter` integration."""
import ast
from collections import deque
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, POLICY_LEAVES, V
from meta_cegar import MetaCEGARObserver
from task_families import banks
from search import best_first
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    Scheduler, classify_policy_delta, mutation_roots, policy_program,
    universal_signature,
)
from stitch import DualLibrary, EMPTY_LIBRARY, MetaPrimitive
from tasks import evaluate
from hindsight import (
    HindsightFilter, audit_hindsight, curate_conflicts, extract_bank_conflicts,
)


class Step4Subpoint1Part3HindsightAuditTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_1_architecture(self):
        expected_hindsight_deps = {'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks'}
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        local_stems = {n[:-3] for n in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10',
        )

        adj = {s: set() for s in local_stems}
        in_deg = {s: 0 for s in local_stems}

        for fname, fpath in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = fpath.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src)
            for tok in legacy_tokens:
                self.assertNotIn(tok, src)
            deps = set()
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split('.')[0]
                        self.assertIn(top, stdlib | local_stems)
                        if top in local_stems and top != stem:
                            deps.add(top)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split('.')[0]
                    self.assertIn(top, stdlib | local_stems)
                    if top in local_stems and top != stem:
                        deps.add(top)
            if fname == 'hindsight.py':
                self.assertEqual(deps, expected_hindsight_deps)
            for d in deps:
                adj[d].add(stem)
                in_deg[stem] += 1

        q = deque(sorted(s for s, d in in_deg.items() if d == 0))
        topo = []
        while q:
            u = q.popleft()
            topo.append(u)
            for v in sorted(adj[u]):
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)
        self.assertEqual(len(topo), len(local_stems))

    def test_meta_search_integration_with_hindsight_filter_cegar_and_json_audit(self):
        b_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        summary_anc = evaluate(
            ANCESTOR, b_hyb, budget=800, anytime_refine_budget=80, record_traces=True
        )
        raw_confs, _ = extract_bank_conflicts(summary_anc, max_per_task=12, max_total=24)

        lib_meta = DualLibrary(
            meta_primitives=(
                MetaPrimitive(
                    'mabs_0', ('a', 'b'),
                    C('p_ifpos', C('p_sub', V('a'), V('b')), C('p_sub', V('a'), V('b')), 0),
                    2, uses=4,
                ),
            )
        )
        curator = Policy(
            V('cost'), 0, 0, MDL_REFERENCE_POLICY.library,
            V('gain'), V('cost'),
            extra_ops=lib_meta.meta_extra_ops,
        )
        curated, cur_report = curate_conflicts(
            curator, raw_confs, max_keep=12, dual_library=lib_meta
        )
        self.assertGreaterEqual(len(curated), 6)

        inc_bound = lib_meta.bind_policy(ANCESTOR)
        obs_meta = MetaCEGARObserver(
            extra_ops=lib_meta.meta_extra_ops,
            algebra=lib_meta.meta_algebra,
            incumbent=inc_bound.components,
        )
        h_filter = HindsightFilter(
            curated,
            extra_ops=lib_meta.meta_extra_ops,
            incumbent=inc_bound,
            arena=obs_meta.arena,
            min_resolve_ratio=0.35,
            max_premature_deferrals=0,
            allow_unchanged_queue_prune=True,
        )

        # Run `best_first` over `candidate_policy` with `MetaCEGARObserver` + `HindsightFilter`!
        terms, m_stats = best_first(
            policy_program(lib_meta.meta_extra_ops),
            'candidate_policy',
            lib_meta.meta_weights,
            depth=2,
            limit=60,
            budget=900,
            grammar=lib_meta.meta_grammar,
            extra_leaves=POLICY_LEAVES,
            scheduler=Scheduler(inc_bound, domain='meta'),
            observer=obs_meta,
            algebra=lib_meta.meta_algebra,
            roots=mutation_roots([inc_bound], depth=1),
            candidate_filter=h_filter,
        )
        self.assertEqual(len(terms), 60)
        # HindsightFilter actively prunes non-resolving object mutations (`filtered > 0`)!
        self.assertGreater(m_stats['filtered'], 0)

        seen_cids = set()
        deltas = set()
        verdict_pairs = []
        for _cost, body in terms:
            pol = Policy.from_body(body, extra_ops=lib_meta.meta_extra_ops)
            cids = universal_signature(pol, arena=obs_meta.arena)
            self.assertNotIn(cids, seen_cids)
            seen_cids.add(cids)
            delta = classify_policy_delta(pol, inc_bound, arena=obs_meta.arena)
            self.assertNotEqual(delta.kind, 'identical')
            deltas.add(delta.kind)
            verdict = h_filter.evaluate_policy(pol, count_telemetry=False)
            self.assertTrue(verdict.passed)
            verdict_pairs.append((pol.record(), verdict.record()))

        # Both genuine conflict-resolving object mutations AND passthrough `meta_only` mutations survive!
        self.assertIn('object_only', deltas)
        self.assertIn('meta_only', deltas)

        # Full JSON round-trip audit (even after corrupting hidden `solved` fields in `summary_anc`!)
        sum_json = json.loads(json.dumps(summary_anc))
        sum_json['solved'] = 999
        for r in sum_json['rows']:
            r['solved'] = True

        cur_json = json.loads(json.dumps([c.record() for c in curated]))
        pool_json = json.loads(json.dumps([c.record() for c in raw_confs]))
        rep_json = json.loads(json.dumps(cur_report))
        lib_json = json.loads(json.dumps(lib_meta.record()))
        verdicts_json = json.loads(json.dumps(verdict_pairs))

        checks = audit_hindsight(
            cur_json,
            evaluation_summary=sum_json,
            curator_policy=curator.record(),
            library_record=lib_json,
            curation_report=rep_json,
            raw_pool=pool_json,
            filter_verdicts=verdicts_json,
            filter_config=dict(
                incumbent=inc_bound.record(),
                min_resolve_ratio=0.35,
                max_premature_deferrals=0,
                allow_unchanged_queue_prune=True,
            ),
        )
        self.assertGreater(checks, 200)

    def test_tamper_detection_across_fabricated_conflicts_curation_and_verdicts(self):
        b_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        summary_anc = evaluate(
            ANCESTOR, b_hyb, budget=800, anytime_refine_budget=80, record_traces=True
        )
        raw_confs, _ = extract_bank_conflicts(summary_anc, max_per_task=8, max_total=16)
        curated, cur_rep = curate_conflicts(ANCESTOR, raw_confs, max_keep=8)

        # 1. Fabricated detour_id not present as a conflict against `ancestor_id` in trace
        bad_pair = [c.record() for c in curated]
        bad_pair[0]['detour_id'] = 999999
        with self.assertRaisesRegex(ValueError, 'Fabricated conflict pair'):
            audit_hindsight(bad_pair, evaluation_summary=summary_anc)

        # 2. Conflict forged on an inconsistent/unsolved task ID
        inconsistent_id = next(r['id'] for r in summary_anc['rows'] if not r['consistent'])
        bad_task = [c.record() for c in curated]
        bad_task[0]['task_id'] = inconsistent_id
        with self.assertRaisesRegex(ValueError, 'inconsistent or unknown task'):
            audit_hindsight(bad_task, evaluation_summary=summary_anc)

        # 3. Tampered `conflict_features` (`gain` inflated to +99999)
        bad_cfeats = [c.record() for c in curated]
        bad_cfeats[0]['conflict_features'][10] += 1000
        with self.assertRaisesRegex(ValueError, 'Tampered conflict_features'):
            audit_hindsight(bad_cfeats, evaluation_summary=summary_anc)

        # 4. Broken causal window (`detour_pop_step >= ancestor_pop_step`)
        bad_win = [c.record() for c in curated]
        bad_win[0]['detour_pop_step'] = bad_win[0]['ancestor_pop_step']
        with self.assertRaisesRegex(ValueError, 'Invalid conflict causal window'):
            audit_hindsight(bad_win)

        # 5. Tampered VM curation decision score
        bad_rep = copy.deepcopy(cur_rep)
        bad_rep['decisions'][0]['score'] = 777
        with self.assertRaisesRegex(ValueError, 'Curation decision mismatch on score'):
            audit_hindsight(
                curated,
                curator_policy=ANCESTOR,
                curation_report=bad_rep,
                raw_pool=raw_confs,
            )

        # 6. Forged `passed = True` on a rejected candidate policy in `filter_verdicts`
        h_f = HindsightFilter(curated, incumbent=ANCESTOR, allow_unchanged_queue_prune=False)
        real_v = h_f.evaluate_policy(ANCESTOR).record()
        self.assertFalse(real_v['passed'])
        forged_v = dict(real_v, passed=True)
        with self.assertRaisesRegex(ValueError, 'HindsightVerdict mismatch on passed'):
            audit_hindsight(
                curated,
                filter_verdicts=[(ANCESTOR.record(), forged_v)],
                filter_config=dict(incumbent=ANCESTOR.record(), allow_unchanged_queue_prune=False),
            )


if __name__ == '__main__':
    unittest.main()
