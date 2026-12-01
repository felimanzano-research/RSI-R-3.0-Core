"""Subpoint 2.3 tests: `bottom_up_enum`, `exact_dag_synth`, and `classic_dnf` baselines."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from circuit import audit_bank_summary, verify_task_mask_hygiene
from task_families import make_bank
from baselines import bottom_up_enum, classic_dnf, exact_dag_synth


class Step2Subpoint3BaselinesTests(unittest.TestCase):
    def test_portability_clean_layer_imports_and_no_penalty_mixing(self):
        src = (ROOT / 'baselines.py').read_text(encoding='utf-8')
        self.assertNotIn('MAX_CIRCUIT_PENALTY', src)

    def test_exact_dag_optimality_shared_wire_advantage_and_audit(self):
        bk = make_bank(2301, count=3, width=3, family='shared_dag', contract='mcsp')
        res = exact_dag_synth(bk, max_gates=5, max_depth=3)
        self.assertEqual(res['solved'], 3)
        self.assertGreater(audit_bank_summary(res, {t['id']: t for t in bk}), 0)

    def test_leakage_guards_and_physical_zero_leakage_invariance(self):
        bk = make_bank(2302, count=2, width=3, family='modular', contract='hybrid')
        bk_flip = copy.deepcopy(bk)
        for t in bk_flip:
            om = t['observed_mask']
            t['expected'] = tuple(b if ((om >> i) & 1) else (1 - b) for i, b in enumerate(t['expected']))
            verify_task_mask_hygiene(t)
        r0 = classic_dnf(bk, verify_vm=False)
        r1 = classic_dnf(bk_flip, verify_vm=False)
        self.assertEqual([r['term'] for r in r0['rows']], [r['term'] for r in r1['rows']])
        b0 = bottom_up_enum(bk, max_nodes=7, budget=1000, verify_vm=False)
        b1 = bottom_up_enum(bk_flip, max_nodes=7, budget=1000, verify_vm=False)
        self.assertEqual([r['term'] for r in b0['rows']], [r['term'] for r in b1['rows']])


if __name__ == '__main__':
    unittest.main()
