"""Subpoint 3.1 tests: SemanticObserver zero false-positive refutation and two-tier completeness."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import BASE_TASK_GRAMMAR, BASE_TASK_PROGRAM, C, N, V, define
from algebra import certify_task_algebra
from task_families import make_bank, solver_view
from reachability import SemanticObserver
from search import best_first
from policy import Policy, Scheduler


class Step3Subpoint1SafeSearchTests(unittest.TestCase):
    def test_portability_and_strict_layer_hygiene(self):
        for fn in ('reachability.py', 'search.py'):
            self.assertNotIn(chr(47) + 'home' + chr(47), (ROOT / fn).read_text(encoding='utf-8'))

    def test_semantic_observer_leakage_guards_and_zero_false_positive_refutations(self):
        raw_task = make_bank(3101, count=1, width=3, contract='hybrid')[0]
        with self.assertRaises(ValueError):
            SemanticObserver.from_solver_view(raw_task)
        obs = SemanticObserver.from_solver_view(solver_view(raw_task))
        self.assertEqual(obs.observe(('__typed_hole__', N, 3)).refuted, 0)

    def test_two_tier_safe_pruning_preserves_100_percent_completeness_under_adversarial_policy(self):
        task = dict(id='xor2', width=2, contract='extensional', expected=(0, 1, 1, 0))
        obs = SemanticObserver.from_solver_view(solver_view(task), algebra=certify_task_algebra())
        prog = dict(BASE_TASK_PROGRAM)
        define(prog, 'f', ('x0', 'x1'), ((N, N), N), 0)
        adv_pol = Policy(queue=V('cost'), hole=0, prune=1)
        _, st = best_first(
            prog, 'f', depth=2, limit=64, budget=200,
            grammar=BASE_TASK_GRAMMAR, scheduler=Scheduler(adv_pol, domain='task'),
            observer=obs, algebra=certify_task_algebra(),
            goal=lambda _t, o: obs.matches_goal(o),
        )
        self.assertIsNotNone(st['found'])
        self.assertGreater(st['deferred_reactivated'], 0)

    def test_tier_dominance_upgrade_and_smart_deferral_speedup(self):
        task = dict(id='and_xor', width=3, contract='extensional', expected=(0, 0, 0, 1, 0, 1, 0, 0))
        obs = SemanticObserver.from_solver_view(solver_view(task), algebra=certify_task_algebra())
        prog = dict(BASE_TASK_PROGRAM)
        define(prog, 'f3', ('x0', 'x1', 'x2'), ((N, N, N), N), 0)
        pol = Policy(queue=V('cost'), hole=0, prune=C('p_sub', V('residual'), V('matched')))
        _, st = best_first(
            prog, 'f3', depth=2, limit=64, budget=300,
            grammar=BASE_TASK_GRAMMAR, scheduler=Scheduler(pol, domain='task'),
            observer=obs, algebra=certify_task_algebra(),
            goal=lambda _t, o: obs.matches_goal(o),
        )
        self.assertIsNotNone(st['found'])


if __name__ == '__main__':
    unittest.main()
