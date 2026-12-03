"""開拓者・記憶とミュリオンの行動順、資源、応援、星魂を検証する。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from characters import gilgamesh, placeholder_ally, saber, trailblazer_remembrance
from characters.gilgamesh_kit import INTEREST
from characters.plan_options import action_options
from characters.trailblazer_remembrance_kit import (CD_SUPPORT, CHARGE, CHEER, EPIC,
                                                   MYURION_NAME, SPRITE_ATTACK_NAME,
                                                   SPRITE_HELP_NAME)
from core.damage import ADDITIONAL, BASIC, FOLLOW_UP, TRUE, ULTIMATE, compute_damage
from core.decisions import DecisionScope
from core.engine import (AP_THRESHOLD, BattleContext, Buff, Enemy, Party, TurnKind,
                         buff_stacks, current_max_hp, current_spd, fire_hooks, grant_energy,
                         has_buff)
from core.policies import Plan
from core.rng import CRIT_RANDOM, SimSettings
from core.simulation import perform_turn, pick_actor
from core.stats import EnemyStats, Stats, effective_stats, final_atk


def _context(*members, enemies=1, settings=None):
    targets = [Enemy(name=f"敵{i}", spd=1, hp=1e6, max_hp=1e6,
                     stats=EnemyStats(max_toughness=1000, weaknesses=("ice",)))
               for i in range(enemies)]
    return BattleContext(Party(list(members), shared_sp=3), targets, [], settings=settings)


def _turn(ctx, actor):
    perform_turn(actor, ctx.party, ctx, ctx.current_time)


def _summon(ctx, actor):
    _turn(ctx, actor)
    return ctx.memosprites[0]


def _ultimate(ctx, actor):
    ctx.battle_started = True
    ctx.begin_turn(TurnKind.SYSTEM, "必殺技テスト")
    actor.energy = actor.max_energy
    ctx.resolve_ultimates()
    ctx.end_turn()


def _ready(ctx, ally, sprite):
    grant_energy(ally, (100 - buff_stacks(sprite, CHARGE)) * 10, ctx)
    assert buff_stacks(sprite, CHARGE) == 100


def _buff(unit, name):
    return next(buff for buff in unit.buffs if buff.name == name)


@pytest.mark.parametrize(("eidolon", "hp_pct", "hp_flat", "heal"), [
    (2, 0.80, 640, 0.60), (3, 0.86, 688, 0.66),
])
def test_skill_summons_then_heals_and_resummon_lacks_first_charge(eidolon, hp_pct, hp_flat, heal):
    actor = trailblazer_remembrance(eidolon=eidolon)
    ally = placeholder_ally("味方")
    ctx = _context(ally, actor)
    at_summon = []
    ally.kit["on_memosprite_summoned"] = lambda _, ctx, sprite: at_summon.append(buff_stacks(sprite, CHARGE))
    actor.action_policy = lambda *_: "skill"

    sprite = _summon(ctx, actor)
    assert sprite.name == MYURION_NAME and sprite.summoner is actor
    assert at_summon == [90]
    maximum = current_max_hp(actor) * hp_pct + hp_flat
    assert current_max_hp(sprite) == pytest.approx(maximum)
    assert current_spd(sprite) == 130
    assert buff_stacks(sprite, CHARGE) == 93  # 初回90＋スキルで実際に回復したEP30
    assert actor.energy == 30 and ctx.party.shared_sp == 2

    ctx.refresh_buff(sprite, Buff(CHARGE, 10, stacks=30))
    sprite.hp = maximum * 0.20
    _turn(ctx, actor)
    assert ctx.memosprites == [sprite]
    assert sprite.hp == pytest.approx(maximum * (0.20 + heal))
    assert buff_stacks(sprite, CHARGE) == 43  # 30＋スキル10＋EP回復3
    assert actor.energy == 60 and ctx.party.shared_sp == 1

    ctx.deal_damage(sprite, sprite.hp, attacker=ctx.enemies[0])
    _turn(ctx, actor)
    assert len(ctx.memosprites) == 1 and ctx.memosprites[0] is not sprite
    assert at_summon == [90, 50]
    assert buff_stacks(ctx.memosprites[0], CHARGE) == 53


def test_ultimate_summons_adds_charge_and_grants_epic_after_attack():
    actor = trailblazer_remembrance()
    ctx = _context(actor)
    before_attack = []
    actor.kit["on_ally_before_attack"] = lambda *_args, **_kwargs: before_attack.append(buff_stacks(actor, EPIC))

    _ultimate(ctx, actor)
    sprite, = ctx.memosprites
    assert buff_stacks(sprite, CHARGE) == 100
    assert sprite.action_point == AP_THRESHOLD
    _turn(ctx, sprite)
    _ultimate(ctx, actor)
    assert buff_stacks(sprite, CHARGE) == 41  # 必殺技40＋2回の必殺技のEP5×2
    _ultimate(ctx, actor)
    assert before_attack == [0, 1, 2]
    assert buff_stacks(actor, EPIC) == 2
    assert actor.energy == 5 and ctx.party.shared_sp == 3


@pytest.mark.parametrize(("eidolon", "bounce", "aoe"), [(4, 0.36, 0.90), (5, 0.396, 0.99)])
def test_myurion_attack_hits_three_random_targets_then_all_enemies(eidolon, bounce, aoe):
    actor = trailblazer_remembrance(eidolon=eidolon)
    # スキルのEPは上限まで2しか入らず、チャージ90から攻撃できる。
    actor.energy = 158
    ctx = _context(actor, enemies=2)
    sprite = _summon(ctx, actor)
    actor.energy = 0
    charges = []
    actor.kit["on_ally_before_attack"] = lambda *_args, **_kwargs: charges.append(buff_stacks(sprite, CHARGE))

    _turn(ctx, sprite)

    row = ctx.rows[-1]
    assert row["action_label"] == SPRITE_ATTACK_NAME
    hits = row["target"].split(",")
    assert len(hits) == 5 and hits[-2:] == [target.name for target in ctx.enemies]
    assert set(hits[:3]) <= set(hits[-2:])
    target = ctx.enemies[0]
    expected = [round(compute_damage(sprite, target, final_atk(sprite) * mult, None), 1)
                for mult in (bounce, aoe)]
    assert list(map(float, row["damage"].split(","))) == [expected[0]] * 3 + [expected[1]] * 2
    for target in ctx.enemies:
        assert target.toughness == 1000 - 5 * hits[:3].count(target.name) - 15
    assert row["toughness_dealt"] == 5 * 3 + 15 * 2 and row["sp_delta"] == 0
    assert actor.energy == 10 and charges == [95] and buff_stacks(sprite, CHARGE) == 96


def test_full_charge_sets_zero_av_and_runs_normal_turn_with_gilgamesh_interest():
    actor = trailblazer_remembrance()
    gil = gilgamesh()
    target = placeholder_ally("加速対象", spd=100, max_energy=500)
    ctx = _context(actor, gil, target)
    sprite = _summon(ctx, actor)
    sprite.action_point = -2500
    target.action_point = -3000  # 残り130AV。基礎行動値100を引くと30AV残る。
    turn_starts = []
    sprite.kit["on_turn_start"] = lambda unit, ctx: turn_starts.append(ctx.turn_state.owner)
    interest = buff_stacks(gil, INTEREST)

    _ready(ctx, target, sprite)
    assert sprite.action_point == AP_THRESHOLD
    next_actor, av = pick_actor(ctx, ctx.party, 0, 999)
    assert next_actor is sprite and av == 0
    _turn(ctx, sprite)

    assert turn_starts == [sprite] and buff_stacks(gil, INTEREST) == interest + 1
    assert ctx.rows[-1]["turn_kind"] == "ally" and ctx.rows[-1]["turn_owner"] == MYURION_NAME
    assert ctx.rows[-1]["action_label"] == SPRITE_HELP_NAME
    assert target.action_point == 7000 and sprite.action_point == 0
    assert buff_stacks(sprite, CHARGE) == 0 and _buff(target, CHEER).duration == 3
    _turn(ctx, gil)
    assert _buff(target, CHEER).duration == 3
    for remaining in (2, 1):
        _turn(ctx, target)
        assert _buff(target, CHEER).duration == remaining
    _turn(ctx, target)
    assert not has_buff(target, CHEER)


@pytest.mark.parametrize("choose_sprite", [False, True])
def test_help_script_can_target_trailblazer_or_myurion(choose_sprite):
    actor = trailblazer_remembrance(eidolon=0)
    s = saber()
    ctx = _context(actor, s)
    sprite = _summon(ctx, actor)
    target = sprite if choose_sprite else actor
    scope = DecisionScope(characters=((actor.name, "ally_target.memosprite_skill", True),))
    plan = Plan([target.name], options_fn=action_options, scope=scope).attach(ctx.party)
    _ready(ctx, s, sprite)
    next_actor, _ = pick_actor(ctx, ctx.party, 0, 999)
    assert next_actor is sprite
    _turn(ctx, sprite)

    decision, = plan.trace
    assert decision.kind == "ally_target" and decision.options == (s.name, actor.name, sprite.name)
    assert decision.chosen == target.name and decision.from_script
    assert has_buff(target, CHEER) and _buff(target, CHEER).duration == 3
    assert sprite.action_point == 0 and actor.action_point == (0 if choose_sprite else AP_THRESHOLD)
    assert buff_stacks(sprite, CHARGE) == 0


@pytest.mark.parametrize(("eidolon", "max_energy", "ratio"), [
    (0, 0, 0.28), (3, 0, 0.28), (4, 0, 0.34),
    (5, 100, 0.30), (6, 139, 0.36), (6, 360, 0.50),
])
def test_cheer_damage_per_hit_and_e1_e4_bonuses(eidolon, max_energy, ratio):
    actor = trailblazer_remembrance(eidolon=eidolon)
    ally = placeholder_ally("応援対象", max_energy=max_energy)
    ctx = _context(actor, ally, enemies=2)
    sprite = _summon(ctx, actor)
    charge_ally = placeholder_ally("EP回復確認用")
    ctx.party.members.append(charge_ally)
    _ready(ctx, charge_ally, sprite)
    ctx.party.members.pop()
    _turn(ctx, sprite)
    other_sprite = ctx.summon_memosprite(ally, "別の精霊", max_hp=500, spd=100)
    assert effective_stats(ally).crit_rate == pytest.approx(0.05 + (0.10 if eidolon >= 1 else 0))
    assert effective_stats(other_sprite).crit_rate == effective_stats(ally).crit_rate

    true_hits = []
    ally.kit["on_ally_damage"] = lambda _, ctx, attacker, target, amount, types: (
        true_hits.append((target.name, amount)) if TRUE in types else None)
    first, second = ctx.enemies
    for enemy, amount, types in ((first, 101, {BASIC}), (second, 100, {BASIC}),
                                 (first, 40, {FOLLOW_UP}), (first, 50, {ADDITIONAL})):
        ctx.deal_damage(enemy, amount, types=types, attacker=ally)
    assert true_hits == [(first.name, round(101 * ratio, 1)), (second.name, round(100 * ratio, 1)),
                         (first.name, round(40 * ratio, 1)), (first.name, round(50 * ratio, 1))]
    true_hits.clear()
    ctx.deal_damage(first, 100, types={TRUE}, attacker=ally)
    assert true_hits == [(first.name, 100)]
    true_hits.clear()
    ctx.deal_damage(second, 100, types={BASIC}, attacker=other_sprite)
    assert true_hits == ([(second.name, round(100 * ratio, 1))] if eidolon >= 1 else [])
    true_hits.clear()
    first.hp = 10
    ctx.deal_damage(first, 100, types={BASIC}, attacker=ally)
    assert not first.alive and true_hits == [(first.name, round(100 * ratio, 1))]


def test_enhanced_basic_is_scripted_joint_attack_and_sp_ep_and_charge_are_awarded_once():
    actor = trailblazer_remembrance()
    ctx = _context(actor, enemies=2)
    _ultimate(ctx, actor)
    sprite, = ctx.memosprites
    _turn(ctx, sprite)
    # 開拓者に応援が付いたため、ミュリオンもE1で共有する。連携本体と分けて検査する。
    ctx.begin_turn(TurnKind.SYSTEM, "解除テスト")
    ctx.apply_buff(sprite, Buff("行動制限", 3, action_restriction=True))
    ctx.apply_buff(sprite, Buff("別効果", 3))
    ctx.end_turn()
    attacks = []
    actor.kit["on_ally_attack"] = lambda _, ctx, attack: attacks.append(attack.attacker)
    plan = Plan(["enhanced_basic"], options_fn=action_options).attach(ctx.party)
    expected = round(compute_damage(actor, ctx.enemies[0], final_atk(actor) * 1.32, None), 1)

    _turn(ctx, actor)

    assert plan.trace[0].options == ("enhanced_basic", "skill") and plan.trace[0].from_script
    assert not has_buff(sprite, "行動制限") and has_buff(sprite, "別効果")
    assert buff_stacks(actor, EPIC) == 0 and actor.energy == 35
    assert buff_stacks(sprite, CHARGE) == 13  # 強化攻撃10＋EP回復3
    main, linked = ctx.rows[-2:]
    assert (main["actor"], linked["actor"]) == (actor.name, sprite.name)
    assert main["action"] == linked["action"] == "enhanced_basic"
    assert main["sp_delta"] == 1 and linked["sp_delta"] == 0
    assert main["damage"] == linked["damage"] == f"{expected},{expected}"
    assert main["toughness_dealt"] == 20 and not linked["toughness_dealt"]
    assert len(attacks) == 2 and {id(unit) for unit in attacks} == {id(sprite), id(actor)}
    assert action_options(actor, ctx.party, ctx)[0] == "basic"


def test_e1_cheer_refresh_on_memosprite_shares_on_its_turn_without_stacking():
    actor = trailblazer_remembrance(eidolon=1)
    ally = placeholder_ally("召喚者", max_energy=160)
    ctx = _context(actor, ally)
    sprite = _summon(ctx, actor)
    other = ctx.summon_memosprite(ally, "別の精霊", max_hp=500, spd=100)
    scope = DecisionScope(characters=((actor.name, "ally_target.memosprite_skill", True),))
    Plan([ally.name, other.name], options_fn=action_options, scope=scope).attach(ctx.party)
    _ready(ctx, ally, sprite)
    _turn(ctx, sprite)
    ctx.refresh_buff(sprite, Buff(CHARGE, 10, stacks=99))
    _ready(ctx, ally, sprite)
    _turn(ctx, sprite)

    for unit in (ally, other):
        assert buff_stacks(unit, CHEER) == 1
        assert _buff(unit, CHEER).owner is other
        assert effective_stats(unit).crit_rate == pytest.approx(0.15)
    for _ in range(3):
        _turn(ctx, other)
    assert not has_buff(ally, CHEER) and not has_buff(other, CHEER)


def test_charge_counts_actual_ep_after_efficiency_and_cap_and_excludes_saber_overflow():
    actor = trailblazer_remembrance()
    ally = placeholder_ally("味方", max_energy=100)
    s = saber(eidolon=0, substats=Stats(energy_regen=0.50))
    ctx = _context(actor, ally, s)
    sprite = _summon(ctx, actor)
    ally.energy = 96

    grant_energy(ally, 12, ctx)
    grant_energy(s, 3, ctx, apply_efficiency=True)  # 4.5。直前の実回復4と合わせて8.5。
    assert ally.energy == 100 and s.energy == 4.5 and buff_stacks(sprite, CHARGE) == 93
    grant_energy(s, 1, ctx, apply_efficiency=True)
    assert buff_stacks(sprite, CHARGE) == 94  # 端数が合計10になった
    s.energy = s.max_energy
    s.custom_state["overflow_cap"] = 100
    grant_energy(s, 60, ctx)
    assert s.custom_state["overflow_energy"] == 60 and buff_stacks(sprite, CHARGE) == 94
    s.energy = 0
    s.custom_state["pending_ult_recover"] = True
    fire_hooks(s, "on_after_ultimate", ctx)
    assert s.energy == 60 and buff_stacks(sprite, CHARGE) == 94


@pytest.mark.parametrize(("eidolon", "slope", "flat"), [(2, 0.12, 0.24), (3, 0.132, 0.264)])
def test_crit_support_tracks_myurion_and_ends_when_myurion_is_defeated(eidolon, slope, flat):
    actor = trailblazer_remembrance(eidolon=eidolon)
    ally = placeholder_ally("味方")
    ctx = _context(actor, ally)
    sprite = _summon(ctx, actor)
    other = ctx.summon_memosprite(ally, "別の精霊", max_hp=500, spd=100)
    raw = 0.50 + 0.373

    for unit, crit_dmg in ((actor, raw), (sprite, raw), (ally, 0.50), (other, 0.50)):
        assert effective_stats(unit).crit_dmg == pytest.approx(crit_dmg + raw * slope + flat)
    ctx.apply_buff(sprite, Buff("精霊会心ダメージ", 1, stats=Stats(crit_dmg=0.40)))
    assert effective_stats(ally).crit_dmg == pytest.approx(0.50 + (raw + 0.40) * slope + flat)

    actor.action_point = -500
    ctx.deal_damage(sprite, sprite.hp, attacker=ctx.enemies[0])
    assert actor.action_point == -500 + AP_THRESHOLD * 0.25
    assert ctx.memosprites == [other]
    assert all(not has_buff(unit, CD_SUPPORT) for unit in ctx.allies)
    assert effective_stats(ally).crit_dmg == 0.50


@pytest.mark.parametrize("eidolon", [1, 2])
def test_e2_recovers_ep_for_other_memosprite_once_per_trailblazer_turn(eidolon):
    actor = trailblazer_remembrance(eidolon=eidolon)
    ally = placeholder_ally("味方")
    ctx = _context(actor, ally)
    own = _summon(ctx, actor)
    other = ctx.summon_memosprite(ally, "別の精霊", max_hp=500, spd=100)
    _turn(ctx, own)
    assert actor.energy == 40
    _turn(ctx, other)
    _turn(ctx, other)
    bonus = 8 if eidolon >= 2 else 0
    assert actor.energy == 40 + bonus
    _turn(ctx, actor)
    _turn(ctx, other)
    assert actor.energy == 60 + bonus * 2


def test_e4_zero_energy_skill_grants_charge_before_the_effect():
    actor = trailblazer_remembrance(eidolon=4)
    ally = placeholder_ally("最大EP0", max_energy=0)
    ctx = _context(actor, ally)
    sprite = _summon(ctx, actor)
    ctx.battle_started = True
    ally.action_policy = lambda *_: "skill"
    charges = []

    def skill(_, ctx):
        charges.append(buff_stacks(sprite, CHARGE))
        return [], []

    ally.kit["skill"] = skill
    _turn(ctx, ally)
    assert charges == [96] and ctx.rows[-1]["action"] == "skill"


@pytest.mark.parametrize("eidolon", [4, 5, 6])
def test_ultimate_level_and_e6_fixed_crit_in_random_mode(eidolon):
    actor = trailblazer_remembrance(eidolon=eidolon, substats=Stats(crit_rate=-1))
    ctx = _context(actor, settings=SimSettings(crit_mode=CRIT_RANDOM))
    _ultimate(ctx, actor)

    base = final_atk(actor) * (2.64 if eidolon >= 5 else 2.40)
    expected = compute_damage(actor, ctx.enemies[0], base, None, types={ULTIMATE},
                              crit_rate=1 if eidolon == 6 else 0)
    assert float(ctx.rows[-1]["damage"]) == round(expected, 1)
    assert ctx.rows[-1]["toughness_dealt"] == 20
    assert effective_stats(actor).crit_rate < 0


def test_technique_delays_and_damages_all_enemies():
    actor = trailblazer_remembrance()
    ctx = _context(actor, enemies=2)
    expected = round(compute_damage(actor, ctx.enemies[0], final_atk(actor), None), 1)
    ctx.begin_turn(TurnKind.SYSTEM, "battle_start")
    fire_hooks(actor, "on_technique", ctx)
    ctx.end_turn()
    assert ctx.rows[-1]["damage"] == f"{expected},{expected}"
    assert all(enemy.action_point == -AP_THRESHOLD * 0.50 for enemy in ctx.enemies)
