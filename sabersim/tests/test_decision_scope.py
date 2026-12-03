"""
決定点の範囲（core/decisions.DecisionScope）のテスト。

  - 既定の範囲では、従来と同じ決定点だけが出る（対象選択は決定点にならない）
  - 対象選択を探索に開くと決定点が増え、台本で対象を指定するとその対象に効く
  - 固定にした種類は決定点として数えない
  - 閉包（スコアB）でも同じ範囲で再生できる
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from characters.plan_options import action_options
from core.decisions import (ACTION, ALLY_TARGET, ATTACK_TARGET, DEFAULT_SCOPE,
                            ENEMY_TARGET, ULTIMATE_ORDER, DecisionScope)
from core.policies import IllegalPlanChoice, Plan
from core.rng import CRIT_EXPECTED, SimSettings
from core.simulation import run_simulation
from regression import build_enemies, build_party

SETTINGS = SimSettings(crit_mode=CRIT_EXPECTED)


def run(script=(), scope=None, enemies=None):
    party = build_party()
    plan = Plan(script, options_fn=action_options, scope=scope)
    plan.attach(party)
    result = run_simulation(party, enemies or build_enemies(), max_time=300,
                            settings=SETTINGS)
    return plan, result


def kinds(plan):
    return {d.kind for d in plan.trace}


def rows_of(result, actor, action):
    return [r for r in result.rows if r.get("actor") == actor and r.get("action") == action]


# ---- 範囲の表現 ----

def test_default_scope_matches_previous_search_space():
    assert DEFAULT_SCOPE.searchable(ACTION, "Saber")
    assert DEFAULT_SCOPE.searchable(ULTIMATE_ORDER, "party")
    for kind in (ALLY_TARGET, ATTACK_TARGET, ENEMY_TARGET):
        assert not DEFAULT_SCOPE.searchable(kind, "Huohuo")


def test_from_dict_drops_defaults_and_roundtrips():
    same = DecisionScope.from_dict({"ultimate_order": True, "enemy_target": "rng",
                                    "characters": {"Saber": {"action": True,
                                                             "ally_target": False}}})
    assert same == DEFAULT_SCOPE
    scope = DecisionScope.from_dict({"enemy_target": "search",
                                     "characters": {"Huohuo": {"ally_target": True},
                                                    "Saber": {"action": False}}})
    assert scope.searchable(ENEMY_TARGET, "W1E1")
    assert scope.searchable(ALLY_TARGET, "Huohuo")
    assert not scope.searchable(ALLY_TARGET, "Tribbie")
    assert not scope.searchable(ACTION, "Saber")
    assert DecisionScope.from_dict(scope.to_dict()) == scope


def test_unknown_character_kind_is_rejected():
    with pytest.raises(ValueError):
        DecisionScope.from_dict({"characters": {"Saber": {"ultimate_order": True}}})


# ---- 既定の範囲 ----

def test_default_scope_has_only_action_and_ultimate_decisions():
    plan, result = run()
    assert kinds(plan) <= {ACTION, ULTIMATE_ORDER}
    plan2, result2 = run(scope=DEFAULT_SCOPE)
    assert [d.chosen for d in plan.trace] == [d.chosen for d in plan2.trace]
    assert result.rows == result2.rows


def test_opening_targets_with_kit_default_keeps_the_battle():
    """対象を探索に開いても、台本を使い切った先（キット既定）は同じ戦闘になる。"""
    _, base = run()
    scope = DecisionScope.from_dict({"enemy_target": "search",
                                     "characters": {"Huohuo": {"ally_target": True},
                                                    "Tribbie": {"attack_target": True},
                                                    "Saber": {"attack_target": True}}})
    plan, result = run(scope=scope)
    assert {ALLY_TARGET, ATTACK_TARGET, ENEMY_TARGET} <= kinds(plan)
    assert result.elapsed_av == base.elapsed_av
    assert result.rows == base.rows


# ---- 対象選択が効くこと ----

def _script_until(plan, index, choice):
    """plan の決定点 index までをそのまま写し、index だけ choice に差し替える。"""
    return tuple(d.chosen for d in plan.trace[:index]) + (choice,)


def test_huohuo_skill_target_can_be_chosen():
    scope = DecisionScope.from_dict({"characters": {"Huohuo": {"ally_target": True}}})
    plan, _ = run(scope=scope)
    first = next(d for d in plan.trace if d.kind == ALLY_TARGET)
    assert first.actor == "Huohuo"
    assert first.options[0] == first.chosen          # 先頭がキット既定
    assert set(first.options) == {"Tribbie", "Saber", "Huohuo"}
    other = next(o for o in first.options if o != first.chosen)
    plan2, _ = run(_script_until(plan, first.index, other), scope=scope)
    assert plan2.trace[first.index].chosen == other


def test_attack_target_changes_who_is_hit():
    scope = DecisionScope.from_dict({"characters": {"Tribbie": {"attack_target": True}}})
    plan, result = run(scope=scope)
    first = next(d for d in plan.trace if d.kind == ATTACK_TARGET)
    assert first.options == ("W1E2", "W1E1", "W1E3")   # 先頭が既定（3体の中央）
    plan2, result2 = run(_script_until(plan, first.index, "W1E3"), scope=scope)
    hits = rows_of(result2, "Tribbie", "basic")[0]["target"].split(",")
    # 拡散: 主対象 W1E3 と、生存者の並びで隣の W1E2
    assert hits == ["W1E3", "W1E2"]
    assert rows_of(result, "Tribbie", "basic")[0]["target"].split(",") == ["W1E2", "W1E1", "W1E3"]


def test_enemy_target_can_be_chosen():
    scope = DecisionScope.from_dict({"enemy_target": "search"})
    plan, _ = run(scope=scope)
    first = next(d for d in plan.trace if d.kind == ENEMY_TARGET)
    assert first.actor.startswith("W1E")
    other = next(o for o in first.options if o != first.chosen)
    plan2, result2 = run(_script_until(plan, first.index, other), scope=scope)
    attack = [r for r in result2.rows if r.get("action") == "enemy_attack"][0]
    assert attack["target"] == other


def test_illegal_target_is_rejected():
    scope = DecisionScope.from_dict({"enemy_target": "search"})
    plan, _ = run(scope=scope)
    first = next(d for d in plan.trace if d.kind == ENEMY_TARGET)
    with pytest.raises(IllegalPlanChoice):
        run(_script_until(plan, first.index, "W1E1"), scope=scope)


# ---- 固定 ----

def test_fixed_kinds_are_not_decisions():
    scope = DecisionScope.from_dict({"ultimate_order": False,
                                     "characters": {"Saber": {"action": False}}})
    plan, result = run(scope=scope)
    _, base = run()
    assert ULTIMATE_ORDER not in kinds(plan)
    assert not any(d.actor == "Saber" for d in plan.trace)
    # 固定はキット既定で答えるので、何も指定しない戦闘と同じになる
    assert result.rows == base.rows


# ---- 探索（スコアA / B） ----

def _search(score):
    import plan_search as ps
    ps.install_party(None)
    ps.install_scenario(1_500_000)
    ps.install_score(score)
    ps.install_decisions({"characters": {"Huohuo": {"ally_target": True},
                                         "Tribbie": {"attack_target": True}}})
    try:
        best, root, _inc, _st = ps.search(width=3, max_battles=400, verbose=False,
                                          workers=1)
        replay = ps.evaluate(best.full_script, burst=False)
    finally:
        ps.install_decisions(None)
        ps.install_score("av")
        ps.install_scenario()
    return best, root, replay


@pytest.mark.parametrize("score", ["av", "burst"])
def test_search_with_targets_replays(score):
    best, root, replay = _search(score)
    assert best.outcome == "victory"
    assert best.elapsed_av <= root.elapsed_av
    assert replay.outcome == "victory" and replay.elapsed_av == best.elapsed_av


def test_saber_skill_blast_primary_can_be_chosen():
    """セイバーの戦闘スキル（拡散）。既定の主対象は先頭3体の中央、選べば両隣が付く。"""
    scope = DecisionScope.from_dict({"characters": {"Saber": {"attack_target": True}}})
    plan, result = run(scope=scope)
    idx = next(i for i, d in enumerate(plan.trace)
               if d.kind == ATTACK_TARGET and d.actor == "Saber"
               and plan.trace[i - 1].chosen == "skill")
    d = plan.trace[idx]
    assert d.chosen == "W1E2" and set(d.options) == {"W1E1", "W1E2", "W1E3"}
    assert rows_of(result, "Saber", "skill")[0]["target"].split(",") == ["W1E2", "W1E1", "W1E3"]
    _, edge = run(_script_until(plan, idx, "W1E1"), scope=scope)
    assert rows_of(edge, "Saber", "skill")[0]["target"].split(",") == ["W1E1", "W1E2"]


def test_attack_target_is_switched_per_action():
    """どの敵を選ぶかは行動ごとに切り替える（スキルの対象だけ探索、通常は固定など）。"""
    scope = DecisionScope.from_dict({"characters": {"Saber": {"attack_target.skill": True}}})
    assert scope.searchable(ATTACK_TARGET, "Saber", "skill")
    assert not scope.searchable(ATTACK_TARGET, "Saber", "basic")
    # 行動を付けない古い書き方は全ての攻撃に効き、行動ごとの指定がそれより優先する
    mixed = DecisionScope.from_dict({"characters": {"Saber": {"attack_target": True,
                                                              "attack_target.basic": False}}})
    assert mixed.searchable(ATTACK_TARGET, "Saber", "skill")
    assert not mixed.searchable(ATTACK_TARGET, "Saber", "basic")
    plan, _ = run(scope=scope)
    for i, d in enumerate(plan.trace):
        if d.kind == ATTACK_TARGET:
            assert plan.trace[i - 1].chosen == "skill"
    with pytest.raises(ValueError):
        DecisionScope.from_dict({"characters": {"Saber": {"action.skill": True}}})
