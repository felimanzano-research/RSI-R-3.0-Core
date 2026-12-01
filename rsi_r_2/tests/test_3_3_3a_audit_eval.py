"""Subpoint 3.3.3.a tests: tamper-evident `audit_search_trace` and `audit_evaluation`."""
import ast
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from task_families import banks, macro_mux, make_bank
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy
from stitch import EMPTY_LIBRARY, evolve_dual_library
from tasks import (
    audit_evaluation, audit_search_trace, evaluate, paired_obs_comparison,
)


class Step3Subpoint3Part3aAuditEvalTests(unittest.TestCase):
    def test_portability_and_strict_layer_hygiene(self):
        layer_tasks = {'contextual_memory', 
            'core', 'circuit', 'task_families', 'reachability',
            'search', 'policy', 'stitch', 'resource_meter',
        }
        allowed_all = {p.stem for p in ROOT.glob('*.py')}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10', 'MAX_CIRCUIT_PENALTY',
        )

        t_src = (ROOT / 'tasks.py').read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, t_src)
        for tok in legacy_tokens:
            self.assertNotIn(tok, t_src)
        for node in ast.walk(ast.parse(t_src)):
            if isinstance(node, ast.Name):
                self.assertNotEqual(node.id, 'MAX_CIRCUIT_PENALTY')
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | layer_tasks)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | layer_tasks)

        test_src = Path(__file__).read_text(encoding='utf-8')
        self.assertNotIn(hardcoded_home, test_src)
        for node in ast.walk(ast.parse(test_src)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split('.')[0], stdlib | allowed_all)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split('.')[0], stdlib | allowed_all)

    def test_authentic_traces_json_roundtrip_two_tier_deferral_and_dual_library_audit(self):
        b_hyb = banks(70333, 0, count=3, width=3, max_depth=3, contract='hybrid')['development']

        # 1. Authentic `ANCESTOR` vs `OCCAM_SEMANTIC_POLICY` with `record_traces=True` + JSON roundtrip
        r_anc = evaluate(ANCESTOR, b_hyb, budget=220, anytime_refine_budget=60, record_traces=True)
        r_occ = evaluate(OCCAM_SEMANTIC_POLICY, b_hyb, budget=220, anytime_refine_budget=60, record_traces=True)
        comp = paired_obs_comparison(r_occ, r_anc)

        checks_occ = audit_evaluation(
            r_occ, b_hyb, reference_summary=r_anc, comparison_record=comp
        )
        self.assertGreater(checks_occ, 50)

        # JSON serialization turns node keys into strings and tuples into lists: must still pass 100%!
        json_occ = json.loads(json.dumps(r_occ))
        json_anc = json.loads(json.dumps(r_anc))
        json_comp = json.loads(json.dumps(comp.record()))
        self.assertEqual(
            audit_evaluation(json_occ, b_hyb, reference_summary=json_anc, comparison_record=json_comp),
            checks_occ,
        )

        # 2. Two-tier safe deferral + reactivation trace (`prune = 1` defers 100% of feasible nodes!)
        mcsp_2 = make_bank(70334, count=2, width=3, family='mux_routing', max_depth=3, contract='mcsp')
        defer_pol = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=1,
        )
        r_def = evaluate(defer_pol, mcsp_2, budget=350, anytime_refine_budget=120, record_traces=True)
        self.assertGreater(r_def['total_policy_deferred'], 0)
        self.assertGreater(r_def['total_deferred_reactivated'], 0)
        self.assertGreater(audit_evaluation(r_def, mcsp_2), 50)

        # 3. Learned Stitch `DualLibrary` (`abs_0` = `mux`) + serialized `library_record` audit
        mux_corpus = tuple(
            macro_mux(C('op_xor', V('x0'), V('x1')), V(a), V(b))
            for a, b in (('x2', 'x3'), ('x3', 'x2'), ('x1', 'x3'))
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        r_lib = evaluate(
            OCCAM_SEMANTIC_POLICY, mcsp_2,
            dual_library=lib_mux, budget=300, anytime_refine_budget=100, record_traces=True,
        )
        lib_rec = json.loads(json.dumps(lib_mux.record()))
        self.assertGreater(audit_evaluation(r_lib, mcsp_2, library_record=lib_rec), 50)

    def test_tamper_detection_across_traces_rows_counters_libraries_and_occam_verdicts(self):
        b_hyb = banks(70335, 0, count=3, width=3, max_depth=3, contract='hybrid')['development']
        r_anc = evaluate(ANCESTOR, b_hyb, budget=220, anytime_refine_budget=60, record_traces=True)
        r_occ = evaluate(OCCAM_SEMANTIC_POLICY, b_hyb, budget=220, anytime_refine_budget=60, record_traces=True)

        # Locate a solved/consistent trace with multiple pops and child nodes
        target_row = next(r for r in r_occ['rows'] if r['consistent'])
        tid = target_row['id']
        orig_trace = r_occ['traces'][tid]

        # Forgery 1: Violate two-tier heap precedence (mark root popped at step 1 as `tier = 1` while
        #            Wait: at step 1 only root is in queue; instead elevate a later popped `tier=0` node
        #            to `tier=1` while another `tier=0` node is already live, OR lower a live unpopped node's priority!)
        bad_heap = copy.deepcopy(orig_trace)
        popped_ids = bad_heap['popped_order']
        second_pop_id = popped_ids[1]
        # Find another node live at step 2 (`enq_pop <= 1` and `nid != popped_ids[0]` and `nid != second_pop_id`)
        live_other = next(
            nid for nid, entry in bad_heap['nodes'].items()
            if entry[2] <= 1 and nid not in (popped_ids[0], second_pop_id)
        )
        bad_heap['nodes'][live_other][4] = bad_heap['nodes'][second_pop_id][4] - 9999
        with self.assertRaisesRegex(ValueError, 'Two-tier heap precedence violated'):
            audit_search_trace(bad_heap, expected_found_term=target_row['term'])

        # Forgery 2: Violate tier precedence (`tier=1` popped while `tier=0` node is live!)
        bad_tier = copy.deepcopy(orig_trace)
        bad_tier['nodes'][second_pop_id][9] = 1
        with self.assertRaisesRegex(ValueError, 'Two-tier heap precedence violated'):
            audit_search_trace(bad_tier, expected_found_term=target_row['term'])

        # Forgery 3a: Pop step <= enqueue step
        bad_order = copy.deepcopy(orig_trace)
        bad_order['nodes'][second_pop_id][2] = 99
        with self.assertRaisesRegex(ValueError, 'before/at enqueue 99'):
            audit_search_trace(bad_order, expected_found_term=target_row['term'])

        # Forgery 3b: Unpopped child's enqueue step != parent's pop step
        unpopped_child = next(
            nid for nid, entry in orig_trace['nodes'].items()
            if entry[1] is not None and entry[3] is None
        )
        bad_causal = copy.deepcopy(orig_trace)
        bad_causal['nodes'][unpopped_child][2] = bad_causal['nodes'][unpopped_child][2] + 1
        with self.assertRaisesRegex(ValueError, 'enqueued at .* popped at'):
            audit_search_trace(bad_causal, expected_found_term=target_row['term'])

        # Forgery 4: Non-single-hole syntactic jump (`child.term` mutates non-hole structure)
        child_with_call_parent = next(
            nid for nid, entry in orig_trace['nodes'].items()
            if entry[1] is not None and isinstance(orig_trace['nodes'][entry[1]][8], tuple)
            and orig_trace['nodes'][entry[1]][8][0] == 'call'
        )
        bad_syntax = copy.deepcopy(orig_trace)
        bad_syntax['nodes'][child_with_call_parent][8] = C('op_xor', 0, 1)
        with self.assertRaisesRegex(ValueError, 'hole'):
            audit_search_trace(bad_syntax, expected_found_term=target_row['term'])

        # Forgery 5: Solution node mismatch vs `expected_found_term`
        bad_sol = copy.deepcopy(orig_trace)
        bad_sol['solution_node_id'] = None
        with self.assertRaisesRegex(ValueError, 'solution_node_id is None'):
            audit_search_trace(bad_sol, expected_found_term=target_row['term'])

        # Forgery 6: Out-of-bounds feature vector inside `trace_nodes` (`nodes = 0` violates `nodes >= 1`)
        bad_feats = copy.deepcopy(orig_trace)
        bad_feats['nodes'][popped_ids[0]][7] = (0,) * 12
        with self.assertRaisesRegex(ValueError, 'outside bounds'):
            audit_search_trace(bad_feats, expected_found_term=target_row['term'])

        # Forgery 7: Counter mismatch on `total_policy_deferred` in `audit_evaluation`
        bad_cnt = copy.deepcopy(r_occ)
        bad_cnt['total_policy_deferred'] += 1
        with self.assertRaisesRegex(ValueError, 'total_policy_deferred'):
            audit_evaluation(bad_cnt, b_hyb)

        # Forgery 8: Task bank missing or mismatching IDs
        with self.assertRaisesRegex(ValueError, 'Evaluation row count'):
            audit_evaluation(r_occ, b_hyb[:-1])

        # Forgery 9: Tampered `DualLibrary` record (`proof_method` forged)
        mux_corpus = (
            macro_mux(V('x0'), V('x1'), V('x2')),
            macro_mux(V('x1'), V('x2'), V('x0')),
            macro_mux(V('x2'), V('x0'), V('x1')),
        )
        lib_mux, _ = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=mux_corpus, max_new_task=1, max_new_meta=0,
        )
        r_with_mux = evaluate(OCCAM_SEMANTIC_POLICY, b_hyb, dual_library=lib_mux, budget=300)
        forged_lib_rec = copy.deepcopy(lib_mux.record())
        forged_lib_rec['task_primitives'][0]['algebra']['proof_method'] = 'heuristic_sample'
        with self.assertRaisesRegex(ValueError, 'Invalid proof provenance'):
            audit_evaluation(r_with_mux, b_hyb, library_record=forged_lib_rec)

        # Forgery 10: Forged `accepted = True` on an `occam_gate_bloat` anti-Occam candidate!
        anti_holes = Policy(queue=C('p_sub', V('holes'), V('nodes')), hole=0, prune=V('refuted'))
        r_anti = evaluate(anti_holes, b_hyb, budget=220, anytime_refine_budget=60)
        real_comp = paired_obs_comparison(r_anti, r_occ)
        self.assertFalse(real_comp.accepted)
        forged_comp = real_comp.record()
        forged_comp['accepted'] = True
        with self.assertRaisesRegex(ValueError, 'Paired Occam comparison mismatch on accepted'):
            audit_evaluation(
                r_anti, b_hyb, reference_summary=r_occ, comparison_record=forged_comp
            )


if __name__ == '__main__':
    unittest.main()
