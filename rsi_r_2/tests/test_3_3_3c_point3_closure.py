"""Subpoint 3.3.3.c tests: Point 1-3 acyclic DAG closure, hygiene, and unified dual-domain integration."""
import ast
from collections import deque
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V, ast_nodes
from meta_cegar import MetaCEGARObserver
from task_families import banks, macro_mux
from baselines import bottom_up_enum, classic_dnf
from policy import (
    ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy,
    are_policies_equivalent, classify_policy_delta,
)
from stitch import EMPTY_LIBRARY, audit_dual_library, evolve_dual_library
from tasks import (
    audit_evaluation, evaluate, improves, paired_obs_comparison,
)


POINTS_1_TO_3_DAG = {
    '__init__.py': set(),
    # Point 1: Exact Meta-Domain Formal Guarantees
    'vm.py': set(),
    'core.py': {'vm'},
    'qf_lia.py': {'core'},
    'algebra.py': {'vm', 'core', 'qf_lia'},
    'probe_bank.py': {'vm', 'core', 'qf_lia'},
    'meta_cegar.py': {'core', 'qf_lia', 'probe_bank'},
    # Point 2: DAG Circuits, Modular Families & Strong Baselines
    'circuit.py': {'vm', 'core'},
    'task_families.py': {'core', 'circuit'},
    'baselines.py': {'core', 'circuit', 'task_families'},
    # Point 3: Safe Two-Tier Search, Stitch DualLibrary & Paired Occam Evaluation
    'reachability.py': {'core'},
    'search.py': {'core', 'meta_frontier'},
    'policy.py': {'vm', 'core', 'meta_cegar'},
    'stitch.py': {
        'vm', 'core', 'qf_lia', 'algebra', 'meta_cegar',
        'circuit', 'task_families', 'reachability', 'search', 'policy',
    },
    'tasks.py': {
        'core', 'circuit', 'task_families', 'reachability',
        'search', 'policy', 'stitch',
     'contextual_memory'},
}


# F.0 adds only a leaf accounting module and explicit imports to these layers.
POINTS_1_TO_3_DAG['resource_meter.py'] = set()
for _metered in ('vm', 'core', 'qf_lia', 'algebra', 'probe_bank', 'meta_cegar', 'circuit', 'reachability', 'search', 'stitch', 'tasks'):
    POINTS_1_TO_3_DAG[_metered + '.py'].add('resource_meter')


class Step3Subpoint3Part3cPoint3ClosureTests(unittest.TestCase):
    def test_acyclic_dag_milestone_isolation_and_zero_legacy_hygiene(self):
        pkg_files = {p.name: p for p in ROOT.glob('*.py')}
        self.assertTrue(set(POINTS_1_TO_3_DAG).issubset(set(pkg_files)))

        local_stems = {name[:-3] for name in pkg_files}
        stdlib = set(sys.stdlib_module_names)
        hardcoded_home = chr(47) + 'home' + chr(47)
        legacy_tokens = (
            't08_', 's08_', 'bundle09', 'bundle10',
            'policy08', 'tasks08', 'rsi08', 'rsi10',
        )

        # Build actual package import graph & verify exact layer specs + zero legacy/penalty tokens
        adj = {stem: set() for stem in local_stems}
        in_deg = {stem: 0 for stem in local_stems}

        for fname, py_path in sorted(pkg_files.items()):
            stem = fname[:-3]
            src = py_path.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, src, f'Hardcoded host path in {fname}')
            for tok in legacy_tokens:
                self.assertNotIn(tok, src, f'Legacy token {tok!r} in {fname}')

            tree = ast.parse(src)
            actual_local_deps = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    self.assertNotEqual(
                        node.id, 'MAX_CIRCUIT_PENALTY', f'Forbidden penalty constant in {fname}'
                    )
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split('.')[0]
                        self.assertIn(top, stdlib | local_stems, f'External import {top} in {fname}')
                        if top in local_stems and top != stem:
                            actual_local_deps.add(top)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split('.')[0]
                    self.assertIn(top, stdlib | local_stems, f'External import {top} in {fname}')
                    if top in local_stems and top != stem:
                        actual_local_deps.add(top)

            if fname in POINTS_1_TO_3_DAG:
                self.assertEqual(
                    actual_local_deps,
                    POINTS_1_TO_3_DAG[fname],
                    f'Exact DAG dependency mismatch in {fname}',
                )

            for dep in actual_local_deps:
                adj[dep].add(stem)
                in_deg[stem] += 1

        # Kahn's algorithm: prove entire package import graph is 100% acyclic
        q = deque(sorted(s for s, d in in_deg.items() if d == 0))
        topo_order = []
        while q:
            u = q.popleft()
            topo_order.append(u)
            for v in sorted(adj[u]):
                in_deg[v] -= 1
                if in_deg[v] == 0:
                    q.append(v)
        self.assertEqual(len(topo_order), len(local_stems), 'Import cycle detected in rsi_r_2!')

        # Cross-milestone & synthesizer-vs-baseline isolation invariants
        for synth_mod in ('reachability.py', 'search.py', 'policy.py', 'stitch.py', 'tasks.py'):
            self.assertNotIn('baselines', POINTS_1_TO_3_DAG[synth_mod])

        # Verify all test files have zero hardcoded paths and zero non-stdlib external imports
        test_files = sorted((ROOT / 'tests').glob('test_*.py'))
        self.assertGreaterEqual(len(test_files), 16)
        for tf in test_files:
            tsrc = tf.read_text(encoding='utf-8')
            self.assertNotIn(hardcoded_home, tsrc, f'Hardcoded host path in {tf.name}')
            for node in ast.walk(ast.parse(tsrc)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split('.')[0], stdlib | local_stems)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertIn(node.module.split('.')[0], stdlib | local_stems)

    def test_unified_points_1_to_3_dual_self_improvement_and_audit_closure(self):
        b_hyb = banks(90333, 0, count=4, width=3, max_depth=3, contract='hybrid')

        # 1. Craft two policies sharing a recurring meta-hinge `p_ifpos(p_sub(a, b), p_sub(a, b), 0)`
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        cand_pol = Policy(
            queue=C('p_sub', C('p_add', V('cost'), V('residual')), V('matched')),
            hole=C('p_sub', 0, V('remaining')),
            prune=hinge(V('refuted'), 0),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=C('p_sub', V('cost'), hinge(V('gain'), V('refuted'))),
        )
        helper_peer = Policy(
            queue=C('p_add', V('cost'), hinge(V('residual'), V('matched'))),
            hole=0,
            prune=V('refuted'),
            library=MDL_REFERENCE_POLICY.library,
            hindsight=0,
            meta_queue=V('cost'),
        )

        # Verify `classify_policy_delta` & `MetaCEGARObserver` universal proofs
        delta_vs_anc = classify_policy_delta(cand_pol, ANCESTOR)
        self.assertEqual(delta_vs_anc.kind, 'joint')
        delta_vs_occam = classify_policy_delta(cand_pol, OCCAM_SEMANTIC_POLICY)
        self.assertEqual(delta_vs_occam.kind, 'meta_only')
        self.assertEqual(delta_vs_occam.changed_slot_names, ('meta_queue',))

        # 2. Evaluate `ANCESTOR` vs `cand_pol` on `validation` & `development`
        val_anc = evaluate(ANCESTOR, b_hyb['validation'], budget=350, anytime_refine_budget=60)
        val_cand = evaluate(cand_pol, b_hyb['validation'], budget=350, anytime_refine_budget=60, record_traces=True)
        comp_val = paired_obs_comparison(val_cand, val_anc)
        self.assertTrue(comp_val.accepted)
        self.assertTrue(improves(val_cand, val_anc))

        # 3. Dual Stitch step: simultaneously learn BOTH `abs_0` (task MUX) and `mabs_0` (meta hinge),
        #    compress `cand_pol`, and verify universal CEGAR equivalence before/after compression!
        mux_corpus = (
            macro_mux(C('op_xor', V('x0'), V('x1')), V('x2'), V('x0')),
            macro_mux(C('op_xor', V('x1'), V('x2')), V('x0'), V('x1')),
            macro_mux(C('op_xor', V('x0'), V('x2')), V('x1'), V('x2')),
        )
        dual_lib, dual_tel = evolve_dual_library(
            cand_pol,
            EMPTY_LIBRARY,
            task_corpus=mux_corpus,
            assay_tasks=b_hyb['development'][:1],
            policy_corpus=(cand_pol, helper_peer),
            max_new_task=1,
            max_new_meta=1,
        )
        self.assertEqual(dual_tel['added_task'], ['abs_0'])
        self.assertEqual(dual_tel['added_meta'], ['mabs_0'])

        compressed_pol = dual_lib.bind_policy(cand_pol, compress=True)
        self.assertIn('mabs_0', repr(compressed_pol.body))
        self.assertLess(ast_nodes(compressed_pol.body), ast_nodes(cand_pol.body))
        self.assertTrue(are_policies_equivalent(compressed_pol, cand_pol))

        obs_meta = MetaCEGARObserver(
            extra_ops=dual_lib.meta_extra_ops,
            algebra=dual_lib.meta_algebra,
            incumbent=compressed_pol.components,
        )
        self.assertEqual(obs_meta.observe(compressed_pol.body).refuted, 1000)
        self.assertGreater(obs_meta.audit(), 40)

        # 4. Evaluate compressed dual-library policy on unseen `held` (w=3) & `transfer` (w=4),
        #    compare against `classic_dnf` & `bottom_up_enum`, and run full JSON-roundtrip audits!
        held_res = evaluate(
            compressed_pol, b_hyb['held'],
            dual_library=dual_lib, budget=350, anytime_refine_budget=60, record_traces=True,
        )
        tr_res = evaluate(
            compressed_pol, b_hyb['transfer'],
            dual_library=dual_lib, budget=850, anytime_refine_budget=90, record_traces=True,
        )
        tr_dnf = classic_dnf(b_hyb['transfer'])
        tr_bu = bottom_up_enum(
            b_hyb['transfer'], max_depth=3, max_nodes=9, budget=10_000,
            extra_defs=dual_lib.task_extra_defs,
        )
        self.assertEqual(tr_dnf['solved'], 0)
        self.assertGreaterEqual(tr_res['consistent'], 1)
        self.assertGreaterEqual(tr_bu['consistent'], 1)

        lib_json = json.loads(json.dumps(dual_lib.record()))
        self.assertGreater(audit_dual_library(lib_json), 25)
        self.assertGreater(
            audit_evaluation(val_cand, b_hyb['validation'], reference_summary=val_anc, comparison_record=comp_val),
            60,
        )
        self.assertGreater(audit_evaluation(held_res, b_hyb['held'], library_record=lib_json), 60)
        self.assertGreater(audit_evaluation(tr_res, b_hyb['transfer'], library_record=lib_json), 60)


if __name__ == '__main__':
    unittest.main()
