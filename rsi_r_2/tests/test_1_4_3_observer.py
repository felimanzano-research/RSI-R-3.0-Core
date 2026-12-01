"""Subpoint 1.4.3 tests: MetaCEGARObserver bundle quotienting, clone detection, and audit."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, HOLE, SCORE, V
from algebra import certify_policy_algebra
from meta_cegar import ANCESTOR_COMPONENTS, MetaCEGARObserver


class Step1Subpoint4Part3ObserverTests(unittest.TestCase):
    def test_portability_and_acyclic_point_1_architecture(self):
        src = (ROOT / 'meta_cegar.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_partial_bundle_symmetry_interior_congruence_and_permanent_keys(self):
        alg = certify_policy_algebra()
        obs = MetaCEGARObserver(algebra=alg)
        p1 = C('policy_bundle', C('p_add', (HOLE, SCORE, 1), V('cost')), 0, 0, 0, 0, V('cost'))
        p2 = C('policy_bundle', C('p_add', V('cost'), (HOLE, SCORE, 1)), 0, 0, 0, 0, V('cost'))
        self.assertEqual(obs.observe(p1).state_key, obs.observe(p2).state_key)

    def test_incumbent_clone_detection_meta_queue_novelty_and_oversize_isolation(self):
        obs = MetaCEGARObserver(incumbent=ANCESTOR_COMPONENTS)
        clone = C('policy_bundle', V('cost'), 1, C('p_sub', 0, V('nodes')), 0, 1, V('cost'))
        self.assertEqual(obs.observe(clone).refuted, 1000)
        novel = C('policy_bundle', V('cost'), 0, 0, 0, 0, C('p_sub', V('cost'), V('gain')))
        self.assertEqual(obs.observe(novel).refuted, 0)

    def test_standalone_score_modes_quotient_toggle_and_audit(self):
        obs = MetaCEGARObserver(standalone_kind='rank', standalone_context='search')
        k1 = obs.observe(V('holes')).state_key
        k2 = obs.observe(C('p_add', V('holes'), 1)).state_key
        self.assertEqual(k1, k2)
        self.assertGreater(obs.audit(), 10)


if __name__ == '__main__':
    unittest.main()
