"""
局面指紋ビーム（`beam/fingerprint`）。

`scoreA` と同じ評価・下界・前線の深さを使うが、幅の境界で完全に同じ
`(score, bound)` を持つ候補だけは、次の決定点の局面指紋ごとに巡回して取る。

局面指紋は枝の同一視や削除には使わない。各組から1本ずつ取った後、2本目、
3本目へ進むことで、台本の辞書順が1局面に幅を偏らせるのを防ぐだけである。
明確に上位・下位の候補の順序は変えない。
"""

from __future__ import annotations

import argparse
import hashlib
import pickle
import time
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum

import plan_search as ps
from analysis import compute_metrics
from characters.plan_options import action_options
from core.policies import Plan, script_sort_key
from core.simulation import run_simulation


ALGORITHM_NAME = "beam/fingerprint"

# 分岐中に変わらないもの。再帰走査から外して指紋を小さくする。
STATIC_FIELDS = frozenset({
    "kit", "effect_sources", "action_policy", "ultimate_trigger_policy",
    "ultimate_order_policy", "stat_sources", "energy_gain", "stats",
    "element", "path", "level", "eidolon", "use_technique", "max_energy",
    "weaknesses", "res", "max_toughness", "flat_damage", "max_hp",
    "base_aggro", "sp_max", "sp_min", "on_toughness_damage",
})


def _callable_name(fn) -> tuple:
    return (getattr(fn, "__module__", ""),
            getattr(fn, "__qualname__", getattr(fn, "__name__", type(fn).__name__)))


def _fold(obj, seen):
    """循環を含む動的状態を、比較可能で決定的な値へ再帰的に畳む。"""
    if isinstance(obj, Enum):
        return (type(obj).__name__, obj.value)
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return round(obj, 6)
    if callable(obj):
        return ("callable",) + _callable_name(obj)
    # 同じオブジェクトを兄弟フィールドから何度も辿ると、所有者参照を持つバフや
    # countdown を介して走査量が指数的に増える。1局面の走査中は `seen` を共有し、
    # 2度目以降を参照に潰す。共有の有無も指紋に残る。
    tracked = isinstance(obj, (list, tuple, set, frozenset, dict)) \
        or getattr(obj, "__dict__", None) is not None
    if tracked:
        if id(obj) in seen:
            return ("ref", getattr(obj, "name", type(obj).__name__))
        seen.add(id(obj))
    if isinstance(obj, (list, tuple)):
        return tuple(_fold(x, seen) for x in obj)
    if isinstance(obj, (set, frozenset)):
        return tuple(sorted((_fold(x, seen) for x in obj), key=repr))
    if isinstance(obj, dict):
        return tuple(sorted(((str(k), _fold(v, seen)) for k, v in obj.items()
                             if str(k) not in STATIC_FIELDS), key=lambda x: x[0]))
    body = getattr(obj, "__dict__", None)
    if body is None:
        return repr(obj)
    return tuple(sorted(((k, _fold(v, seen)) for k, v in body.items()
                         if k not in STATIC_FIELDS), key=lambda x: x[0]))


def _name(obj) -> str:
    return str(getattr(obj, "name", obj)) if obj is not None else ""


def _rng_state(ctx) -> tuple:
    """将来の被弾先・ランダム対象を変えうる乱数系列も局面に含める。"""
    return tuple((name, stream.getstate())
                 for name, stream in sorted(ctx._streams.items()))


def state_fingerprint(ctx) -> bytes:
    """
    v42 の決定点局面を完全指紋へ畳む。

    味方・敵だけでなく、ターン位相、カウントダウン、保留追撃、ウェーブ、
    乱数系列を含む。`turn_id` は通し番号であり未来の挙動を変えないので除く。
    """
    turn = ctx.turn_state
    turn_key = None if turn is None else (
        turn.kind.value, _name(turn.owner), turn.phase.value)
    full = (
        round(float(ctx.current_time), 6), int(ctx.wave_index), turn_key,
        int(ctx.party.shared_sp),
        _fold(list(ctx.party.members), set()),
        _fold(list(ctx.waves), set()),
        _fold(list(ctx.countdowns), set()),
        _fold(list(ctx._pending_follow_ups), set()),
        bool(ctx._resolving_reactions), _rng_state(ctx),
    )
    return hashlib.sha256(pickle.dumps(full, protocol=5)).digest()


class FingerprintPlan(Plan):
    """各決定点で、選択前の局面指紋を Decision と同じ添字に保存する。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fingerprints = []

    def action_policy(self, actor, party, ctx=None):
        self.fingerprints.append(state_fingerprint(ctx))
        return super().action_policy(actor, party, ctx)

    def ultimate_order_policy(self, candidates, ctx):
        self.fingerprints.append(state_fingerprint(ctx))
        return super().ultimate_order_policy(candidates, ctx)


@dataclass
class FingerprintCandidate(ps.Candidate):
    decision_fingerprints: tuple = ()


def evaluate(script: tuple) -> FingerprintCandidate:
    """1戦闘を走らせ、全決定点の局面指紋を結果に添える。"""
    party = ps.build_party()
    plan = FingerprintPlan(tuple(script), options_fn=action_options)
    plan.attach(party)
    result = run_simulation(party, ps.build_enemies(), max_time=ps.MAX_TIME,
                            settings=ps.SETTINGS)
    if len(plan.fingerprints) != len(plan.trace):
        raise AssertionError("Decision と局面指紋の本数が一致しません")
    return FingerprintCandidate(
        script=tuple(script), outcome=result.outcome,
        elapsed_av=result.elapsed_av, metrics=compute_metrics(result),
        trace=tuple(plan.trace), rows=len(result.rows),
        decision_fingerprints=tuple(plan.fingerprints),
    )


def _next_fingerprint(candidate) -> bytes:
    index = len(candidate.script)
    fingerprints = getattr(candidate, "decision_fingerprints", ())
    if index >= len(fingerprints):
        raise AssertionError(
            f"次の決定点の指紋がありません: 台本長={index}, 指紋={len(fingerprints)}")
    return fingerprints[index]


def select_width(candidates, width):
    """
    `(score, bound)` の境界同点群だけを局面指紋ごとに巡回して取る。

    戻り値は `(kept, dropped)`。候補を同一視せず、必ず全てをどちらかへ返す。
    """
    ordered = sorted(candidates,
                     key=lambda c: (c.score, c.bound, script_sort_key(c.script)))
    if width <= 0 or len(ordered) <= width:
        return ordered, ()

    cutoff = (ordered[width - 1].score, ordered[width - 1].bound)
    better = [c for c in ordered if (c.score, c.bound) < cutoff]
    tied = [c for c in ordered if (c.score, c.bound) == cutoff]
    worse = [c for c in ordered if (c.score, c.bound) > cutoff]
    slots = width - len(better)

    groups = defaultdict(list)
    for candidate in tied:  # 台本順。辞書の挿入順もこれで決定的になる。
        groups[_next_fingerprint(candidate)].append(candidate)

    picked = []
    while len(picked) < slots:
        moved = False
        for bucket in groups.values():
            if bucket:
                picked.append(bucket.pop(0))
                moved = True
                if len(picked) >= slots:
                    break
        if not moved:
            break

    picked_ids = {id(c) for c in picked}
    dropped_tie = [c for c in tied if id(c) not in picked_ids]
    return better + picked, tuple(dropped_tie + worse)


def search(width=10, max_depth=200, max_battles=100_000, verbose=True,
           workers=None, max_seconds=None):
    """`plan_search` の共通骨格を、専用評価器と幅選抜で実行する。"""
    ps.install_score("av")
    return ps.search(
        width=width, max_depth=max_depth, max_battles=max_battles,
        verbose=verbose, workers=workers, max_seconds=max_seconds,
        evaluator=evaluate, width_selector=select_width)


def main():
    parser = argparse.ArgumentParser(description="局面指紋ビーム（beam/fingerprint）")
    parser.add_argument("--width", type=int, default=10)
    parser.add_argument("--max-depth", type=int, default=200)
    parser.add_argument("--max-battles", type=int, default=1_000_000_000)
    parser.add_argument("--hp", type=int, default=None)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--workers", type=int, default=None)
    args = parser.parse_args()

    if args.hp is not None:
        ps.install_scenario(args.hp)
    began = time.perf_counter()
    best, root, _incumbent, stats = search(
        width=args.width, max_depth=args.max_depth,
        max_battles=args.max_battles, verbose=not args.quiet,
        workers=args.workers)
    print(f"\n算法: {ALGORITHM_NAME}")
    ps.report(best, root, stats, time.perf_counter() - began)


if __name__ == "__main__":
    main()
