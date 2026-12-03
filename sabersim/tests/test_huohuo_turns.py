"""フォフォの厄払い・必殺技バフ・昇格6のEPを固定するテスト。

原文（HoYoWiki 公式データ、強化版は英語版）と実機確認:
  厄払い　「This duration decreases by 1 turn at the start of Huohuo's every turn.」
          実機: フォフォ自身のターン開始時は、天賦の治癒の後に継続時間が減る
  必殺技　「increases their ATK by 40% for 2 turn(s)」（減る主体の指定なし → 受けた味方自身のターン）
  昇格6　「When her Talent is triggered to heal allies, Huohuo regenerates 1 Energy.」
          実機: 治癒1回ごとに+1、EP回復効率が乗る（満タンで回復量0の治癒も数える）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import math

from characters import huohuo, saber, tribbie
from characters import huohuo_kit as hk
from core.engine import BattleContext, Enemy, Party, tick_buffs
from core.entities import current_energy_regen
from core.stats import EnemyStats


def _setup():
    h = huohuo()
    a = saber()
    b = tribbie()
    enemy = Enemy(name="敵", spd=1, hp=1e9, max_hp=1e9,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("fire",)))
    ctx = BattleContext(Party([h, a, b]), [enemy], [])
    return h, a, b, ctx


def _buff(unit, name):
    return next((x for x in unit.buffs if x.name == name), None)


def _max_hp(unit):
    from core.engine import current_max_hp
    return current_max_hp(unit)


def test_exorcism_ticks_at_huohuo_turn_start_after_heal():
    h, a, b, ctx = _setup()
    units = ctx.all_units()
    hk._grant_exorcism(h, ctx, hk.EXORCISM_TURNS)   # E1 なので 3+1=4
    assert _buff(h, hk.EXORCISM_SOURCE).duration == 4
    assert _buff(a, hk.EXORCISM_SPD_SOURCE).duration == 4

    # 共通のターン開始・終了の減算では減らない
    tick_buffs(h, "turn_start", units)
    tick_buffs(h, "turn_end", units)
    # 味方のターン開始では減らない
    hk.huohuo_on_ally_turn_start(h, ctx, ally=a)
    assert _buff(h, hk.EXORCISM_SOURCE).duration == 4

    # フォフォのターン開始ごとに1減る
    for expected in (3, 2, 1):
        hk.huohuo_on_ally_turn_start(h, ctx, ally=h)
        assert _buff(h, hk.EXORCISM_SOURCE).duration == expected
        assert _buff(b, hk.EXORCISM_SPD_SOURCE).duration == expected

    # 最後の1ターンでも治癒（と昇格6のEP）が出てから切れる
    h.energy = 0
    hk.huohuo_on_ally_turn_start(h, ctx, ally=h)
    assert h.energy > 0
    assert _buff(h, hk.EXORCISM_SOURCE) is None
    assert _buff(a, hk.EXORCISM_SPD_SOURCE) is None


def test_ult_atk_buff_ticks_on_each_holders_turn():
    h, a, b, ctx = _setup()
    units = ctx.all_units()
    hk.huohuo_ultimate(h, ctx)
    assert _buff(a, hk.ULT_SOURCE).duration == 2
    assert _buff(h, hk.ULT_SOURCE) is None   # 自身は対象外

    # フォフォのターンでは減らない
    tick_buffs(h, "turn_end", units)
    assert _buff(a, hk.ULT_SOURCE).duration == 2

    # 受けた味方それぞれのターン終了時に減る
    tick_buffs(a, "turn_end", units)
    assert _buff(a, hk.ULT_SOURCE).duration == 1
    assert _buff(b, hk.ULT_SOURCE).duration == 2
    tick_buffs(a, "turn_end", units)
    assert _buff(a, hk.ULT_SOURCE) is None
    assert _buff(b, hk.ULT_SOURCE).duration == 2


def test_a6_energy_per_heal_with_energy_regen():
    h, a, b, ctx = _setup()
    hk._grant_exorcism(h, ctx, hk.EXORCISM_TURNS)
    er = current_energy_regen(h)

    # 必殺技を使った味方 a は満タン、b だけ負傷（50%超）: 治癒2回（a と最低HPの b）
    a.hp = _max_hp(a)
    b.hp = _max_hp(b) * 0.8
    h.energy = 0
    hk.huohuo_on_ally_ultimate(h, ctx, caster=a)
    assert math.isclose(h.energy, 2 * er)

    # b が50%以下: 治癒3回（a、最低HPの b、50%以下の b）
    b.hp = _max_hp(b) * 0.05
    h.energy = 0
    hk.huohuo_on_ally_ultimate(h, ctx, caster=a)
    assert math.isclose(h.energy, 3 * er)


def main():
    tests = [
        test_exorcism_ticks_at_huohuo_turn_start_after_heal,
        test_ult_atk_buff_ticks_on_each_holders_turn,
        test_a6_energy_per_heal_with_energy_regen,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
