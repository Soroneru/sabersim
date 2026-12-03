"""ギルガメッシュの興・連携追加攻撃と、各効果の発動タイミングを検証する。"""

import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from characters import gilgamesh, placeholder_ally, saber, tribbie
from characters import gilgamesh_kit as gk
from characters.saber_kit import GILGAMESH_ULT_X2
from core.damage import FOLLOW_UP
from core.engine import (BattleContext, Enemy, Party, TurnKind, TurnPhase,
                         buff_stacks, current_spd, has_buff)
from core.policies import Plan
from core.simulation import perform_turn
from core.stats import EnemyStats, Stats, sum_buffs
from gear import NO_LIGHT_CONE


def _context(*members, shared_sp=0):
    enemy = Enemy(name="敵", spd=1, hp=1e8, max_hp=1e8,
                  stats=EnemyStats(level=95, max_toughness=1000,
                                   weaknesses=("lightning", "wind")))
    ctx = BattleContext(Party(list(members), shared_sp=shared_sp), [enemy], [])
    ctx.battle_started = True
    return ctx


def _resolve_follow_ups(ctx):
    ctx.begin_turn(TurnKind.ALLY, ctx.party.members[0])
    ctx.set_turn_phase(TurnPhase.REACTION)
    ctx.resolve_reactions(allow_ultimates=False)
    ctx.end_turn()


def _ally_acts(ctx, ally, count):
    for _ in range(count):
        ctx.notify_ally_action(ally, "basic")


def _attacks(ctx, attacker, count):
    for _ in range(count):
        ctx.notify_attack(attacker, "basic", ctx.enemies, [1])


def _ultimate_damage(ctx, caster):
    enemy = ctx.enemies[0]
    before = enemy.hp
    caster.energy = caster.max_energy
    ctx._fire_ultimate(caster)
    return before - enemy.hp


@pytest.mark.parametrize(("action", "shared_sp", "enhanced_basic_ready"), [
    ("basic", 0, False),
    ("skill", 1, False),
    ("enhanced_basic", 1, True),
])
def test_ally_main_action_adds_one_interest(action, shared_sp, enhanced_basic_ready):
    g = gilgamesh(use_technique=False)
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
    s.custom_state["enhanced_basic_ready"] = enhanced_basic_ready
    ctx = _context(g, s, shared_sp=shared_sp)

    perform_turn(s, ctx.party, ctx, 0)

    assert ctx.rows[-1]["action"] == action
    assert buff_stacks(g, gk.INTEREST) == 1


def test_ally_ultimate_adds_three_interest_and_burden_before_damage():
    g = gilgamesh(use_technique=False)
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
    ctx = _context(g, s)
    seen = []
    compute = ctx.compute_damage

    def observe(attacker, *args, **kwargs):
        seen.append((attacker.name, buff_stacks(g, gk.INTEREST), sum_buffs(g).dmg_ultimate))
        return compute(attacker, *args, **kwargs)

    ctx.compute_damage = observe
    _ultimate_damage(ctx, s)
    assert buff_stacks(g, gk.INTEREST) == 3
    assert seen and all(name == s.name and interest == 3 and bonus == pytest.approx(0.40)
                        for name, interest, bonus in seen)
    seen.clear()
    _ultimate_damage(ctx, g)
    assert seen and all(name == g.name and bonus == pytest.approx(0.40)
                        for name, _, bonus in seen)


def test_joint_follow_up_is_one_attack_without_ally_action_notification():
    g = gilgamesh(use_technique=False)
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
    ctx = _context(g, s)
    actions, attacks = [], []
    s.kit["on_ally_action"] = lambda actor, ctx, **event: actions.append(event)
    _attacks(ctx, s, 8)
    s.kit["on_ally_attack"] = lambda actor, ctx, attack: attacks.append(attack)
    _resolve_follow_ups(ctx)

    assert buff_stacks(g, gk.INTEREST) == 3
    assert actions == []
    assert len(attacks) == 1
    assert attacks[0].action == gk.JOINT_FOLLOW_UP
    assert FOLLOW_UP in attacks[0].types


@pytest.mark.parametrize("saber_attacks", [False, True])
def test_regular_follow_up_notifies_ally_action_before_damage(saber_attacks):
    g = gilgamesh(use_technique=False)
    ally = saber(eidolon=0, light_cone=NO_LIGHT_CONE) if saber_attacks else placeholder_ally("味方")
    ctx = _context(g, ally)

    def attack(actor, ctx):
        assert buff_stacks(g, gk.INTEREST) == 1
        return ctx.enemies, [1]

    ctx.follow_up_attack(ally, attack)
    assert buff_stacks(g, gk.INTEREST) == 0
    _resolve_follow_ups(ctx)
    assert buff_stacks(g, gk.INTEREST) == 1


@pytest.mark.parametrize(("eidolon", "multiplier"), [(1, 2.00), (5, 2.16)])
def test_eighth_attack_resets_count_and_empowers_only_next_saber_ultimate(eidolon, multiplier):
    g = gilgamesh(eidolon=eidolon, use_technique=False)
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE, substats=Stats(energy_regen=0.50))
    ctx = _context(g, s)
    _attacks(ctx, g, 4)
    _attacks(ctx, s, 3)
    _resolve_follow_ups(ctx)
    assert g.custom_state[gk.ATTACK_COUNT] == 7
    assert s.energy == 0
    _attacks(ctx, s, 1)
    assert g.custom_state[gk.ATTACK_COUNT] == 8
    assert s.energy == 0
    _resolve_follow_ups(ctx)
    assert g.custom_state[gk.ATTACK_COUNT] == 0
    assert s.energy == pytest.approx(120)
    assert has_buff(s, GILGAMESH_ULT_X2)

    control = deepcopy(ctx)
    plain_saber = control.party.members[1]
    plain_saber.buffs = [buff for buff in plain_saber.buffs if buff.name != GILGAMESH_ULT_X2]
    baseline = _ultimate_damage(control, plain_saber)
    assert _ultimate_damage(ctx, s) == pytest.approx(multiplier * baseline, abs=0.2)
    assert not has_buff(s, GILGAMESH_ULT_X2)
    assert _ultimate_damage(ctx, s) == pytest.approx(_ultimate_damage(control, plain_saber),
                                                   abs=0.1)


def test_tenth_interest_switches_main_actions_to_skill_and_skill_clears_speed():
    g = gilgamesh(use_technique=False)
    ally = placeholder_ally("味方")
    ctx = _context(g, ally, shared_sp=3)
    plan = Plan().attach(ctx.party)
    speed = current_spd(g)
    _ally_acts(ctx, ally, 9)
    perform_turn(g, ctx.party, ctx, 0)
    assert ctx.rows[-1]["action"] == "basic"
    assert not has_buff(g, gk.ELATED)

    perform_turn(ally, ctx.party, ctx, 0)
    assert has_buff(g, gk.ELATED)
    assert buff_stacks(g, gk.INTEREST) == 10
    assert current_spd(g) == pytest.approx(speed * 2)
    perform_turn(g, ctx.party, ctx, 0)
    assert ctx.rows[-1]["action"] == "skill"
    assert buff_stacks(g, gk.INTEREST) == 0
    assert current_spd(g) == pytest.approx(speed)
    perform_turn(g, ctx.party, ctx, 0)
    assert ctx.rows[-1]["action"] == "skill"
    assert has_buff(g, gk.ELATED)
    assert all(d.actor != g.name or d.kind != "action" for d in plan.trace)


def test_skill_at_zero_sp_leaves_sp_unchanged():
    g = gilgamesh(use_technique=False)
    ally = placeholder_ally("味方")
    ctx = _context(g, ally, shared_sp=0)
    _ally_acts(ctx, ally, 10)
    perform_turn(g, ctx.party, ctx, 0)
    assert ctx.rows[-1]["action"] == "skill"
    assert ctx.party.shared_sp == 0
    assert ctx.rows[-1]["sp_delta"] == 0


def test_hauteur_counts_each_point_of_interest_and_caps_at_six():
    g = gilgamesh()
    ally = placeholder_ally("味方")
    ctx = _context(g, ally)
    g.kit["on_technique"](g, ctx)
    assert buff_stacks(g, gk.HAUTEUR) == 3
    assert sum_buffs(g).crit_dmg == pytest.approx(0.75)
    _ally_acts(ctx, ally, 5)
    assert buff_stacks(g, gk.INTEREST) == 8
    assert buff_stacks(g, gk.HAUTEUR) == 6
    assert sum_buffs(g).crit_dmg == pytest.approx(1.50)


def test_strife_scales_with_max_ep_and_ends_when_gilgamesh_leaves():
    g = gilgamesh(use_technique=False)
    high = placeholder_ally("最大EP360", max_energy=360)
    low = placeholder_ally("最大EP120", max_energy=120)
    ctx = _context(g, high, low)
    g.kit["on_battle_start"](g, ctx)
    for ally, expected in ((high, 1.20), (low, 0.20)):
        assert sum_buffs(ally).atk_pct == pytest.approx(expected)
        assert sum_buffs(ally).crit_dmg == pytest.approx(expected)
    ctx.deal_damage(g, g.hp, attacker=ctx.enemies[0])
    assert not has_buff(high, gk.STRIFE)
    assert not has_buff(low, gk.STRIFE)


def test_a2_gains_thirty_percent_of_actual_ep_spent_as_fixed_recovery():
    g = gilgamesh(substats=Stats(energy_regen=0.50), use_technique=False)
    ally = placeholder_ally("味方", max_energy=120)
    ctx = _context(g, ally)
    ally.energy = 100
    ctx._fire_ultimate(ally)
    assert g.energy == pytest.approx(30)


@pytest.mark.parametrize(("eidolon", "ally_ignore"), [(0, 0.0), (1, 0.30)])
def test_acknowledged_defense_ignore_is_shared_at_e1(eidolon, ally_ignore):
    g = gilgamesh(eidolon=eidolon, use_technique=False)
    ally = placeholder_ally("味方")
    ctx = _context(g, ally)
    _ally_acts(ctx, ally, 10)
    perform_turn(g, ctx.party, ctx, 0)
    assert sum_buffs(g).def_ignore == pytest.approx(0.30)
    assert sum_buffs(ally).def_ignore == pytest.approx(ally_ignore)


@pytest.mark.parametrize("saber_present", [True, False])
def test_attacks_do_not_advance_joint_counter_without_live_saber(saber_present: bool) -> None:
    g = gilgamesh(use_technique=False)
    if saber_present:
        s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
        ctx = _context(g, s)
        _attacks(ctx, s, 7)
        ctx.deal_damage(s, s.hp, attacker=ctx.enemies[0])
    else:
        ctx = _context(g)
    _attacks(ctx, g, 8)
    _resolve_follow_ups(ctx)
    expected_count = 7 if saber_present else 0
    assert g.custom_state.get(gk.ATTACK_COUNT, 0) == expected_count
    assert all(row["action"] != gk.JOINT_FOLLOW_UP for row in ctx.rows)
    assert buff_stacks(g, gk.INTEREST) == 0

def test_joint_follow_up_is_cancelled_if_saber_is_knocked_out_after_reservation() -> None:
    g = gilgamesh(use_technique=False)
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
    ctx = _context(g, s)
    _attacks(ctx, g, 8)
    assert g.custom_state.get(gk.ATTACK_COUNT, 0) == 8
    initial_enemy_hp = ctx.enemies[0].hp
    ctx.deal_damage(s, s.hp, attacker=ctx.enemies[0])
    _resolve_follow_ups(ctx)
    assert all(row["action"] != gk.JOINT_FOLLOW_UP for row in ctx.rows)
    assert buff_stacks(g, gk.INTEREST) == 0
    assert s.energy == 0
    assert g.custom_state.get(gk.ATTACK_COUNT, 0) == 8
    assert ctx.enemies[0].hp == initial_enemy_hp

def test_tribbie_talent_follow_up_adds_one_interest() -> None:
    g = gilgamesh(use_technique=False)
    trib = tribbie()
    s = saber(eidolon=0, light_cone=NO_LIGHT_CONE)
    ctx = _context(g, trib, s)
    _ultimate_damage(ctx, s)
    assert buff_stacks(g, gk.INTEREST) == 3
    _resolve_follow_ups(ctx)
    follow_ups = [
        row for row in ctx.rows
        if row["actor"] == trib.name and row["action"] == "follow_up"
    ]
    assert len(follow_ups) == 1
    assert buff_stacks(g, gk.INTEREST) == 4
