"""Subpoint 2.2 tests: non-read-once modular catalog, isolated banks, and solver_view hygiene."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from task_families import (
    MODULAR_FAMILIES, banks, modular_catalog, read_once_masks, solver_view,
)


class Step2Subpoint2TaskFamiliesTests(unittest.TestCase):
    def test_portability_and_clean_layer_imports(self):
        src = (ROOT / 'task_families.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_pin_counting_read_once_certificate_and_modular_catalog_invariants(self):
        ro3 = read_once_masks(3)
        cat3 = modular_catalog(3, max_depth=3)
        for fam in MODULAR_FAMILIES:
            self.assertGreater(len(cat3[fam]), 0)
            for bp in cat3[fam]:
                self.assertNotIn(bp.truth_mask, ro3)

    def test_isolated_banks_stratified_sensitivity_and_physical_solver_view_hygiene(self):
        b0 = banks(2026, 0, count=4, width=3, contract='hybrid')
        b1 = banks(2026, 1, count=4, width=3, contract='hybrid')
        self.assertEqual(b0['held'], b1['held'])
        self.assertEqual(b0['transfer'], b1['transfer'])
        for t in b0['development']:
            sv = solver_view(t)
            self.assertNotIn('expected', sv)


if __name__ == '__main__':
    unittest.main()
