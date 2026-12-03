"""ギルガメッシュの連携追加攻撃と必殺技強化を戦闘全体で検証する。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from characters.gilgamesh_kit import JOINT_FOLLOW_UP
from characters.saber_kit import GILGAMESH_ULT_X2
from core.damage import ULTIMATE
from core.engine import BattleContext, has_buff, run_simulation
from core.rng import SimSettings
from regression import CASES, build_enemies


def test_joint_follow_up_empowers_only_next_saber_ultimate_in_battle(monkeypatch):
    case = CASES["ギル・長期戦"]
    party = case["party"]()
    _, saber, gilgamesh = party.members
    base_hits = []
    base_ultimates = []
    compute_damage = BattleContext.compute_damage
    resolve_ultimate = saber.kit["ultimate"]

    # 敵の状態が変わるため、各必殺技をその発動時点の倍率適用前ダメージと比べる。
    def observe_damage(ctx, attacker, target, base, types=None, element=None):
        amount = compute_damage(ctx, attacker, target, base, types=types, element=element)
        if attacker is saber and ULTIMATE in (types or ()):
            base_hits.append(amount)
        return amount

    def observe_ultimate(actor, ctx):
        first_hit = len(base_hits)
        targets, damages = resolve_ultimate(actor, ctx)
        hits = base_hits[first_hit:]
        assert hits
        base_ultimates.append(sum(hits))
        assert not has_buff(actor, GILGAMESH_ULT_X2)
        return targets, damages

    monkeypatch.setattr(BattleContext, "compute_damage", observe_damage)
    monkeypatch.setitem(saber.kit, "ultimate", observe_ultimate)
    result = run_simulation(
        party, build_enemies(case["hp"], case["waves"]), max_time=case["max_time"],
        settings=SimSettings(crit_mode=case["crit"]),
    )
    assert result.outcome == "defeat"
    assert all(not member.alive for member in party.members)

    ultimate_rows = []
    multipliers = []
    next_multiplier = 1.0
    for row in result.rows:
        action = row["actor"], row["action"]
        if action == (gilgamesh.name, JOINT_FOLLOW_UP):
            next_multiplier = 2.0
        elif action == (saber.name, "ultimate"):
            ultimate_rows.append(row)
            multipliers.append(next_multiplier)
            next_multiplier = 1.0

    # 連携後の強化必殺技に続き、新たな連携を挟まず通常倍率の必殺技が出る。
    assert (2.0, 1.0) in zip(multipliers, multipliers[1:])
    for row, multiplier, base_damage in zip(ultimate_rows, multipliers, base_ultimates, strict=True):
        logged_damage = sum(float(amount) for amount in row["damage"].split(","))
        # 全体ヒットと対象ごとの最終ログで、それぞれ小数第1位に丸められる。
        assert logged_damage == pytest.approx(multiplier * base_damage, rel=0.0, abs=0.31)
