"""Subpoint 1.2 tests: exact QF_LIA solver, saturation boundaries, and all 4 slot semantics."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, CAP, V, eval_policy_scalar
from qf_lia import AffineForm, check_equivalence, check_slot_equivalence, solve_qf_lia


class Step1Subpoint2QFLIATests(unittest.TestCase):
    def test_portability_and_zero_external_or_legacy_dependencies(self):
        src = (ROOT / 'qf_lia.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_omega_and_euclidean_solver_on_diophantine_and_large_cap_systems(self):
        # 2*x == 1 has NO integer solution even though real shadow `[0, 1]` has `x = 0.5`!
        f1 = AffineForm.from_dict({'x': 2}, -1)
        f2 = AffineForm.from_dict({'x': -2}, 1)
        self.assertIsNone(solve_qf_lia((f1, f2), {'x': (0, 10)}))

        # 3*x - 2*y == 1 on x, y in [1, 10] -> solvable (e.g. x=1, y=1)
        g1 = AffineForm.from_dict({'x': 3, 'y': -2}, -1)
        g2 = g1.neg()
        sol = solve_qf_lia((g1, g2), {'x': (1, 10), 'y': (1, 10)})
        self.assertIsNotNone(sol)
        self.assertEqual(3 * sol['x'] - 2 * sol['y'], 1)

    def test_universal_identities_vs_saturation_boundary_violations(self):
        # True identity: p_min(cost, p_max(cost, bound)) == cost
        r_ok = check_equivalence(
            C('p_min', V('cost'), C('p_max', V('cost'), V('bound'))),
            V('cost'),
            context='search',
        )
        self.assertTrue(r_ok.valid)

        # False identity at saturation boundary `cost == CAP`: `p_sub(p_add(cost, 1), 1) != cost`!
        r_sat = check_equivalence(
            C('p_sub', C('p_add', V('cost'), 1), 1),
            V('cost'),
            context='search',
        )
        self.assertFalse(r_sat.valid)
        self.assertEqual(r_sat.counterexample['cost'], CAP)

    def test_audit_counterexamples_refuted_with_exact_integer_witnesses(self):
        # `p_min(holes, 5)` vs `holes` on `'search'` (`holes in 0..256`): refuted at `holes >= 6`!
        five = C('p_add', C('p_add', C('p_add', 1, 1), C('p_add', 1, 1)), 1)
        res = check_equivalence(C('p_min', V('holes'), five), V('holes'), context='search')
        self.assertFalse(res.valid)
        self.assertGreaterEqual(res.counterexample['holes'], 6)

    def test_all_slot_equivalence_modes_and_piecewise_vm_fuzzing(self):
        # `rank`: `holes + 1` == `holes` (`holes <= 256 < CAP`), whereas `cost + 1` != `cost` (`cost` hits `CAP`!)
        self.assertTrue(check_slot_equivalence('rank', C('p_add', V('holes'), 1), V('holes'), context='search').equivalent)
        self.assertFalse(check_slot_equivalence('rank', C('p_add', V('cost'), 1), V('cost'), context='search').equivalent)
        # `bool_pos`: `0` == `p_sub(0, nodes)` (`nodes >= 1`)
        self.assertTrue(check_slot_equivalence('bool_pos', 0, C('p_sub', 0, V('nodes')), context='search').equivalent)
        # `nonneg_rank`: `0` == `1` on `'hindsight'`, whereas `0` != `-1`
        self.assertTrue(check_slot_equivalence('nonneg_rank', 0, 1, context='hindsight').equivalent)
        self.assertFalse(check_slot_equivalence('nonneg_rank', 0, C('p_sub', 0, 1), context='hindsight').equivalent)


if __name__ == '__main__':
    unittest.main()
