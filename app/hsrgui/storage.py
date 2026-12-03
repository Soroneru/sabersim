"""ローカル保存（user_data/）。

  workspace.json        問題定義とソルバー設定（自動保存の対象）
  runs/R-0001.json      Run（スナップショット・状態・結果）
  runs/R-0001/          作業フォルダ（spec.json / events.jsonl / cancel）
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import paths
from .models import (EnemyDef, EnemyLineup, PartyDef, Problem, SolverConfig, WaveDef,
                     Workspace)


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def default_workspace() -> Workspace:
    """初回起動時のサンプル。sabersim の hsr_sim と同じ敵の形を、探索が数秒で
    終わる HP にしてある。"""
    party = PartyDef(id="party-default", name="既定編成（sabersim hsr_sim）", source="default")
    lineups = [
        EnemyLineup(id="enemy-2wave", name="2ウェーブ（3体＋2体）", waves=[
            WaveDef(enemies=[EnemyDef(hp=1_500_000) for _ in range(3)]),
            WaveDef(enemies=[EnemyDef(hp=1_500_000) for _ in range(2)]),
        ]),
        EnemyLineup(id="enemy-boss", name="単体ボス 5M", waves=[
            WaveDef(enemies=[EnemyDef(hp=5_000_000, spd=132, max_toughness=480)]),
        ]),
    ]
    solvers = [
        SolverConfig(id="solver-default", name="ビーム幅8（標準）", party_id=party.id,
                     enemy_lineup_id="enemy-2wave", width=8, max_battles=3000),
        SolverConfig(id="solver-wide", name="ビーム幅32（精密）", party_id=party.id,
                     enemy_lineup_id="enemy-2wave", width=32, max_battles=20000),
    ]
    return Workspace(problem=Problem(parties=[party], enemy_lineups=lineups), solvers=solvers)


class Storage:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or paths.USER_DATA_DIR)
        self.runs_dir = self.root / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.ws_path = self.root / "workspace.json"

    # ---- ワークスペース ----
    def load_workspace(self) -> Workspace:
        if not self.ws_path.exists():
            ws = default_workspace()
            self.save_workspace(ws)
            return ws
        return Workspace(**json.loads(self.ws_path.read_text(encoding="utf-8")))

    def save_workspace(self, ws: Workspace) -> None:
        _write_json(self.ws_path, ws.model_dump())

    # ---- Run ----
    def run_path(self, run_id: str) -> Path:
        if not re.fullmatch(r"R-\d{4,}", run_id):
            raise ValueError(f"不正な Run ID: {run_id}")
        return self.runs_dir / f"{run_id}.json"

    def next_run_id(self) -> str:
        nums = [int(m.group(1)) for p in self.runs_dir.glob("R-*.json")
                if (m := re.fullmatch(r"R-(\d+)\.json", p.name))]
        return f"R-{(max(nums) + 1) if nums else 1:04d}"

    def create_run(self, solver: SolverConfig, party: PartyDef, lineup: EnemyLineup) -> dict:
        run_id = self.next_run_id()
        summary = (f"Beam w={solver.width or '∞'} / "
                   f"{'期待値' if solver.crit_mode == 'expected' else '確定会心'}"
                   f"{f' / {solver.target_rounds}R' if solver.target_rounds else ''}"
                   f" / {party.name} × {lineup.name}")
        run = {
            "run_id": run_id,
            "solver_id": solver.id,
            "solver_name": solver.name,
            "summary": summary,
            "status": "running",
            "best_clear_av": None,
            "best_outcome": None,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "finished_at": None,
            "snapshot": {"solver": solver.model_dump(), "party": party.model_dump(),
                         "lineup": lineup.model_dump()},
            "result": None,
        }
        _write_json(self.run_path(run_id), run)
        return run

    def load_run(self, run_id: str) -> dict:
        return json.loads(self.run_path(run_id).read_text(encoding="utf-8"))

    def save_run(self, run: dict) -> None:
        _write_json(self.run_path(run["run_id"]), run)

    def list_runs(self) -> list[dict]:
        out = []
        for p in sorted(self.runs_dir.glob("R-*.json"), reverse=True):
            try:
                run = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append({k: run.get(k) for k in
                        ("run_id", "solver_id", "solver_name", "summary", "status",
                         "best_clear_av", "best_outcome", "started_at", "finished_at")})
        return out

    def delete_run(self, run_id: str) -> None:
        p = self.run_path(run_id)
        if p.exists():
            p.unlink()
        shutil.rmtree(p.with_suffix(""), ignore_errors=True)

    def workdir(self, run_id: str) -> Path:
        return self.run_path(run_id).with_suffix("")
