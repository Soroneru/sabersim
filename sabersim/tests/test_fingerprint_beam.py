"""`beam/fingerprint` の幅選抜と決定点指紋の検査。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import unittest
from types import SimpleNamespace

import fingerprint_beam as fb
import plan_search as ps


def candidate(label, fingerprint, score=(0, 100.0), bound=50.0):
    # 台本長1の次の決定点は添字1。
    return SimpleNamespace(
        script=(label,), score=score, bound=bound,
        decision_fingerprints=(b"unused", fingerprint))


class FingerprintBeamTest(unittest.TestCase):
    def test_boundary_tie_round_robins_over_fingerprints(self):
        candidates = [
            candidate("a", b"same"),
            candidate("b", b"same"),
            candidate("c", b"same"),
            candidate("d", b"other-1"),
            candidate("e", b"other-2"),
            candidate("f", b"other-3"),
        ]
        kept, dropped = fb.select_width(candidates, 3)
        self.assertEqual([c.script for c in kept], [("a",), ("d",), ("e",)])
        self.assertEqual(len(kept) + len(dropped), len(candidates))
        self.assertEqual({id(c) for c in kept}.intersection(id(c) for c in dropped), set())

    def test_strictly_better_stratum_is_never_scattered_out(self):
        better = candidate("a", b"one", score=(0, 90.0), bound=40.0)
        tied = [candidate(label, fp) for label, fp in
                (("b", b"x"), ("c", b"x"), ("d", b"y"), ("e", b"z"))]
        worse = candidate("f", b"last", score=(0, 110.0), bound=60.0)
        kept, dropped = fb.select_width([better, *tied, worse], 3)
        self.assertIn(better, kept)
        self.assertIn(worse, dropped)
        self.assertEqual(len(kept), 3)

    def test_evaluation_records_one_fingerprint_per_decision(self):
        ps.install_scenario(4_500_000)
        result = fb.evaluate(())
        self.assertEqual(len(result.decision_fingerprints), len(result.trace))
        self.assertTrue(all(len(fp) == 32 for fp in result.decision_fingerprints))


if __name__ == "__main__":
    unittest.main()
