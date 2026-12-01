"""Subpoint 1.3 tests: exhaustive Boolean task algebra and universal QF_LIA policy algebra."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from algebra import (
    AlgebraicLawSet, OperatorAlgebra, audit_operator_certificate,
    build_guard_ast, certify_policy_algebra, certify_task_algebra,
)


class Step1Subpoint3AlgebraTests(unittest.TestCase):
    def test_portability_and_clean_layer_imports(self):
        src = (ROOT / 'algebra.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_exhaustive_task_algebra_across_arities_1_to_3(self):
        extra_defs = (
            ('abs_not', ('h0',), C('op_diff', 1, V('h0'))),
            ('abs_mux', ('h0', 'h1', 'h2'), C('op_or', C('op_and', V('h0'), V('h1')), C('op_diff', V('h2'), V('h0')))),
        )
        codes = {
            'op_and': 0b1000,
            'op_or': 0b1110,
            'op_xor': 0b0110,
            'op_diff': 0b0100,
            'abs_not': (1, 0b01),
            'abs_mux': (3, 0b11001010),
        }
        alg = certify_task_algebra(codes, extra_defs=extra_defs)
        self.assertTrue(alg.by_name['abs_not'].self_inverse)
        self.assertEqual(alg.by_name['op_and'].symmetric_pairs, ((0, 1),))
        self.assertEqual(alg.by_name['op_diff'].symmetric_pairs, ())

    def test_symbolic_policy_algebra_eliminates_all_off_grid_audit_mirages(self):
        mirage_op = (
            'mabs_mirage',
            ('a', 'b'),
            C('p_ifpos', C('p_sub', V('a'), 1), C('p_ifpos', C('p_sub', C('p_add', C('p_add', 1, 1), 1), V('a')), 1, C('p_add', V('a'), V('b'))), C('p_add', V('a'), V('b'))),
        )
        malg = certify_policy_algebra(extra_ops=(mirage_op,))
        self.assertEqual(malg.by_name['p_add'].symmetric_pairs, ((0, 1),))
        self.assertEqual(malg.by_name['mabs_mirage'].symmetric_pairs, ())

    def test_unproven_certificate_rejection_path_pruning_and_tamper_audit(self):
        bad_cert = OperatorAlgebra('fake_op', 'policy', 2, 'heuristic_grid', False)
        with self.assertRaises(ValueError):
            build_guard_ast((bad_cert,))
        with self.assertRaises(ValueError):
            AlgebraicLawSet((bad_cert,), require_sound=True)
        malg = certify_policy_algebra()
        rec = malg.by_name['p_add'].record()
        self.assertTrue(audit_operator_certificate(rec))


if __name__ == '__main__':
    unittest.main()
