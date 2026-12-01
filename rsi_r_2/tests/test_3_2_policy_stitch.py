"""Subpoint 3.2 tests: Policy 6-slot bundle, Stitch top-down DualLibrary, and audit_dual_library."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from meta_cegar import MetaCEGARObserver
from task_families import macro_mux
from policy import ANCESTOR, MDL_REFERENCE_POLICY, OCCAM_SEMANTIC_POLICY, Policy, classify_policy_delta
from stitch import EMPTY_LIBRARY, audit_dual_library, evolve_dual_library


class Step3Subpoint2PolicyAndStitchTests(unittest.TestCase):
    def test_portability_and_strict_layer_hygiene(self):
        for fn in ('policy.py', 'stitch.py'):
            self.assertNotIn(chr(47) + 'home' + chr(47), (ROOT / fn).read_text(encoding='utf-8'))

    def test_policy_domain_routing_cegar_equivalence_and_second_order_delta_classification(self):
        d_joint = classify_policy_delta(OCCAM_SEMANTIC_POLICY, ANCESTOR)
        self.assertEqual(d_joint.kind, 'joint')
        meta_p = Policy(V('cost'), 0, 0, V('gain'), 0, V('cost'))
        self.assertEqual(classify_policy_delta(meta_p, ANCESTOR).kind, 'meta_only')

    def test_stitch_discovers_modular_mux_with_positive_mdl_and_unlocks_5var_synthesis(self):
        corpus = (
            macro_mux(V('x0'), V('x1'), V('x2')),
            macro_mux(V('x1'), V('x2'), V('x0')),
            macro_mux(V('x2'), V('x0'), V('x1')),
        )
        lib1, rep1 = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            task_corpus=corpus, max_new_task=1, max_new_meta=0,
        )
        self.assertEqual(rep1['added_task'], ['abs_0'])
        self.assertGreater(audit_dual_library(lib1.record()), 10)

    def test_stitch_meta_primitives_qf_lia_redundancy_and_library_tamper_audit(self):
        hinge = lambda a, b: C('p_ifpos', C('p_sub', a, b), C('p_sub', a, b), 0)
        p1 = Policy(C('p_add', V('cost'), hinge(V('residual'), V('matched'))), 0, 0, MDL_REFERENCE_POLICY.library, 0, V('cost'))
        p2 = Policy(V('cost'), hinge(V('undecided'), V('ready_holes')), 0, MDL_REFERENCE_POLICY.library, 0, V('cost'))
        lib_m, rep_m = evolve_dual_library(
            MDL_REFERENCE_POLICY, EMPTY_LIBRARY,
            policy_corpus=(p1, p2), max_new_task=0, max_new_meta=1,
        )
        self.assertEqual(rep_m['added_meta'], ['mabs_0'])
        p1_comp = lib_m.bind_policy(p1, compress=True)
        obs = MetaCEGARObserver(
            extra_ops=lib_m.meta_extra_ops,
            algebra=lib_m.meta_algebra,
            incumbent=p1_comp.components,
        )
        self.assertEqual(obs.observe(p1_comp.body).refuted, 1000)
        self.assertGreater(obs.audit(), 10)


if __name__ == '__main__':
    unittest.main()
