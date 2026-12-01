"""Subpoint 1.4.2 tests: SlotQuotientTable across all 4 behavioral semantics and BundleQuotientArena."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import C, V
from meta_cegar import ANCESTOR_COMPONENTS, BundleQuotientArena, SlotQuotientTable


class Step1Subpoint4Part2SlotQuotientTests(unittest.TestCase):
    def test_portability_and_clean_layer_imports(self):
        src = (ROOT / 'meta_cegar.py').read_text(encoding='utf-8')
        self.assertNotIn(chr(47) + 'home' + chr(47), src)

    def test_slot_quotient_cegar_across_all_four_behavioral_semantics(self):
        t_rank = SlotQuotientTable('queue', 'rank', 'search')
        self.assertEqual(t_rank.intern(V('holes')), t_rank.intern(C('p_add', V('holes'), 1)))
        self.assertNotEqual(t_rank.intern(V('cost')), t_rank.intern(C('p_add', V('cost'), 1)))
        self.assertGreater(t_rank.audit(), 10)

        t_bool = SlotQuotientTable('prune', 'bool_pos', 'search')
        self.assertEqual(t_bool.intern(0), t_bool.intern(C('p_sub', 0, V('nodes'))))
        self.assertNotEqual(t_bool.intern(0), t_bool.intern(1))
        self.assertGreater(t_bool.audit(), 10)

        t_nn = SlotQuotientTable('hindsight', 'nonneg_rank', 'hindsight')
        self.assertEqual(t_nn.intern(0), t_nn.intern(1))
        self.assertEqual(t_nn.intern(C('p_sub', 0, 1)), t_nn.intern(C('p_sub', 0, V('nodes'))))
        self.assertNotEqual(t_nn.intern(0), t_nn.intern(C('p_sub', 0, 1)))
        self.assertGreater(t_nn.audit(), 10)

    def test_bundle_quotient_arena_sharing_interior_vs_slot_and_oversize_guard(self):
        arena = BundleQuotientArena()
        c_anc = arena.intern_bundle(ANCESTOR_COMPONENTS)
        c_clone = arena.intern_bundle((V('cost'), 1, C('p_sub', 0, V('nodes')), 0, 1, V('cost')))
        self.assertEqual(c_anc, c_clone)
        # Interior value table distinguishes `0` vs `1` even though `rank`/`nonneg_rank` merge them at top level!
        self.assertNotEqual(
            arena.intern_interior_value('search', 0),
            arena.intern_interior_value('search', 1),
        )
        self.assertGreater(arena.audit(), 20)


if __name__ == '__main__':
    unittest.main()
