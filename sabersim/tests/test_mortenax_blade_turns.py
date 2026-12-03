"""千冶・刃の修羅の炎の継続ターンを固定するテスト。

原文（HoYoWiki 公式データ、エントリ5217）:
  「「修羅の炎」状態の敵は防御力-20%、受けるダメージ+30%、2ターン継続。」
  減る主体の指定がないため、付いた敵それぞれのターン終了時に減る（ユーザー確認済み）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from characters import mortenax_blade
from characters import mortenax_blade_kit as mk
from core.engine import BattleContext, Enemy, Party, tick_buffs
from core.stats import EnemyStats


def _enemy(name):
    return Enemy(name=name, spd=90, hp=1e9, max_hp=1e9,
                 stats=EnemyStats(level=95, max_toughness=300, weaknesses=("fire",)))


def _duration(unit, name):
    buff = next((b for b in unit.buffs if b.name == name), None)
    return None if buff is None else buff.duration


def test_shura_ticks_on_each_enemys_turn_end():
    blade = mortenax_blade()
    e1, e2 = _enemy("敵1"), _enemy("敵2")
    ctx = BattleContext(Party([blade]), [e1, e2], [])
    units = ctx.all_units()
    mk._apply_shura(blade, ctx, e1)
    mk._apply_shura(blade, ctx, e2)
    assert _duration(e1, mk.SHURA_SOURCE) == 2

    # 刃のターンでは減らない
    tick_buffs(blade, "turn_start", units)
    tick_buffs(blade, "turn_end", units)
    assert _duration(e1, mk.SHURA_SOURCE) == 2

    # 敵のターン開始では減らず、ターン終了時に減る。他の敵の分は減らない
    tick_buffs(e1, "turn_start", units)
    assert _duration(e1, mk.SHURA_SOURCE) == 2
    tick_buffs(e1, "turn_end", units)
    assert _duration(e1, mk.SHURA_SOURCE) == 1
    assert _duration(e2, mk.SHURA_SOURCE) == 2
    tick_buffs(e1, "turn_end", units)
    assert _duration(e1, mk.SHURA_SOURCE) is None
    assert _duration(e2, mk.SHURA_SOURCE) == 2


def main():
    tests = [test_shura_ticks_on_each_enemys_turn_end]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
