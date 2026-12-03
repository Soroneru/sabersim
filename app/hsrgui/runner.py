"""探索の実行（Run）。

サーバとは別のプロセスで動かす（探索は CPU を占有し、さらに sabersim が
内部でプロセスプールを立てるため）。進捗はファイル（events.jsonl）に追記し、
サーバはそれを読んで画面へ流す。停止は「cancel」ファイルの有無で伝える。
"""

from __future__ import annotations

import json
import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import paths  # noqa: F401
from . import bridge, search_worker
from .models import EnemyLineup, PartyDef, SolverConfig


class Cancelled(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class EventLog:
    def __init__(self, path: Path):
        self.path = path

    def emit(self, kind: str, **data) -> None:
        rec = {"t": _now(), "kind": kind, **data}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


_KIND_LABELS = {"action": "行動の種類", "ally_target": "味方の対象", "attack_target": "攻撃の対象",
                "ally_target.skill": "戦闘スキルの対象",
                "ally_target.memosprite_skill": "あたしが助ける！の対象",
                "attack_target.basic": "通常攻撃の対象", "attack_target.skill": "戦闘スキルの対象",
                "attack_target.enhanced_basic": "強化通常の対象"}


def _describe_scope(scope) -> str:
    """コンソールに出す1行。既定から変えたところが分かるようにする。"""
    parts = [f"必殺技の順番={'探索' if scope.ultimate_order else '固定'}",
             f"敵の狙い={'探索' if scope.enemy_target else 'ヘイト抽選'}"]
    for name, kind, on in scope.characters:
        parts.append(f"{name}の{_KIND_LABELS.get(kind, kind)}={'探索' if on else '固定'}")
    return " / ".join(parts)


def run_search(party: PartyDef, lineup: EnemyLineup, config: SolverConfig, workdir: Path,
               events: EventLog | None = None) -> dict:
    """探索して上位K件のルートを返す。sabersim の plan_search.search をそのまま使う。"""
    import plan_search as ps

    workdir.mkdir(parents=True, exist_ok=True)
    spec_path = workdir / "spec.json"
    cancel_path = workdir / "cancel"
    search_worker.write_spec(str(spec_path), party, lineup, config)
    os.environ[search_worker.ENV_SPEC] = str(spec_path)

    max_time = config.effective_max_time()
    ps.install_party(None)
    ps.install_scenario(max_time=max_time)
    search_worker.ensure_installed()
    ps.install_score(config.score)
    search_worker.ensure_installed()
    scope = ps.install_decisions(config.decisions.to_engine())

    victories: dict[tuple, float] = {}
    progress = {"battles": 0, "depth": 0, "best_av": None, "frontier": 0}
    # 最速撃破AVの推移（累積戦闘数, その時点までの最速AV）。結果タブの階段グラフに使う
    curve: list[list[float]] = []
    began = time.perf_counter()

    def record(battles: int, av: float, depth: int) -> None:
        av = round(av, 1)
        if curve and av >= curve[-1][1] - 1e-9:
            return
        curve.append([battles, av])
        if events is not None:
            events.emit("best", battles=battles, best_av=av, depth=depth,
                        elapsed_s=round(time.perf_counter() - began, 2))

    def note(cand) -> None:
        if cand.outcome == "victory":
            key = tuple(cand.full_script)
            if key not in victories or cand.elapsed_av < victories[key]:
                victories[key] = cand.elapsed_av

    def observer(depth, children, kept, dropped, pruned, incumbent):
        if progress["depth"] == 0 and incumbent < float("inf"):
            # 最初の深さ: 子の勝利より速い暫定解があれば、それは既定方針（根）で見つけたもの
            child_wins = [c.elapsed_av for c in children if c.outcome == "victory"]
            child_wins += [c.burst_av for c in children if getattr(c, "burst_victory", False)]
            if not child_wins or incumbent < min(child_wins) - 1e-9:
                record(0, incumbent, 0)
        for c in children:
            progress["battles"] += c.battles
            note(c)
            # 候補ごとに、勝った戦闘（本体または閉包の葉）の撃破AVで推移を更新する
            wins = []
            if c.outcome == "victory":
                wins.append(c.elapsed_av)
            if getattr(c, "burst_victory", False):
                wins.append(c.burst_av)
            if wins:
                record(progress["battles"], min(wins), depth)
        if incumbent < float("inf"):
            # 子に現れない形で縮んだ暫定解も取りこぼさない
            record(progress["battles"], incumbent, depth)
        progress["depth"] = depth
        progress["frontier"] = len(kept)
        improved = incumbent < float("inf") and (
            progress["best_av"] is None or incumbent < progress["best_av"] - 1e-9)
        if incumbent < float("inf"):
            progress["best_av"] = round(incumbent, 1)
        if events is not None:
            events.emit("progress", depth=depth, battles=progress["battles"],
                        best_av=progress["best_av"], frontier=len(kept),
                        pruned=len(pruned), elapsed_s=round(time.perf_counter() - began, 2))
            if improved:
                events.emit("log", level="INFO",
                            message=f"改善解: {progress['best_av']} AV（深さ {depth}）")
        if cancel_path.exists():
            raise Cancelled()

    if events is not None:
        events.emit("log", level="INFO",
                    message=f"探索開始: 幅={config.width or '無制限'} 戦闘上限={config.max_battles} "
                            f"打ち切りAV={max_time} スコア={config.score}")
        events.emit("log", level="INFO", message=f"探索する決定点: {_describe_scope(scope)}")
    prev = ps.install_observer(observer)
    stats = None
    best = root = None
    cancelled = False
    try:
        best, root, _incumbent, stats = ps.search(
            width=config.width, max_depth=config.max_depth, max_battles=config.max_battles,
            verbose=False, workers=config.workers, max_seconds=config.max_seconds,
            evaluator=search_worker.evaluate)
        note(root)
        note(best)
        if root is not None and root.outcome == "victory" and not curve:
            record(0, root.elapsed_av, 0)
    except Cancelled:
        cancelled = True
        if events is not None:
            events.emit("log", level="WARN", message="停止しました。ここまでの最良解を保存します")
    finally:
        ps.install_observer(prev)

    seconds = round(time.perf_counter() - began, 2)
    ranked = sorted(victories.items(), key=lambda kv: (kv[1], len(kv[0]), str(kv[0])))
    scripts = [list(s) for s, _ in ranked[: max(1, config.top_k)]]
    if not scripts:
        scripts = [list(best.full_script)] if best is not None else [[]]

    decisions = config.decisions.to_engine()
    routes = [bridge.replay(party, lineup, s, max_time, config.crit_mode, decisions)
              for s in scripts]
    routes.sort(key=lambda r: (r["outcome"] != "victory", r["clear_av"]))
    total_battles = stats.battles if stats else progress["battles"]
    return {
        "routes": routes,
        "curve": {"points": curve, "end_battles": total_battles},
        "stats": {
            "battles": stats.battles if stats else progress["battles"],
            "pruned": stats.pruned if stats else None,
            "dropped": stats.dropped if stats else None,
            "depth": stats.depth if stats else progress["depth"],
            "truncated": bool(stats.truncated) if stats else True,
            "stopped_by": (stats.stopped_by if stats else "cancel"),
            "seconds": seconds,
            "cancelled": cancelled,
            "victories_found": len(victories),
            "kit_default_av": root.elapsed_av if root is not None else None,
            "kit_default_outcome": root.outcome if root is not None else None,
        },
    }


def job_main(run_path: str) -> None:
    """別プロセスの入口。runs/{id}.json を読み、結果を書き戻す。"""
    run_file = Path(run_path)
    run = json.loads(run_file.read_text(encoding="utf-8"))
    workdir = run_file.with_suffix("")
    workdir.mkdir(parents=True, exist_ok=True)
    events = EventLog(workdir / "events.jsonl")
    try:
        snap = run["snapshot"]
        party = PartyDef(**snap["party"])
        lineup = EnemyLineup(**snap["lineup"])
        config = SolverConfig(**snap["solver"])
        result = run_search(party, lineup, config, workdir, events)
        best = result["routes"][0] if result["routes"] else None
        run["result"] = result
        run["status"] = "cancelled" if result["stats"]["cancelled"] else "done"
        run["best_clear_av"] = best["clear_av"] if best and best["outcome"] == "victory" else None
        run["best_outcome"] = best["outcome"] if best else None
        events.emit("log", level="INFO",
                    message=f"完了: {run['best_clear_av'] if run['best_clear_av'] is not None else '未撃破'}"
                            f" / 戦闘 {result['stats']['battles']} 回 / {result['stats']['seconds']} 秒")
    except Exception as exc:  # 失敗も結果として残す
        run["status"] = "failed"
        run["error"] = f"{type(exc).__name__}: {exc}"
        events.emit("log", level="ERROR", message=run["error"])
        events.emit("log", level="ERROR", message=traceback.format_exc()[-2000:])
    run["finished_at"] = _now()
    tmp = run_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, run_file)
    events.emit("done", status=run["status"], best_clear_av=run.get("best_clear_av"))
