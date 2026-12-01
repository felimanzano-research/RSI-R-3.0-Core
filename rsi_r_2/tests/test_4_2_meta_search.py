"""Subpoint 4.2 tests: 1st- and 2nd-order evolutionary `meta_search` and `audit_meta_search`."""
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

from core import C, HOLE, SCORE, V
from task_families import banks
from policy import ANCESTOR, OCCAM_SEMANTIC_POLICY, Policy
from stitch import DualLibrary, EMPTY_LIBRARY, MetaPrimitive
from tasks import evaluate
from meta_search import (
    audit_meta_search, evaluate_second_order_gain, evolve_policy,
)


class Step4Subpoint2MetaSearchTests(unittest.TestCase):
    def test_portability_and_acyclic_point_4_2_architecture(self):
        expected_meta_search_deps = {'productivity_assay', 
            'resource_meter', 'core', 'meta_cegar', 'task_families', 'search',
            'policy', 'stitch', 'tasks', 'hindsight', 'meta_frontier', 'meta_selection',
        }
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
            if fname == 'meta_search.py':
                self.assertEqual(deps, expected_meta_search_deps)
                self.assertNotIn('baselines', deps)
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

    def test_first_order_evolution_catches_myopic_holes_on_validation_and_generalizes(self):
        b = banks(60332, 0, count=6, width=3, max_depth=3, contract='hybrid')

        res = evolve_policy(
            ANCESTOR,
            b['development'],
            b['validation'],
            task_budget=450,
            anytime_refine_budget=70,
            mutation_depth=1,
            meta_limit=20,
            meta_budget=350,
            max_evals=6,
            max_conflicts=12,
            min_resolve_ratio=0.35,
            verify_vm=False,
        )
        self.assertTrue(res.accepted)
        self.assertEqual(res.promotion_kind, 'object_only')
        self.assertNotEqual(res.promoted, ANCESTOR)

        # Explicitly pit myopic `queue = V('holes')` ahead of Occam-aligned `queue = V('depth')`
        # and verify `evolve_policy` vetoes `V('holes')` via `occam_gate_bloat`!
        res_vs_holes = evolve_policy(
            ANCESTOR,
            b['development'],
            b['validation'],
            task_budget=450,
            anytime_refine_budget=70,
            roots_override=(
                C('policy_bundle', C('p_sub', V('holes'), V('nodes')), 0, V('refuted'), 0, 0, V('cost')),
                OCCAM_SEMANTIC_POLICY.body,
            ),
            meta_limit=4,
            meta_budget=50,
            max_evals=4,
            use_hindsight=False,
            verify_vm=False,
        )
        self.assertTrue(res_vs_holes.accepted)
        self.assertEqual(res_vs_holes.promoted, OCCAM_SEMANTIC_POLICY)
        self.assertIn(
            res_vs_holes.evaluated_candidates[0]['reason'],
            ('dev_rejected:occam_gate_bloat', 'val_rejected:occam_gate_bloat'),
        )

        # Zero hidden-row leakage: invert ALL hidden rows in `development` and `validation`
        # and verify `evolve_policy` promotes the EXACT same policy AST!
        dev_flip = copy.deepcopy(b['development'])
        val_flip = copy.deepcopy(b['validation'])
        for task in dev_flip + val_flip:
            obs_m = task['observed_mask']
            task['expected'] = tuple(
                bit if ((obs_m >> i) & 1) else (1 - bit)
                for i, bit in enumerate(task['expected'])
            )
        res_flip = evolve_policy(
            ANCESTOR,
            dev_flip,
            val_flip,
            task_budget=450,
            anytime_refine_budget=70,
            mutation_depth=1,
            meta_limit=20,
            meta_budget=350,
            max_evals=6,
            max_conflicts=12,
            min_resolve_ratio=0.35,
            verify_vm=False,
        )
        self.assertEqual(res_flip.promoted, res.promoted)

        # Out-of-sample `held` (w=3) improvement over `ANCESTOR`!
        held_anc = evaluate(ANCESTOR, b['held'], budget=450, anytime_refine_budget=70, verify_vm=False)
        held_prom = evaluate(res.promoted, b['held'], budget=450, anytime_refine_budget=70, verify_vm=False)
        held_occam = evaluate(res_vs_holes.promoted, b['held'], budget=450, anytime_refine_budget=70, verify_vm=False)
        self.assertGreater(held_prom['consistent'], held_anc['consistent'])
        self.assertGreaterEqual(held_prom['solved'], held_anc['solved'])
        self.assertGreater(held_occam['consistent'], held_anc['consistent'])
        self.assertGreaterEqual(held_occam['solved'], held_anc['solved'])

        # Full JSON round-trip audit passes!
        rec_json = json.loads(json.dumps(res.record()))
        checks = audit_meta_search(rec_json, b['development'], b['validation'])
        self.assertGreater(checks, 50)

    def test_second_order_evolution_across_all_meta_slots_and_tamper_audit(self):
        # 1. Direct verification of `evaluate_second_order_gain` on all 3 second-order slots:
        #    a) Slot 3 (`library`): `1` (bloat) rejected vs `V('gain')` accepted
        so_lib_bloat = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, 1, 0, V('cost')),
            ANCESTOR,
            changed_slots=(3,),
        )
        self.assertFalse(so_lib_bloat.accepted)
        self.assertIn('library', so_lib_bloat.regressed_slots)

        so_lib_good = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, V('gain'), 0, V('cost')),
            ANCESTOR,
            changed_slots=(3,),
        )
        self.assertTrue(so_lib_good.accepted)
        self.assertEqual(so_lib_good.improved_slots, ('library',))

        #    b) Slot 4 (`hindsight`): `-1` (veto-all) rejected vs `V('gain')` accepted
        so_hs_veto = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, 0, C('p_sub', 0, 1), V('cost')),
            ANCESTOR,
            changed_slots=(4,),
        )
        self.assertFalse(so_hs_veto.accepted)
        self.assertIn('hindsight', so_hs_veto.regressed_slots)

        so_hs_good = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, 0, V('gain'), V('cost')),
            ANCESTOR,
            changed_slots=(4,),
        )
        self.assertTrue(so_hs_good.accepted)
        self.assertEqual(so_hs_good.improved_slots, ('hindsight',))

        #    c) Slot 5 (`meta_queue`): `0 - nodes` rejected vs `cost - gain` accepted
        so_mq_bad = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, 0, 0, C('p_sub', 0, V('nodes'))),
            ANCESTOR,
            changed_slots=(5,),
        )
        self.assertFalse(so_mq_bad.accepted)
        self.assertIn('meta_queue', so_mq_bad.regressed_slots)

        so_mq_good = evaluate_second_order_gain(
            Policy(V('cost'), 0, 0, 0, 0, C('p_sub', V('cost'), V('gain'))),
            ANCESTOR,
            changed_slots=(5,),
        )
        self.assertTrue(so_mq_good.accepted)
        self.assertEqual(so_mq_good.improved_slots, ('meta_queue',))

        # 2. End-to-end `evolve_policy` promotion of a pure `meta_only` upgrade (with `DualLibrary` `mabs_0`)!
        lib_meta = DualLibrary(
            meta_primitives=(
                MetaPrimitive(
                    'mabs_0', ('a', 'b'),
                    C('p_ifpos', C('p_sub', V('a'), V('b')), C('p_sub', V('a'), V('b')), 0),
                    2, uses=3,
                ),
            )
        )
        inc_obj_strong = Policy(
            queue=OCCAM_SEMANTIC_POLICY.queue,
            hole=OCCAM_SEMANTIC_POLICY.hole,
            prune=OCCAM_SEMANTIC_POLICY.prune,
            library=0,
            hindsight=0,
            meta_queue=V('cost'),
            extra_ops=lib_meta.meta_extra_ops,
        )
        b_small = banks(60332, 0, count=4, width=3, max_depth=3, contract='hybrid')

        # Restrict roots to pure meta-slot edits `(library, hindsight, meta_queue)` to test 2nd-order loop fast
        meta_roots = (
            C('policy_bundle', inc_obj_strong.queue, inc_obj_strong.hole, inc_obj_strong.prune, (HOLE, SCORE, 1), 0, V('cost')),
            C('policy_bundle', inc_obj_strong.queue, inc_obj_strong.hole, inc_obj_strong.prune, 0, (HOLE, SCORE, 1), V('cost')),
            C('policy_bundle', inc_obj_strong.queue, inc_obj_strong.hole, inc_obj_strong.prune, 0, 0, (HOLE, SCORE, 2)),
        )
        res_meta = evolve_policy(
            inc_obj_strong,
            b_small['development'],
            b_small['validation'],
            dual_library=lib_meta,
            task_budget=300,
            anytime_refine_budget=60,
            mutation_depth=2,
            meta_limit=36,
            meta_budget=350,
            roots_override=meta_roots,
            verify_vm=False,
        )
        self.assertTrue(res_meta.accepted)
        self.assertEqual(res_meta.promotion_kind, 'meta_only')
        self.assertTrue(res_meta.delta.meta_changed and not res_meta.delta.object_changed)

        meta_json = json.loads(json.dumps(res_meta.record()))
        lib_json = json.loads(json.dumps(lib_meta.record()))
        self.assertGreater(
            audit_meta_search(
                meta_json, b_small['development'], b_small['validation'], library_record=lib_json
            ),
            10,
        )

        # 3. Tamper detection in `audit_meta_search`:
        #    a) Forged `accepted=True` with `promoted = incumbent` (`identical` clone) -> caught!
        bad_clone = copy.deepcopy(meta_json)
        bad_clone['promoted'] = copy.deepcopy(bad_clone['incumbent'])
        bad_clone['delta']['changed_slots'] = []
        bad_clone['delta']['kind'] = 'identical'
        with self.assertRaisesRegex(ValueError, 'identical'):
            audit_meta_search(
                bad_clone, b_small['development'], b_small['validation'], library_record=lib_json
            )

        #    b) Forged `accepted=True` on a rejected `second_order_assay` entry -> caught!
        rejected_meta_entries = [
            idx for idx, e in enumerate(meta_json['evaluated_candidates']) if not e['accepted']
        ]
        if rejected_meta_entries:
            bad_so = copy.deepcopy(meta_json)
            ridx = rejected_meta_entries[0]
            bad_so['evaluated_candidates'][ridx]['accepted'] = True
            with self.assertRaisesRegex(ValueError, 'Tampered second-order assay verdict'):
                audit_meta_search(
                    bad_so, b_small['development'], b_small['validation'], library_record=lib_json
                )


def tuples_eq(a, b):
    from core import tuples
    return tuples(a) == tuples(b)


if __name__ == '__main__':
    unittest.main()
