"""宇宙生命科学研究院・海に沈んだルサカ・神業を探求する名匠4 のセット効果を検証する。"""

import math

from characters import huohuo, mortenax_blade, saber, tribbie
from characters.mortenax_blade_kit import _apply_shura
from core.engine import BattleContext, Buff, Enemy, Party, run_simulation
from core.entities import AttackResult
from core.stats import EnemyStats, Stats, effective_stats
from gear import (ARTISAN_4PC, HAWK_4PC, LUSHAKA, SCHOLAR_4PC, SPACE_LIFE_INSTITUTE,
                  SPRIGHTLY_VONWACQ)
from gear.relic_sets import institute_dmg_bonus


def _context(members, enemies=()):
    return BattleContext(Party(list(members)), list(enemies), [])


def _enemy(name="敵"):
    return Enemy(name=name, spd=100, hp=1e6, max_hp=1e6,
                 stats=EnemyStats(level=95, max_toughness=100))


def _named(unit, name):
    return [b for b in unit.buffs if b.name == name]


# ---- 宇宙生命科学研究院 ----

def test_institute_bonus_formula():
    assert institute_dmg_bonus(120) == 0.0
    assert institute_dmg_bonus(200) == 0.0
    assert math.isclose(institute_dmg_bonus(300), 0.20)
    assert math.isclose(institute_dmg_bonus(360), 0.32)
    assert math.isclose(institute_dmg_bonus(500), 0.32)   # 上限


def test_institute_on_saber_gives_32pct():
    character = saber(ornament=SPACE_LIFE_INSTITUTE)   # 最大EP360
    ctx = _context([character])
    before = effective_stats(character).dmg_pct
    SPACE_LIFE_INSTITUTE.hooks["on_battle_start"](character, ctx)
    assert math.isclose(effective_stats(character).dmg_pct - before, 0.32)


def test_institute_no_effect_below_threshold():
    character = huohuo(ornament=SPACE_LIFE_INSTITUTE)  # 最大EP140
    ctx = _context([character])
    SPACE_LIFE_INSTITUTE.hooks["on_battle_start"](character, ctx)
    assert not _named(character, "宇宙生命科学研究院")


# ---- 海に沈んだルサカ ----

def test_lushaka_buffs_first_slot_and_own_err():
    first = saber()
    wearer = huohuo(ornament=LUSHAKA)
    ctx = _context([first, wearer])
    LUSHAKA.hooks["on_battle_start"](wearer, ctx)
    buffs = _named(first, "海に沈んだルサカ")
    assert len(buffs) == 1 and math.isclose(buffs[0].stats.atk_pct, 0.12)
    assert not _named(wearer, "海に沈んだルサカ")
    assert math.isclose(effective_stats(wearer).energy_regen
                        - effective_stats(huohuo()).energy_regen, 0.05)


def test_lushaka_wearer_in_first_slot_does_nothing():
    wearer = huohuo(ornament=LUSHAKA)
    ctx = _context([wearer, saber()])
    LUSHAKA.hooks["on_battle_start"](wearer, ctx)
    assert all(not _named(m, "海に沈んだルサカ") for m in ctx.party.members)


def test_lushaka_two_wearers_do_not_stack():
    first = saber()
    a, b = huohuo(ornament=LUSHAKA), tribbie(ornament=LUSHAKA)
    ctx = _context([first, a, b])
    LUSHAKA.hooks["on_battle_start"](a, ctx)
    LUSHAKA.hooks["on_battle_start"](b, ctx)
    assert len(_named(first, "海に沈んだルサカ")) == 1


# ---- 神業を探求する名匠4 ----

def test_artisan_2pc_hp():
    base = effective_stats(mortenax_blade()).hp_pct
    assert math.isclose(effective_stats(mortenax_blade(relics=ARTISAN_4PC)).hp_pct - base, 0.12)


def test_artisan_kindling_on_def_down_and_rearm():
    wearer = mortenax_blade(relics=ARTISAN_4PC)
    ally = saber()
    e1, e2 = _enemy("敵1"), _enemy("敵2")
    ctx = _context([wearer, ally], [e1, e2])
    ARTISAN_4PC.hooks["on_battle_start"](wearer, ctx)

    _apply_shura(wearer, ctx, e1)
    for m in (wearer, ally):
        k = _named(m, "助燃")
        assert len(k) == 1 and math.isclose(k[0].stats.dmg_pct, 0.15) and k[0].duration == 2

    # 同じ攻撃の中での2体目には再発動しない（残りターンを減らしておいて確かめる）
    _named(ally, "助燃")[0].duration = 1
    _apply_shura(wearer, ctx, e2)
    assert _named(ally, "助燃")[0].duration == 1

    # 装備キャラの攻撃が終わると再発動できる
    ARTISAN_4PC.hooks["on_ally_attack"](wearer, ctx, attack=AttackResult(
        attacker=wearer, action="skill", targets=[e1], damages=[0.0]))
    _apply_shura(wearer, ctx, e2)
    assert _named(ally, "助燃")[0].duration == 2
    assert len(_named(ally, "助燃")) == 1   # 累積しない


def test_artisan_ignores_non_def_down_and_other_attackers():
    wearer = mortenax_blade(relics=ARTISAN_4PC)
    ally = saber()
    enemy = _enemy()
    ctx = _context([wearer, ally], [enemy])
    ARTISAN_4PC.hooks["on_battle_start"](wearer, ctx)
    ctx.refresh_buff(enemy, Buff(name="耐性ダウン", duration=2, owner=wearer,
                                 stats=Stats(res_all=-0.1)))
    assert not _named(ally, "助燃")
    # 他人が付けた防御力ダウンでは発動しない
    ctx.refresh_buff(enemy, Buff(name="他人の防御ダウン", duration=2, owner=ally,
                                 stats=Stats(def_pct=-0.2)))
    assert not _named(ally, "助燃")


def test_artisan_crit_dmg_only_vs_def_down():
    wearer = mortenax_blade(relics=ARTISAN_4PC)
    enemy = _enemy()
    ctx = _context([wearer], [enemy])
    assert ctx.crit_dmg_bonus_vs(wearer, enemy, None) == 0.0
    plain = ctx.compute_damage(wearer, enemy, 1000.0)
    enemy.buffs.append(Buff(name="防御ダウン", duration=2, stats=Stats(def_pct=-0.0)))
    assert ctx.crit_dmg_bonus_vs(wearer, enemy, None) == 0.0   # 0%は防御力ダウンではない
    enemy.buffs = [Buff(name="防御ダウン", duration=2, stats=Stats(def_pct=-0.3))]
    assert math.isclose(ctx.crit_dmg_bonus_vs(wearer, enemy, None), 0.28)
    # 装備していないキャラには乗らない
    other = mortenax_blade()
    assert ctx.crit_dmg_bonus_vs(other, enemy, None) == 0.0
    assert ctx.compute_damage(wearer, enemy, 1000.0) > plain


def test_artisan_kindling_appears_in_full_battle():
    party = Party([saber(relics=HAWK_4PC, ornament=SPACE_LIFE_INSTITUTE),
                   mortenax_blade(relics=ARTISAN_4PC, ornament=SPRIGHTLY_VONWACQ),
                   tribbie(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ),
                   huohuo(relics=HAWK_4PC, ornament=LUSHAKA)])
    enemies = [Enemy(name=f"敵{i}", spd=158, hp=1e8, max_hp=1e8, flat_damage=400,
                     stats=EnemyStats(level=95, max_toughness=300,
                                      weaknesses=("wind", "fire")))
               for i in range(3)]
    seen = {"kindling": False}
    original = BattleContext.refresh_buff

    def spy(self, target, buff):
        if buff.name == "助燃":
            seen["kindling"] = True
        return original(self, target, buff)

    BattleContext.refresh_buff = spy
    try:
        run_simulation(party, enemies, max_time=300)
    finally:
        BattleContext.refresh_buff = original
    assert seen["kindling"]
    assert _named(party.members[0], "宇宙生命科学研究院")
    assert _named(party.members[0], "海に沈んだルサカ")


def test_scholar_battle_start_runs():
    character = saber(relics=SCHOLAR_4PC)
    ctx = _context([character])
    SCHOLAR_4PC.hooks["on_battle_start"](character, ctx)
    assert math.isclose(effective_stats(character).dmg_skill
                        - effective_stats(saber()).dmg_skill, 0.20)
