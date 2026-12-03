"""報われぬ戴冠の発動タイミングを固定するテスト。

効果文は「必殺技を発動する時」なので、攻撃力アップはトリガーになった
必殺技自体のダメージにも乗る。EP回復は必殺技のEP消費の後に入る。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from characters import saber
from core.engine import BattleContext, Enemy, Party
from core.stats import EnemyStats

_NAME = "報われぬ戴冠"


def _fire_saber_ult(buff_name=_NAME):
    s = saber()
    enemy = Enemy(name="敵", spd=1, hp=1e12, max_hp=1e12,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("wind",)))
    ctx = BattleContext(Party([s]), [enemy], [])
    s.energy = s.max_energy

    seen = []
    original = ctx.compute_damage

    def spy(attacker, *args, **kwargs):
        if attacker is s:
            seen.append(any(b.name == buff_name for b in s.buffs))
        return original(attacker, *args, **kwargs)

    ctx.compute_damage = spy
    ctx._fire_ultimate(s)
    return s, seen


def test_coronation_buff_applies_to_triggering_ultimate():
    s, seen = _fire_saber_ult()
    assert seen, "必殺技のダメージ計算が呼ばれていない"
    assert all(seen), "報われぬ戴冠の攻撃力アップがトリガーの必殺技に乗っていない"
    buffs = [b for b in s.buffs if b.name == _NAME]
    assert len(buffs) == 1 and abs(buffs[0].stats.atk_pct - 0.80) < 1e-9


def test_coronation_ep_recovery_survives_ult_cost():
    s, _ = _fire_saber_ult()
    # 必殺技のEP消費で0になった後に、最大EPの10%以上が戻っている
    assert s.energy + s.custom_state.get("overflow_energy", 0.0) >= s.max_energy * 0.10 - 1e-9


def test_saber_talent_applies_to_own_triggering_ultimate():
    """天賦「竜の炉心」も「任意の味方が必殺技を発動する時」なので、自身の必殺技に乗る。"""
    s, seen = _fire_saber_ult("Dragon Reactor Core")
    assert seen and all(seen), "竜の炉心の与ダメージアップが自身の必殺技に乗っていない"


def test_huohuo_talent_heal_happens_before_ally_ultimate_damage():
    """フォフォの天賦の治癒も "when an ally uses their Ultimate" なのでダメージ前。"""
    from characters import huohuo
    from characters.huohuo_kit import _grant_exorcism

    s = saber()
    h = huohuo()
    enemy = Enemy(name="敵", spd=1, hp=1e12, max_hp=1e12,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("wind",)))
    ctx = BattleContext(Party([s, h]), [enemy], [])
    _grant_exorcism(h, ctx, 2)
    s.energy = s.max_energy

    events = []
    orig_heal, orig_dmg = ctx.heal, ctx.compute_damage
    ctx.heal = lambda *a, **k: (events.append("heal"), orig_heal(*a, **k))[1]
    ctx.compute_damage = lambda *a, **k: (events.append("dmg"), orig_dmg(*a, **k))[1]
    ctx._fire_ultimate(s)

    assert "heal" in events and "dmg" in events
    assert events.index("heal") < events.index("dmg"), "厄払いの治癒が必殺技のダメージより後になっている"


if __name__ == "__main__":
    test_huohuo_talent_heal_happens_before_ally_ultimate_damage()
    test_saber_talent_applies_to_own_triggering_ultimate()
    test_coronation_buff_applies_to_triggering_ultimate()
    test_coronation_ep_recovery_survives_ult_cost()
    print("  ✓ 報われぬ戴冠のバフがトリガーの必殺技に乗る")
