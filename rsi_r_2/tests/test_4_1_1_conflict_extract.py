"""Subpoint 4.1.1 tests: causal two-tier `TraceConflict` extraction and zero-leakage `hindsight` bounds."""
import ast
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V, scalar_bool_truth, validate_feature_vector
from task_families import banks, make_bank
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY, Policy, Scheduler
from tasks import evaluate
from hindsight import (
    TraceConflict, build_conflict_features,
    extract_bank_conflicts, extract_solution_genealogy, extract_trace_conflicts,
)


class Step4Subpoint1Part1ConflictExtractTests(unittest.TestCase):
    def test_portability_and_clean_layer_hygiene(self):
        layer_hindsight = {'core', 'qf_lia', 'probe_bank', 'policy', 'stitch', 'tasks'}
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10', 'MAX_CIRCUIT_PENALTY',
        )

        h_src = (ROOT / 'hindsight.py').read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, h_src)
        for tok in legacy_tokens:
            self.assertNotIn(tok, h_src)
        for node in ast.walk(ast.parse(h_src)):
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | layer_hindsight)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | layer_hindsight)

        test_src = Path(__file__).read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, test_src)
        for node in ast.walk(ast.parse(test_src)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_causal_residency_two_tier_inversions_and_hindsight_feature_bounds(self):
        # 1. Extract exhaustive conflicts on `w = 3` modular tasks under `ANCESTOR`
        tasks_hyb = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')['development']
        summary_anc = evaluate(
            ANCESTOR, tasks_hyb, budget=800, anytime_refine_budget=80, record_traces=True
        )
        self.assertGreaterEqual(summary_anc['consistent'], 2)

        sched = Scheduler(OCCAM_SEMANTIC_POLICY, domain='task')
        total_raw_checked = 0
        for row in summary_anc['rows']:
            tid = row['id']
            tr = summary_anc['traces'][tid]
            if not row['consistent']:
                self.assertEqual(extract_trace_conflicts(tr, task_id=tid), ())
                continue

            chain, nodes_map, _ = extract_solution_genealogy(tr)
            self.assertGreaterEqual(len(chain), 2)
            gen_ids = {n[0] for n in chain}

            all_confs = extract_trace_conflicts(tr, task_id=tid, max_per_trace=None, deduplicate=False)
            # Exhaustive raw count equals exact number of non-genealogy pops in `1 .. sol_pop`!
            sol_pop = chain[-1][3]
            expected_detours = sum(
                1 for step_idx, nid in enumerate(tr['popped_order'], 1)
                if step_idx <= sol_pop and int(nid) not in gen_ids
            )
            self.assertEqual(len(all_confs), expected_detours)
            self.assertGreater(len(all_confs), 0)

            for c in all_confs:
                total_raw_checked += 1
                self.assertIn(c.ancestor_id, gen_ids)
                self.assertNotIn(c.detour_id, gen_ids)
                # Strict causal window: ancestor enqueued BEFORE detour popped BEFORE ancestor popped!
                self.assertLess(c.ancestor_enq_pop, c.detour_pop_step)
                self.assertLess(c.detour_pop_step, c.ancestor_pop_step)
                self.assertLessEqual(c.ancestor_pop_step, c.solution_pop_step)
                # Two-tier min-heap precedence at the moment of pop
                self.assertLessEqual(
                    (c.detour_tier, c.detour_priority),
                    (c.ancestor_tier, c.ancestor_priority),
                )
                # Optimal ancestor of a consistent solution NEVER has `refuted > 0`
                self.assertEqual(c.ancestor_features[6], 0)
                validate_feature_vector(c.ancestor_features, context='search')
                validate_feature_vector(c.detour_features, context='search')
                validate_feature_vector(c.conflict_features, context='hindsight')
                # Verify VM `Scheduler.score_conflict` executes cleanly on every conflict
                _ = sched.score_conflict(c)
                # JSON roundtrip exact equality
                rt = TraceConflict.from_record(json.loads(json.dumps(c.record())))
                self.assertEqual(rt, c)

            # Stratified `max_per_trace=4` respects cap and chronological `detour_pop_step` ordering
            capped = extract_trace_conflicts(tr, task_id=tid, max_per_trace=4, deduplicate=True)
            self.assertLessEqual(len(capped), 4)
            self.assertEqual(
                [c.detour_pop_step for c in capped],
                sorted(c.detour_pop_step for c in capped),
            )

        self.assertGreater(total_raw_checked, 25)

        # 2. Premature deferral (`tier_inversion`): `prune = matched` wrongly defers partial states
        #    as soon as `matched > 0` (`tier = 1`), letting `matched == 0` detours (`tier = 0`) pop first!
        t_d2 = [dict(
            id='prop_c', width=3, family='arith_carry', contract='mcsp',
            expected=scalar_bool_truth(C('op_and', C('op_xor', V('x0'), V('x1')), V('x2')), 3),
        )]
        bad_defer_pol = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=C('p_sub', C('p_add', 1, 1), V('holes')),
        )
        summary_defer = evaluate(
            bad_defer_pol, t_d2, max_depth=2, budget=300, anytime_refine_budget=60, record_traces=True
        )
        defer_confs, defer_stats = extract_bank_conflicts(
            summary_defer, max_per_task=40, max_total=100, deduplicate=True
        )
        self.assertGreater(len(defer_confs), 0)
        self.assertGreater(defer_stats['tier_inversions'], 0)
        tier_inv_sample = next(c for c in defer_confs if c.kind == 'tier_inversion')
        self.assertEqual((tier_inv_sample.detour_tier, tier_inv_sample.ancestor_tier), (0, 1))
        # Tier inversion sets `refuted >= 1000` and `bound >= 1000` in `conflict_features`!
        self.assertGreaterEqual(tier_inv_sample.conflict_features[6], 1000)
        self.assertGreaterEqual(tier_inv_sample.conflict_features[1], 1000)

    def test_zero_leakage_invariance_and_corrupted_trace_rejection(self):
        b_hyb = banks(41102, 0, count=4, width=3, max_depth=3, contract='hybrid')['development']
        res_orig = evaluate(
            OCCAM_SEMANTIC_POLICY, b_hyb, budget=350, anytime_refine_budget=70, record_traces=True
        )
        confs_orig, stats_orig = extract_bank_conflicts(res_orig)
        self.assertGreater(len(confs_orig), 0)

        # 1. Corrupt ALL ex-post hidden-row truth fields (`solved`, `overfit_count`, `row['solved']`)
        #    and verify JSON-serialized summary produces the IDENTICAL conflicts & stats!
        corrupted = json.loads(json.dumps(res_orig))
        corrupted['solved'] = 0
        corrupted['overfit_count'] = 999
        corrupted['solved_dag_gates'] = 99999
        for row in corrupted['rows']:
            row['solved'] = not row['solved']

        confs_corr, stats_corr = extract_bank_conflicts(corrupted)
        self.assertEqual(confs_corr, confs_orig)
        self.assertEqual(stats_corr, stats_orig)

        # 2. Invert hidden test bits on `b_hyb` BEFORE running `evaluate` and verify end-to-end invariance!
        flipped_bank = copy.deepcopy(b_hyb)
        for task in flipped_bank:
            obs_m = task['observed_mask']
            task['expected'] = tuple(
                bit if ((obs_m >> i) & 1) else (1 - bit)
                for i, bit in enumerate(task['expected'])
            )
        res_flip = evaluate(
            OCCAM_SEMANTIC_POLICY, flipped_bank, budget=350, anytime_refine_budget=70, record_traces=True
        )
        confs_flip, stats_flip = extract_bank_conflicts(res_flip)
        self.assertEqual(confs_flip, confs_orig)
        self.assertEqual(stats_flip, stats_orig)

        # 3. Missing traces or corrupted trace genealogy / heap precedence are rejected cleanly!
        no_traces = copy.deepcopy(res_orig)
        no_traces.pop('traces', None)
        with self.assertRaisesRegex(ValueError, 'record_traces=True'):
            extract_bank_conflicts(no_traces)

        consistent_row = next(r for r in res_orig['rows'] if r['consistent'])
        good_trace = res_orig['traces'][consistent_row['id']]

        # Corrupt detour priority above resident ancestor priority -> caught!
        bad_prec = copy.deepcopy(good_trace)
        c0 = extract_trace_conflicts(bad_prec, task_id=consistent_row['id'])[0]
        bad_prec['nodes'][c0.detour_id][4] = c0.ancestor_priority + 9999
        with self.assertRaisesRegex(ValueError, 'Two-tier heap precedence violated'):
            extract_trace_conflicts(bad_prec)

        # Break ancestor causal ordering (`enq_pop >= pop_step`) -> caught!
        bad_enq = copy.deepcopy(good_trace)
        chain, _, _ = extract_solution_genealogy(bad_enq)
        bad_enq['nodes'][chain[1][0]][2] = chain[1][3]
        with self.assertRaisesRegex(ValueError, 'enq_pop=.* >= pop_step'):
            extract_trace_conflicts(bad_enq)

        # Break genealogy continuity (`g_last.enq_pop == 0 != parent.pop_step`) -> caught!
        bad_chain = copy.deepcopy(good_trace)
        bad_chain['nodes'][chain[-1][0]][2] = 0
        with self.assertRaisesRegex(ValueError, 'Discontinuous genealogy'):
            extract_trace_conflicts(bad_chain)

        # Direct extreme values in `build_conflict_features` clamp cleanly into `hindsight` bounds
        ext = build_conflict_features(
            (0, 0, 1, 0, 0, 0, 0, 0, 1000, 0, 0, 1000),
            (50000, 50000, 99, 10, 8, 4, 1000, 1000, 0, 5000, -500, 0),
            ancestor_enq_pop=0,
            ancestor_pop_step=500,
            solution_pop_step=50,
            ancestor_tier=1,
            detour_tier=0,
            ancestor_priority=999999,
            detour_priority=-999999,
            steps_to_goal=999,
        )
        validate_feature_vector(ext, context='hindsight')
        self.assertEqual((ext[0], ext[1], ext[5]), (1000, 10000, 64))


if __name__ == '__main__':
    unittest.main()
