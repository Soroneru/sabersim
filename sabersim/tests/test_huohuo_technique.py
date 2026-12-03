"""フォフォの秘技（敵それぞれの攻撃力-25%、2ターン）を検証する。"""

import math

from characters import huohuo, saber
from characters.huohuo_kit import TECHNIQUE_SOURCE, huohuo_on_technique
from core.engine import BattleContext, Enemy, Party, run_simulation
from core.stats import EnemyStats, enemy_modifiers


def _enemies(n=2, flat=1000.0):
    return [Enemy(name=f"敵{i}", spd=200, hp=1e9, max_hp=1e9, flat_damage=flat,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("fire",)))
            for i in range(n)]


def test_technique_debuffs_every_enemy():
    caster = huohuo()
    enemies = _enemies(3)
    ctx = BattleContext(Party([caster]), enemies, [])
    huohuo_on_technique(caster, ctx)
    for e in enemies:
        buffs = [b for b in e.buffs if b.name == TECHNIQUE_SOURCE]
        assert len(buffs) == 1 and buffs[0].duration == 2
        assert math.isclose(enemy_modifiers(e).atk_pct, -0.25)


def test_technique_reduces_enemy_damage_for_two_enemy_turns():
    def damage_taken(use_technique):
        party = Party([saber(), huohuo(use_technique=use_technique)])
        result = run_simulation(party, _enemies(1, flat=1000.0), max_time=200)
        return [float(r["damage"]) for r in result.rows if r["action"] == "enemy_attack"]

    with_t, without = damage_taken(True), damage_taken(False)
    assert without and all(math.isclose(d, without[0]) for d in without)
    assert math.isclose(with_t[0], without[0] * 0.75)
    assert math.isclose(with_t[1], without[1] * 0.75)
    assert math.isclose(with_t[2], without[2])   # 2ターンで切れる
