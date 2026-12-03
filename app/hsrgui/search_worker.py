"""探索の評価関数（プロセスプールの子でも動く形）。

sabersim の plan_search.search() は ProcessPoolExecutor で評価を並列化し、
子プロセスでは `_init_worker` が plan_search のモジュール変数を既定
（hsr_sim の編成・敵）に戻す。GUI で組んだ編成・敵を子にも届けるため、
仕様を JSON ファイルに書き、そのパスを環境変数で渡す（spawn の子にも継承される）。
評価のたびに plan_search の差し替えが自分のものか確かめ、違えば入れ直す
（fork の子は親の状態を引き継ぐが、initializer が既定に戻すため）。
"""

from __future__ import annotations

import json
import os

from . import paths  # noqa: F401
from .models import EnemyLineup, PartyDef, SolverConfig

ENV_SPEC = "HSRGUI_SEARCH_SPEC"

_state: dict = {"path": None, "party_fn": None, "enemies_fn": None,
                "max_time": None, "settings": None, "decisions": None}


def write_spec(path: str, party: PartyDef, lineup: EnemyLineup, config: SolverConfig) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"party": party.model_dump(), "lineup": lineup.model_dump(),
                   "config": config.model_dump()}, f, ensure_ascii=False)


def _load(path: str) -> None:
    from . import bridge
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    party = PartyDef(**data["party"])
    lineup = EnemyLineup(**data["lineup"])
    config = SolverConfig(**data["config"])

    def party_fn(_p=party, _c=config.crit_mode):
        return bridge.build_party(_p, _c)

    def enemies_fn(_l=lineup):
        return bridge.build_waves(_l)

    _state.update(path=path, party_fn=party_fn, enemies_fn=enemies_fn,
                  max_time=config.effective_max_time(), settings=bridge.settings_for(config),
                  decisions=config.decisions.to_engine())


def ensure_installed() -> None:
    import plan_search as ps
    path = os.environ.get(ENV_SPEC)
    if not path:
        raise RuntimeError(f"{ENV_SPEC} が設定されていません")
    if _state["path"] != path:
        _load(path)
    if ps.build_party is not _state["party_fn"] or ps.build_enemies is not _state["enemies_fn"]:
        ps.build_party = _state["party_fn"]
        ps.build_enemies = _state["enemies_fn"]
        ps.MAX_TIME = _state["max_time"]
        ps.SETTINGS = _state["settings"]
        ps.BASE_ACTION.clear()
        if ps.SCORE_MODE == "burst":
            ps.capture_base_action()
    # 探索する決定点の範囲。親が initializer で渡すが、仕様ファイルを正として揃える
    scope = ps.DecisionScope.from_dict(_state["decisions"])
    if ps.DECISION_SCOPE != scope:
        ps.install_decisions(scope)


def evaluate(script):
    """plan_search.search(evaluator=...) に渡す評価関数。"""
    import plan_search as ps
    ensure_installed()
    return ps.evaluate(script)
