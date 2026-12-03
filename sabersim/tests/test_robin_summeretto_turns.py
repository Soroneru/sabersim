"""ロビンと夏空フライトのターン、バフ、星魂の発動順を検証する。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from characters import gilgamesh, huohuo, placeholder_ally, robin_summeretto, saber, tribbie
from characters import gilgamesh_kit as gk, robin_summeretto_kit as rk, tribbie_kit as tk
from characters.saber_kit import MULT_BASIC
from core.damage import BASIC, FOLLOW_UP, MEMOSPRITE_SKILL, TRUE
from core.decisions import DecisionScope
from core.engine import (AP_THRESHOLD, Buff, BattleContext, Enemy, Memosprite, Party, TurnKind,
                         buff_stacks, current_max_hp, current_spd, fire_hooks, grant_energy,
                         has_buff)
from core.policies import Plan
from core.simulation import perform_turn, pick_actor
from core.stats import EnemyStats, Stats, effective_stats, enemy_modifiers, final_atk, sum_buffs
from gear import NO_LIGHT_CONE


def _context(*members, shared_sp=3, enemies=1):
    targets = [Enemy(name=f"敵{i}", spd=1, hp=1e6, max_hp=1e6,
                     stats=EnemyStats(max_toughness=1000, weaknesses=("wind",)))
               for i in range(enemies)]
    return BattleContext(Party(list(members), shared_sp=shared_sp), targets, [])


def _turn(ctx, actor):
    perform_turn(actor, ctx.party, ctx, ctx.current_time)


def _summon(ctx, robin):
    _turn(ctx, robin)
    return ctx.memosprites[0]


def _attacks(ctx, ally, count, action="basic"):
    ctx.begin_turn(TurnKind.ALLY, ally)
    for _ in range(count):
        ctx.notify_before_attack(ally, action)
    ctx.end_turn()


def test_skill_summons_one_memosprite_and_snapshots_hp_and_speed():
    robin = robin_summeretto(use_technique=False)
    ctx = _context(robin)
    sprite = _summon(ctx, robin)

    assert isinstance(sprite, Memosprite)
    assert sprite.summoner is robin and ctx.party.members == [robin]
    assert not sprite.takes_turns and not hasattr(sprite, "energy")
    assert robin.energy == 30 + 20
    assert ctx.party.shared_sp == 2
    assert enemy_modifiers(ctx.enemies[0]).dmg_taken_pct == pytest.approx(0.08)
    assert current_max_hp(sprite) == pytest.approx(current_max_hp(robin) * 0.70)
    assert current_spd(sprite) == pytest.approx(current_spd(robin) * 1.80)
    hp, spd = current_max_hp(sprite), current_spd(sprite)

    ctx.refresh_buff(robin, Buff("summoner", 2, stats=Stats(hp_pct=0.2, spd_pct=0.3,
                                                         dmg_pct=0.4, atk_flat=150)))
    ctx.refresh_buff(sprite, Buff("sprite", 2, stats=Stats(crit_dmg=0.5, atk_flat=20)))

    assert (current_max_hp(sprite), current_spd(sprite)) == pytest.approx((hp, spd))
    assert final_atk(sprite) == final_atk(robin) + 20
    assert effective_stats(sprite).dmg_pct == pytest.approx(0.4)
    assert effective_stats(sprite).crit_rate == pytest.approx(0.617)
    assert effective_stats(sprite).crit_dmg == pytest.approx(1.0)
    grant_energy(sprite, 100, ctx)
    assert not hasattr(sprite, "energy")


@pytest.mark.parametrize(("eidolon", "ratio", "mood"), [(0, 0.70, 7), (3, 0.75, 9)])
def test_skill_recast_heals_existing_flight_and_adds_mood(eidolon, ratio, mood):
    robin = robin_summeretto(eidolon=eidolon, use_technique=False)
    robin.action_policy = lambda *_: "skill"
    ctx = _context(robin)
    sprite = _summon(ctx, robin)
    max_hp = current_max_hp(sprite)
    sprite.hp = max_hp * 0.20
    ctx.apply_buff(sprite, Buff("治癒量低下", 2, stats=Stats(healing_taken=-0.50)))

    _turn(ctx, robin)

    assert ctx.memosprites == [sprite]
    assert sprite.hp == pytest.approx(max_hp * ratio)
    assert buff_stacks(robin, rk.MOOD) == mood
    assert robin.energy == 50 + 30 + 3  # ロビンからフライトへの治癒でもグルーヴが発動する


def test_technique_advances_robin_and_grants_two_turn_damage_buff():
    robin = robin_summeretto()
    ally = placeholder_ally("味方")
    ctx = _context(robin, ally)
    ctx.begin_turn(TurnKind.SYSTEM, "battle_start")
    fire_hooks(robin, "on_technique", ctx)
    ctx.end_turn()

    assert robin.action_point == AP_THRESHOLD * 0.20
    assert buff_stacks(robin, rk.MOOD) == 6
    assert effective_stats(robin).dmg_pct == effective_stats(ally).dmg_pct == pytest.approx(0.30)
    _turn(ctx, ally)
    assert has_buff(ally, rk.TECHNIQUE)
    _turn(ctx, ally)
    assert not has_buff(ally, rk.TECHNIQUE) and has_buff(robin, rk.TECHNIQUE)


def test_mood_thresholds_and_fever_action_order():
    robin = robin_summeretto(use_technique=False)
    ally = placeholder_ally("味方", spd=1)
    ctx = _context(robin, ally)
    sprite = _summon(ctx, robin)
    ctx.apply_buff(robin, Buff("行動制限", 5, action_restriction=True))
    ctx.apply_buff(sprite, Buff("行動制限", 5, action_restriction=True))
    robin.action_point = 2000

    _attacks(ctx, ally, 6)
    assert ctx.memosprites == [sprite] and not sprite.takes_turns
    assert sprite.custom_state[rk.MEMBER_COUNT] == 2
    assert enemy_modifiers(ctx.enemies[0]).dmg_taken_pct == pytest.approx(0.12)

    _attacks(ctx, ally, 6)
    assert ctx.memosprites == [sprite] and sprite.takes_turns
    assert sprite.custom_state[rk.MEMBER_COUNT] == 3
    assert not has_buff(sprite, "行動制限") and not has_buff(robin, "行動制限")
    assert enemy_modifiers(ctx.enemies[0]).dmg_taken_pct == pytest.approx(0.16)
    assert robin.energy == 50
    assert has_buff(robin, rk.FEVER) and not robin.takes_turns
    for unit in ctx.allies:
        assert effective_stats(unit).def_ignore == pytest.approx(0.15 + 12 * 0.005)
    assert effective_stats(sprite).dmg_pct == pytest.approx(0.60 + 12 * 0.02)

    countdown = ctx.find_countdown(rk.COUNTDOWN_NAME)
    assert current_spd(countdown) == 140
    actor, av = pick_actor(ctx, ctx.party, 0, 500)
    assert actor is sprite
    _turn(ctx, actor)
    actor, _ = pick_actor(ctx, ctx.party, av, 500)
    assert actor is countdown
    assert robin.action_point == 2000
    assert ctx.rows[-1]["action"] == "memosprite_skill"
    assert ctx.rows[-1]["energy_after"] == ""
    assert ctx.rows[-1]["sp_delta"] == 0
    assert ctx.rows[-1]["toughness_dealt"] == 10


def test_joining_members_log_one_extra_turn_each_without_running_turn_effects():
    robin = robin_summeretto(use_technique=False)
    healer = huohuo(use_technique=False)
    king = gilgamesh(use_technique=False)
    ctx = _context(robin, healer, king)
    sprite = _summon(ctx, robin)
    fire_hooks(healer, "on_battle_start", ctx)
    enemy = ctx.enemies[0]
    units = ctx.all_units()
    for unit in units:
        unit.action_point = 1000
        ctx.apply_buff(unit, Buff("ターン開始", 3, tick_timing="turn_start"))
        ctx.apply_buff(unit, Buff("ターン終了", 4))
    robin.hp *= 0.40  # 厄払いが発動すればHPが変わる
    sprite.hp *= 0.40

    def snapshot():
        return (
            tuple((u.action_point, u.hp, getattr(u, "energy", None)) for u in units),
            tuple(tuple(b.duration for b in u.buffs if b.name in ("ターン開始", "ターン終了"))
                  for u in units),
            ctx.party.shared_sp, enemy.toughness, buff_stacks(king, gk.INTEREST),
        )

    assert [row["action"] for row in ctx.rows] == ["skill"]
    ctx.begin_turn(TurnKind.ALLY, king)
    turn = ctx.turn_state
    for members, mood in ((2, 6), (3, 12)):
        for _ in range(5):
            ctx.notify_before_attack(king, "basic")
        before = snapshot()
        row_count = len(ctx.rows)

        ctx.notify_before_attack(king, "basic")

        assert sprite.custom_state[rk.MEMBER_COUNT] == members
        assert buff_stacks(robin, rk.MOOD) == mood
        assert snapshot() == before
        assert ctx.turn_state is turn
        (row,) = ctx.rows[row_count:]
        assert row["actor"] == robin.name
        assert row["action"] == row["turn_kind"] == "extra_turn"
        assert row["turn_id"] == turn.turn_id and row["depth"] == 0
        assert row["damage"] == row["extra_damage"] == row["toughness_dealt"] == ""
        assert row["sp_delta"] == 0
    ctx.end_turn()
    assert has_buff(robin, rk.FEVER)


def test_summoning_at_twelve_mood_logs_both_member_joins():
    robin = robin_summeretto(use_technique=False)
    ctx = _context(robin)
    _attacks(ctx, robin, 12)

    sprite = _summon(ctx, robin)

    assert sprite.custom_state[rk.MEMBER_COUNT] == 3 and has_buff(robin, rk.FEVER)
    assert [row["action"] for row in ctx.rows] == ["skill", "extra_turn", "extra_turn"]
    assert {row["actor"] for row in ctx.rows[1:]} == {robin.name}


@pytest.mark.parametrize("energy_regen_bonus", [0.0, 0.194])
def test_first_skill_energy_includes_summon_bonus_with_efficiency(energy_regen_bonus):
    robin = robin_summeretto(use_technique=False, substats=Stats(energy_regen=energy_regen_bonus))
    ctx = _context(robin)
    _summon(ctx, robin)

    assert robin.energy == pytest.approx((30 + 20) * (1 + energy_regen_bonus))


@pytest.mark.parametrize("energy_regen_bonus", [0.0, 0.25])
def test_flight_skill_grants_energy_with_robins_recovery_efficiency(energy_regen_bonus):
    robin = robin_summeretto(use_technique=False, substats=Stats(energy_regen=energy_regen_bonus))
    ctx = _context(robin, enemies=3)
    sprite = _summon(ctx, robin)
    _attacks(ctx, robin, 12)
    before = robin.energy
    sp = ctx.party.shared_sp

    _turn(ctx, sprite)

    assert robin.energy - before == pytest.approx(20 * (1 + energy_regen_bonus))
    assert not hasattr(sprite, "energy")
    assert ctx.party.shared_sp == sp


@pytest.mark.parametrize("starting_ap", [-1000, 2000, AP_THRESHOLD])
@pytest.mark.parametrize("speed_bonus", [0, 40])
def test_countdown_consumes_half_with_minimum_and_returns_robin_to_action_order(
        starting_ap, speed_bonus):
    robin = robin_summeretto(use_technique=False)
    ctx = _context(robin)
    sprite = _summon(ctx, robin)
    initial_speed = current_spd(robin)
    robin.action_point = starting_ap
    ctx.mark_ready(robin, 0.0)
    _attacks(ctx, robin, 27)
    if speed_bonus:
        ctx.apply_buff(robin, Buff("速度", 2, stats=Stats(spd_flat=speed_bonus)))

    for expected in (14, 2, 0):
        _turn(ctx, ctx.find_countdown(rk.COUNTDOWN_NAME))
        assert buff_stacks(robin, rk.MOOD) == expected
        if expected:
            assert has_buff(robin, rk.FEVER)
            assert effective_stats(sprite).def_ignore == pytest.approx(0.15 + expected * 0.005)

    assert sprite not in ctx.allies and not sprite.alive
    assert not has_buff(robin, rk.FEVER) and not has_buff(robin, rk.ZONE)
    assert not has_buff(ctx.enemies[0], rk.VULN)
    assert not ctx.countdowns
    assert robin.takes_turns and robin.ready_mark is None
    speed = current_spd(robin)
    assert speed == pytest.approx(initial_speed + speed_bonus)
    remaining_av = 0.5 * 10000 / speed
    assert (AP_THRESHOLD - robin.action_point) / speed == pytest.approx(remaining_av)
    resumed_at = ctx.current_time
    actor, elapsed = pick_actor(ctx, ctx.party, resumed_at, 500)
    assert actor is robin and elapsed - resumed_at == pytest.approx(remaining_av)


@pytest.mark.parametrize("mood", [0, 12])
def test_enemy_can_attack_flight_and_knock_it_out(mood):
    robin = robin_summeretto(use_technique=False)
    ctx = _context(robin)
    sprite = _summon(ctx, robin)
    robin.action_point = 2000
    _attacks(ctx, robin, mood)
    target = ctx.enemies[0]
    target.flat_damage = sprite.hp
    plan = Plan((sprite.name,), scope=DecisionScope(enemy_target=True)).attach(ctx.party)

    _turn(ctx, target)

    assert plan.trace[-1].chosen == sprite.name
    assert ctx.rows[-1]["target"] == sprite.name
    assert sprite.hp == 0 and not sprite.alive and sprite not in ctx.allies
    assert robin.takes_turns and not has_buff(robin, rk.FEVER)
    assert robin.action_point == 2000 + 0.50 * AP_THRESHOLD
    assert buff_stacks(robin, rk.MOOD) == 0
    assert not ctx.countdowns


def test_multi_target_attack_and_follow_up_each_grant_mood_once():
    robin = robin_summeretto(use_technique=False)
    ally = saber(use_technique=False, light_cone=NO_LIGHT_CONE)
    ally.action_policy = lambda *_: "skill"
    ctx = _context(robin, ally, enemies=3)
    _turn(ctx, ally)
    assert len(ctx.rows[-1]["damage"].split(",")) == 3
    assert buff_stacks(robin, rk.MOOD) == 1

    rk.robin_summeretto_ultimate(robin, ctx)
    _turn(ctx, ally)
    assert buff_stacks(robin, rk.MOOD) == 4

    def follow_up(sprite, ctx):
        target = ctx.enemies[0]
        ctx.deal_damage(target, 10, types={FOLLOW_UP}, attacker=sprite)
        return [target], [10]

    sprite = ctx.summon_memosprite(ally, "精霊", max_hp=100, spd=100)
    ctx.battle_started = True
    ctx.begin_turn(TurnKind.ALLY, robin)
    ctx.follow_up_attack(sprite, follow_up, energy_gain=10)
    ctx.resolve_reactions(allow_ultimates=False)
    ctx.end_turn()
    assert buff_stacks(robin, rk.MOOD) == 7
    assert ctx.rows[-1]["energy_after"] == ""


def test_first_heal_and_shield_are_tracked_separately_per_turn():
    robin = robin_summeretto(use_technique=False)
    ally = placeholder_ally("味方")
    ctx = _context(robin, ally)
    ctx.begin_turn(TurnKind.ENEMY, ctx.enemies[0])
    ctx.heal(ally, 100, source=ally)
    ctx.heal(robin, 100, source=ally)
    assert buff_stacks(robin, rk.MOOD) == 1
    assert buff_stacks(robin, rk.GROOVE) == 12 and robin.energy == 0
    ctx.grant_shield(ally, 50, source=ally)
    ctx.grant_shield(ally, 100, source=ally)
    assert buff_stacks(robin, rk.MOOD) == 2 and robin.energy == 0
    ctx.end_turn()

    ctx.begin_turn(TurnKind.ALLY, ally)
    ctx.heal(ally, 100, source=ally)
    ctx.end_turn()
    assert buff_stacks(robin, rk.MOOD) == 3
    assert buff_stacks(robin, rk.GROOVE) == 11 and robin.energy == 3


def test_huohuo_talent_heals_flight_on_its_turn_and_grants_groove_energy():
    robin = robin_summeretto(use_technique=False)
    healer = huohuo(use_technique=False)
    ctx = _context(robin, healer)
    sprite = _summon(ctx, robin)
    _attacks(ctx, healer, 12)
    fire_hooks(healer, "on_battle_start", ctx)
    sprite.hp -= 100
    before = robin.energy

    _turn(ctx, sprite)

    assert sprite.hp == pytest.approx(current_max_hp(sprite))
    assert buff_stacks(robin, rk.MOOD) == 14
    assert robin.energy == before + 3 + 20
    assert buff_stacks(robin, rk.GROOVE) == 11


def test_harmony_uses_ally_atk_and_applies_before_the_triggering_attack():
    robin = robin_summeretto(use_technique=False)
    high = saber(use_technique=False, light_cone=NO_LIGHT_CONE, substats=Stats(atk_flat=100))
    low = placeholder_ally("低攻撃力")
    high.action_policy = lambda *_: "basic"
    ctx = _context(robin, high, low)
    high_atk = final_atk(high)
    assert high_atk > final_atk(robin) > final_atk(low)
    bases = []
    compute_damage = ctx.compute_damage

    def observe(attacker, target, base, **kwargs):
        bases.append(base)
        return compute_damage(attacker, target, base, **kwargs)

    ctx.compute_damage = observe
    _turn(ctx, high)
    bonus = current_max_hp(robin) * (0.16 + 0.004)
    assert has_buff(high, rk.HARMONY_ATK) and not has_buff(high, rk.HARMONY_CD)
    assert bases == pytest.approx([(high_atk + bonus) * MULT_BASIC])

    _attacks(ctx, low, 1)
    assert has_buff(low, rk.HARMONY_CD) and not has_buff(low, rk.HARMONY_ATK)
    assert sum_buffs(low).crit_dmg == pytest.approx(0.40 + 2 * 0.015)


def test_ultimate_uses_plan_fallback_and_ticks_guest_at_turn_start():
    robin = robin_summeretto(use_technique=False)
    high = placeholder_ally("最大EP", max_energy=500)
    knight = saber(use_technique=False, light_cone=NO_LIGHT_CONE)
    ctx = _context(robin, high, knight)
    sprite = _summon(ctx, robin)
    ctx._fire_ultimate(robin)
    assert knight.action_point == AP_THRESHOLD
    assert knight.energy == pytest.approx(knight.max_energy * 0.20)

    plan = Plan((high.name,), scope=DecisionScope.from_dict({
        "characters": {robin.name: {"ally_target.ultimate": True}},
    })).attach(ctx.party)
    ctx.begin_turn(TurnKind.SYSTEM, "battle_start")
    ctx._fire_ultimate(robin)
    ctx.end_turn()
    assert plan.trace[-1].options == (knight.name, high.name)
    assert ctx.rows[-1]["target"] == high.name
    assert high.action_point == AP_THRESHOLD and high.energy == 100
    assert not has_buff(sprite, rk.GUEST)
    def guest():
        return next((buff.duration for buff in high.buffs if buff.name == rk.GUEST), 0)

    assert guest() == 2

    _turn(ctx, high)
    assert guest() == 1
    _turn(ctx, high)
    assert guest() == 0

    ctx = _context(robin_summeretto(use_technique=False), high, placeholder_ally("控え"))
    ctx._fire_ultimate(ctx.party.members[0])
    assert ctx.rows[-1]["target"] == high.name


def test_guest_and_its_sprite_cannot_advance_other_allies():
    robin = robin_summeretto(use_technique=False)
    guest = placeholder_ally("ゲスト", max_energy=200)
    other = placeholder_ally("他の味方")
    ctx = _context(robin, guest, other)
    sprite = ctx.summon_memosprite(guest, "精霊", max_hp=500, spd=100)
    ctx._fire_ultimate(robin)

    ctx.advance_action(other, 0.5, source=guest)
    ctx.immediate_action(other, source=sprite)
    assert other.action_point == 0
    ctx.advance_action(sprite, 0.5, source=sprite)
    assert sprite.action_point == AP_THRESHOLD * 0.5


def test_flight_attack_notifies_tribbie_and_adds_gilgamesh_interest():
    robin = robin_summeretto(use_technique=False)
    king = gilgamesh(use_technique=False)
    support = tribbie(use_technique=False)
    ctx = _context(robin, king, support)
    sprite = _summon(ctx, robin)
    _attacks(ctx, support, 12)
    fire_hooks(king, "on_battle_start", ctx)
    assert has_buff(robin, gk.STRIFE) and not has_buff(sprite, gk.STRIFE)
    ctx._fire_ultimate(support)
    assert has_buff(ctx.enemies[0], tk.ZONE_SOURCE)
    before = buff_stacks(king, gk.INTEREST)

    _turn(ctx, sprite)

    assert buff_stacks(king, gk.INTEREST) == before + 1
    assert "(additional)" in ctx.rows[-1]["extra_damage"]


def test_e1_records_non_true_damage_and_keeps_half_after_flight_skill():
    robin = robin_summeretto(eidolon=1, use_technique=False)
    ctx = _context(robin, enemies=2)
    sprite = _summon(ctx, robin)
    _attacks(ctx, robin, 12)
    low, high = ctx.enemies
    low.hp = 500_000
    ctx.deal_damage(high, 1000, types={BASIC}, attacker=robin)
    ctx.deal_damage(high, 10_000, types={TRUE}, attacker=robin)
    assert sprite.custom_state[rk.DAMAGE_TALLY] == 1000

    _turn(ctx, sprite)

    assert ctx.rows[-1]["extra_damage"] == f"{high.name}:123.0(true)"
    main = sum(float(amount) for amount in ctx.rows[-1]["damage"].split(","))
    assert sprite.custom_state[rk.DAMAGE_TALLY] == pytest.approx(500 + main)


def test_e2_increases_mood_cap_and_penetration_and_grants_skill_bonus_once():
    robin = robin_summeretto(eidolon=2, use_technique=False)
    ally = placeholder_ally("味方")
    ctx = _context(robin, ally)
    fire_hooks(robin, "on_battle_start", ctx)
    sprite = _summon(ctx, robin)
    for unit in ctx.allies:
        assert effective_stats(unit).res_pen == pytest.approx(0.18)
    _attacks(ctx, ally, 2, action="skill")
    assert buff_stacks(robin, rk.MOOD) == 4
    _attacks(ctx, sprite, 1, action="memosprite_skill")
    assert buff_stacks(robin, rk.MOOD) == 7
    _attacks(ctx, ally, 100)
    assert buff_stacks(robin, rk.MOOD) == 70


def test_e4_adds_mood_and_updates_flight_speed_with_current_mood():
    robin = robin_summeretto(eidolon=4, use_technique=False)
    ctx = _context(robin)
    sprite = _summon(ctx, robin)
    initial_spd = current_spd(sprite)
    _attacks(ctx, robin, 12)
    assert buff_stacks(robin, rk.MOOD) == 24
    assert current_spd(sprite) == pytest.approx(initial_spd * (1.20 + 24 * 0.005))
    assert effective_stats(sprite).def_ignore == pytest.approx(0.16 + 24 * 0.005)
    assert enemy_modifiers(ctx.enemies[0]).dmg_taken_pct == pytest.approx(0.176)
    _turn(ctx, ctx.find_countdown(rk.COUNTDOWN_NAME))
    assert buff_stacks(robin, rk.MOOD) == 12
    assert current_spd(sprite) == pytest.approx(initial_spd * (1.20 + 12 * 0.005))


def test_e6_stores_two_ultimates_and_countdown_restores_fixed_energy():
    robin = robin_summeretto(eidolon=6, use_technique=False)
    ally = placeholder_ally("味方", max_energy=1000)
    ctx = _context(robin, ally)
    _summon(ctx, robin)
    robin.energy = 140
    _attacks(ctx, ally, 12)
    assert robin.energy == 140 and robin.custom_state["overflow_energy"] == 140

    ctx.battle_started = True
    ctx.begin_turn(TurnKind.ALLY, ally)
    ctx.resolve_reactions()
    ctx.end_turn()
    assert [row["actor"] for row in ctx.rows if row["action"] == "ultimate"] == [robin.name] * 2
    assert robin.energy == 10

    ctx.battle_started = False
    ctx.apply_buff(robin, Buff("EP回復効率", 5, stats=Stats(energy_regen=1.0)))
    _turn(ctx, ctx.find_countdown(rk.COUNTDOWN_NAME))
    assert robin.energy == 140 and robin.custom_state["overflow_energy"] == 10


@pytest.mark.parametrize(("eidolon", "multiplier"), [(0, 1.50), (5, 1.65), (6, 3.30)])
def test_flight_skill_uses_its_own_hp_and_e5_e6_multipliers(eidolon, multiplier):
    robin = robin_summeretto(eidolon=eidolon, use_technique=False)
    ally = placeholder_ally("味方", max_energy=100)
    ctx = _context(robin, ally)
    sprite = _summon(ctx, robin)
    _attacks(ctx, robin, 12)
    ctx._fire_ultimate(robin)
    assert ally.energy == pytest.approx(21.6 if eidolon >= 5 else 20)

    bases = []
    compute_damage = ctx.compute_damage

    def observe(attacker, target, base, *, types):
        if types == {MEMOSPRITE_SKILL}:
            bases.append(base)
        return compute_damage(attacker, target, base, types=types)

    ctx.compute_damage = observe
    _turn(ctx, sprite)
    assert bases == pytest.approx([current_max_hp(sprite) * multiplier])
