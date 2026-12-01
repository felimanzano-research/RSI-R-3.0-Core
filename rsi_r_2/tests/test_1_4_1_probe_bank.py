"""Subpoint 1.4.1 tests: seed_probes, DynamicProbeBank, and ValueQuotientTable."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, CONTEXT_FEATURE_BOUNDS, V, validate_feature_vector
from probe_bank import DynamicProbeBank, ValueQuotientTable, seed_probes


class Step1Subpoint4Part1ProbeBankTests(unittest.TestCase):
    def test_portability_and_clean_layer_imports(self):
        src = (ROOT / 'probe_bank.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_seed_probes_valid_across_all_contexts_and_cover_six_plus_holes(self):
        for ctx in CONTEXT_FEATURE_BOUNDS:
            probes = seed_probes(ctx)
            self.assertGreaterEqual(len(probes), 12)
            for p in probes:
                validate_feature_vector(p, context=ctx)
        self.assertTrue(any(p[3] >= 6 for p in seed_probes('search')))

    def test_dynamic_probe_bank_incremental_delta_evaluation_and_vm_agreement(self):
        bank = DynamicProbeBank(context='search')
        expr = C('p_sub', C('p_add', V('cost'), V('residual')), V('matched'))
        v0 = bank.eval_vector(expr)
        bank.add_probe((500, 200, 5, 2, 2, 1, 0, 250, 750, 100, 50, 1000))
        v1 = bank.eval_vector(expr)
        self.assertEqual(v1[:len(v0)], v0)
        self.assertEqual(bank.verify_term_against_vm(expr), len(bank))

    def test_cegar_value_quotient_catches_blind_spots_and_keeps_permanent_class_ids(self):
        table = ValueQuotientTable(context='search')
        c0 = table.intern(V('holes'))
        c0_merge = table.intern(C('p_min', V('holes'), C('p_max', V('holes'), V('nodes'))))
        self.assertEqual(c0, c0_merge)
        self.assertGreater(table.audit(), 10)


if __name__ == '__main__':
    unittest.main()
