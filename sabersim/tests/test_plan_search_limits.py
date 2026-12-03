"""Search limits must not be confused with exhaustive completion."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import plan_search as ps
from core.policies import Decision


class InlineExecutor:
    """Exercise search control flow without starting worker processes."""

    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def map(self, function, values):
        return map(function, values)


def root_candidate(times, options=("basic",)):
    trace = tuple(Decision(i, "actor", "action", options, "basic", False, t)
                  for i, t in enumerate(times))
    return ps.Candidate(
        script=(), outcome="victory", elapsed_av=100.0,
        metrics=SimpleNamespace(outcome="victory", elapsed_av=100.0),
        trace=trace, rows=0)


class PlanSearchLimitsTest(unittest.TestCase):
    def setUp(self):
        self.patches = patch.multiple(ps, ProcessPoolExecutor=InlineExecutor,
                                      SCORE_MODE="av", BRANCH_OBSERVER=None)
        self.patches.start()
        self.addCleanup(self.patches.stop)

    def run_root(self, root, max_depth, **kwargs):
        return ps.search(width=0, max_depth=max_depth, verbose=False,
                         evaluator=lambda script: root, **kwargs)[3]

    def test_zero_depth_with_live_root_is_truncated(self):
        stats = self.run_root(root_candidate((10.0,)), max_depth=0)
        self.assertTrue(stats.truncated)
        self.assertEqual(stats.stopped_by, "depth")
        self.assertEqual(stats.depth, 0)
        self.assertEqual(stats.battles, 1)

    def test_positive_depth_with_live_frontier_is_truncated(self):
        stats = self.run_root(root_candidate((10.0, 20.0)), max_depth=1)
        self.assertTrue(stats.truncated)
        self.assertEqual(stats.stopped_by, "depth")
        self.assertEqual(stats.depth, 1)

    def test_natural_completion_at_depth_limit_is_not_truncated(self):
        stats = self.run_root(root_candidate((10.0,)), max_depth=1)
        self.assertFalse(stats.truncated)
        self.assertIsNone(stats.stopped_by)

    def test_already_complete_root_at_zero_depth_is_not_truncated(self):
        stats = self.run_root(root_candidate(()), max_depth=0)
        self.assertFalse(stats.truncated)
        self.assertIsNone(stats.stopped_by)

    def test_bound_pruned_root_at_zero_depth_is_not_truncated(self):
        stats = self.run_root(root_candidate((100.0,)), max_depth=0)
        self.assertFalse(stats.truncated)
        self.assertIsNone(stats.stopped_by)

    def test_time_stop_reason_is_preserved(self):
        stats = self.run_root(root_candidate((10.0, 20.0)), max_depth=1,
                              max_seconds=0)
        self.assertTrue(stats.truncated)
        self.assertEqual(stats.stopped_by, "time")

    def test_battle_stop_reason_is_preserved(self):
        stats = self.run_root(root_candidate((10.0, 20.0), ("basic", "skill")),
                              max_depth=1, max_battles=1)
        self.assertTrue(stats.truncated)
        self.assertEqual(stats.stopped_by, "battles")

    def test_actual_battle_zero_depth_does_not_certify_root(self):
        def enemies():
            return ps._apply_hp(ps.hsr_sim.build_enemies(), 4_500_000)

        with patch.multiple(ps, MAX_TIME=500.0, build_enemies=enemies):
            _, root, incumbent, stats = ps.search(
                width=0, max_depth=0, max_battles=10, verbose=False)
        self.assertEqual(root.outcome, "victory")
        self.assertFalse(root.complete)
        self.assertLess(root.bound, incumbent - ps.EPS)
        self.assertTrue(stats.truncated)
        self.assertEqual(stats.stopped_by, "depth")


if __name__ == "__main__":
    unittest.main()
