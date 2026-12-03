"""ロビン・夏空の歌（風・記憶）と夏空フライト。仕様は docs/content/characters/robin_summeretto.md。"""

from characters.common import build_character
from core.damage import BASIC, MEMOSPRITE_SKILL, TRUE
from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.engine import (BattleContext, Buff, Countdown, PERMANENT, buff_stacks,
                         choose_enemy_target, current_max_hp, current_spd, grant_energy,
                         has_buff)
from core.stats import Stats, character_layer, final_atk


MOOD = "RobinS_mood"
FEVER = "RobinS_fever"
ZONE = "RobinS_zone"
VULN = "RobinS_vuln"
GUEST = "RobinS_guest"
GROOVE = "RobinS_groove"
HARMONY_ATK = "RobinS_harmony_atk"
HARMONY_CD = "RobinS_harmony_cd"
TECHNIQUE = "RobinS_technique"
FEVER_DAMAGE = "RobinS_fever_damage"
E2_RES_PEN = "RobinS_e2_res_pen"
E4_SPEED = "RobinS_e4_speed"
FLIGHT_NAME = "夏空フライト"
COUNTDOWN_NAME = "Fever Countdown"
COUNTDOWN_SPD = 140
MEMBER_COUNT = "member_count"
DAMAGE_TALLY = "damage_tally"

ROBIN_SUMMERETTO_CHARACTER = character_layer(
    base_hp=1203, base_atk=601, base_def=485, base_spd=95,
)
ROBIN_SUMMERETTO_TRACES = Stats(hp_pct=0.18, spd_flat=14, crit_rate=0.067 + 0.50)


def _flight(actor, ctx: BattleContext):
    return next((sprite for sprite in ctx.memosprites
                 if sprite.summoner is actor and sprite.name == FLIGHT_NAME), None)


def _set_stacks(ctx: BattleContext, unit, name: str, stacks: int):
    if stacks > 0:
        ctx.refresh_buff(unit, Buff(name, PERMANENT, stacks=stacks, owner=unit))
    else:
        unit.buffs = [buff for buff in unit.buffs if buff.name != name]


def _first_in_turn(actor, ctx: BattleContext, event: str) -> bool:
    if ctx.turn_state is None:
        return True
    turn_id = ctx.turn_state.turn_id
    events = actor.custom_state.setdefault("turn_events", {})
    if events.get(event) == turn_id:
        return False
    events[event] = turn_id
    return True


def _apply_harmony(actor, ctx: BattleContext, ally, mood: int):
    # 更新前の実効攻撃力で分岐し、同じ効果のもう一方は取り除く。
    if final_atk(ally) > final_atk(actor):
        name = HARMONY_ATK
        stats = Stats(atk_flat=current_max_hp(actor) * (0.16 + mood * 0.004))
    else:
        name = HARMONY_CD
        stats = Stats(crit_dmg=0.40 + mood * 0.015)
    ally.buffs = [buff for buff in ally.buffs if buff.name not in (HARMONY_ATK, HARMONY_CD)]
    ctx.refresh_buff(ally, Buff(name, 2, stats=stats, source=actor))


def _gain_mood(actor, ctx: BattleContext, amount: int, source=None, action=None):
    if _add_mood(actor, ctx, amount, source, action):
        _sync_flight(actor, ctx)


def _add_mood(actor, ctx: BattleContext, amount: int, source=None, action=None) -> bool:
    before = buff_stacks(actor, MOOD)
    cap = 70 if actor.eidolon >= 2 else 50
    if before >= cap:
        return False
    if (actor.eidolon >= 2 and action in ("skill", "memosprite_skill")
            and _first_in_turn(actor, ctx, "skill_mood")):
        amount += 2
    mood = min(cap, before + amount)
    _set_stacks(ctx, actor, MOOD, mood)
    groove = buff_stacks(actor, GROOVE)
    if _first_in_turn(actor, ctx, "mood") and groove:
        _set_stacks(ctx, actor, GROOVE, groove - 1)
        grant_energy(actor, 3, ctx)
    if source is not None and any(ally is source for ally in ctx.allies):
        _apply_harmony(actor, ctx, source, mood)
    return True


# ============================================================
# フライトのメンバーとフィーバー
# ============================================================

def _apply_vulnerability(actor, ctx: BattleContext, members: int):
    # Lv.7 は収録済みのLv.1〜6と同じ増分を仮置きする。
    taken = (0.04 + 0.04 * members) * (1.10 if actor.eidolon >= 3 else 1.0)
    for target in ctx.enemies:
        if target.alive:
            ctx.refresh_buff(target, Buff(VULN, PERMANENT, stats=Stats(dmg_taken_pct=taken),
                                          owner=actor))


def _apply_zone(actor, ctx: BattleContext, ally, mood: int):
    base = 0.16 if actor.eidolon >= 3 else 0.15
    ctx.refresh_buff(ally, Buff(ZONE, PERMANENT, stats=Stats(def_ignore=base + mood * 0.005),
                              owner=actor, share_with_memosprites=False))


def _sync_flight(actor, ctx: BattleContext):
    sprite = _flight(actor, ctx)
    if sprite is None:
        return
    mood = buff_stacks(actor, MOOD)
    previous_members = sprite.custom_state.get(MEMBER_COUNT, 0)
    members = max(previous_members, 1 + (mood >= 6) + (mood >= 12))
    if members != previous_members:
        sprite.custom_state[MEMBER_COUNT] = members
        _apply_vulnerability(actor, ctx, members)
    if members == 3 and not has_buff(actor, FEVER):
        _enter_fever(actor, ctx, sprite)
        mood = buff_stacks(actor, MOOD)
    if has_buff(actor, FEVER):
        for ally in ctx.allies:
            if ally.alive:
                _apply_zone(actor, ctx, ally, mood)
        # フライトは共有ステータス経由で同じ与ダメージ効果を受ける。
        damage_bonus = (0.60 + mood * 0.02) * (1.10 if actor.eidolon >= 3 else 1.0)
        ctx.refresh_buff(actor, Buff(FEVER_DAMAGE, PERMANENT, stats=Stats(dmg_pct=damage_bonus)))
        if actor.eidolon >= 4:
            ctx.refresh_buff(sprite, Buff(E4_SPEED, PERMANENT,
                                          stats=Stats(spd_pct=0.20 + mood * 0.005)))
    # ベーシーは召喚で登場し、ドラミーとパディーの加入だけを追加ターンとして表示する。
    for _ in range(max(2, previous_members + 1), members + 1):
        ctx.record_extra_turn(actor)


def _add_countdown(actor, ctx: BattleContext):
    ctx.add_countdown(Countdown(COUNTDOWN_NAME, COUNTDOWN_SPD, _countdown_turn, owner=actor))


def _enter_fever(actor, ctx: BattleContext, sprite):
    for ally in (actor, sprite):
        ally.buffs = [buff for buff in ally.buffs if not buff.action_restriction]
    ctx.refresh_buff(actor, Buff(FEVER, PERMANENT))
    actor.takes_turns = False
    sprite.takes_turns = True
    _add_countdown(actor, ctx)
    if actor.eidolon >= 4:
        _add_mood(actor, ctx, 12)
    if actor.eidolon >= 6:
        actor.custom_state["overflow_cap"] = actor.max_energy
        grant_energy(actor, 140, ctx)


def _countdown_turn(countdown, ctx: BattleContext):
    actor = countdown.owner
    if actor.eidolon >= 6:
        grant_energy(actor, 140, ctx)
    mood = buff_stacks(actor, MOOD)
    remaining = max(0, mood - max(12, mood // 2))
    _set_stacks(ctx, actor, MOOD, remaining)
    if remaining:
        _sync_flight(actor, ctx)
        _add_countdown(actor, ctx)
    else:
        ctx.dismiss_memosprite(_flight(actor, ctx))


def _flight_on_dismissed(unit, ctx: BattleContext, sprite):
    if sprite is not unit:
        return
    actor = unit.summoner
    # 未検証の暫定仕様：ムード0でフィーバーが終了した場合は初期位置から前倒しする。
    mood_depleted = has_buff(actor, FEVER) and buff_stacks(actor, MOOD) == 0
    for unit in ctx.all_units():
        unit.buffs = [buff for buff in unit.buffs if not (
            (buff.owner is actor and buff.name in (ZONE, VULN))
            or (unit is actor and buff.name in (MOOD, FEVER, FEVER_DAMAGE))
        )]
    countdown = ctx.find_countdown(COUNTDOWN_NAME)
    if countdown is not None and countdown.owner is actor:
        ctx.remove_countdown(countdown)
    actor.custom_state.pop("overflow_cap", None)
    actor.custom_state.pop("overflow_energy", None)
    actor.takes_turns = True
    if actor.alive:
        ctx.advance_action(actor, 0.50, source=sprite, from_start=mood_depleted)


# ============================================================
# 行動
# ============================================================

def robin_summeretto_basic(actor, ctx: BattleContext):
    alive = [target for target in ctx.enemies if target.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, choose_enemy_target(alive), action="basic")
    ctx.party.use_basic()
    if target is None:
        return [], []
    multiplier = 0.55 if actor.eidolon >= 5 else 0.50
    base = current_max_hp(actor) * multiplier
    amount = round(ctx.compute_damage(actor, target, base, types={BASIC}), 1)
    ctx.deal_damage(target, amount, types={BASIC}, attacker=actor)
    ctx.reduce_toughness(target, 10, actor)
    return [target], [amount]


def robin_summeretto_skill(actor, ctx: BattleContext):
    ctx.party.use_skill()
    sprite = _flight(actor, ctx)
    if sprite is None:
        ctx.summon_memosprite(
            actor, FLIGHT_NAME, max_hp=current_max_hp(actor) * 0.70, spd=current_spd(actor) * 1.80,
            takes_turns=False, kit={
                "memosprite_skill": summer_flight_skill,
                "on_memosprite_dismissed": _flight_on_dismissed,
                "on_before_heal_received": _flight_on_support_received,
                "on_before_shield_received": _flight_on_support_received,
            },
        )
    else:
        multiplier = 1.10 if actor.eidolon >= 3 else 1.00
        ctx.heal(sprite, current_max_hp(sprite) * multiplier, source=actor)
        _gain_mood(actor, ctx, 6, source=actor, action="skill")
    return [], []


def robin_summeretto_ultimate(actor, ctx: BattleContext):
    candidates = [ally for ally in ctx.party.members if ally is not actor and ally.alive]
    default = next((ally for ally in candidates if ally.name == "Saber"), None)
    if default is None:
        default = max(candidates, key=lambda ally: ally.max_energy, default=None)
    target = ctx.choose_unit(ALLY_TARGET, actor, candidates, default, action="ultimate")
    if target is None:
        return [], []
    ctx.advance_action(target, 1.0, source=actor)
    multiplier = 0.216 if actor.eidolon >= 5 else 0.20
    grant_energy(target, target.max_energy * multiplier, ctx)
    ctx.refresh_buff(target, Buff(GUEST, 2, tick_timing="turn_start", source=actor,
                                 blocks_ally_advance=True))
    return [target], []


def summer_flight_skill(sprite, ctx: BattleContext):
    actor = sprite.summoner
    targets = [target for target in ctx.enemies if target.alive]
    if not targets:
        return [], []
    ctx.notify_before_attack(sprite, "memosprite_skill")
    if actor.eidolon >= 1:
        target = max(targets, key=lambda enemy: enemy.hp)
        tally = sprite.custom_state.get(DAMAGE_TALLY, 0.0)
        mood = buff_stacks(actor, MOOD)
        if tally:
            amount = round(tally * (0.11 + mood * 0.001), 1)
            ctx.deal_damage(target, amount, types={TRUE}, attacker=sprite)
        sprite.custom_state[DAMAGE_TALLY] = tally * 0.50

    multiplier = 1.65 if actor.eidolon >= 5 else 1.50
    if actor.eidolon >= 6:
        multiplier *= 2
    base = current_max_hp(sprite) * multiplier
    damages = []
    for target in targets:
        amount = 0.0
        if target.alive:
            amount = round(ctx.compute_damage(sprite, target, base, types={MEMOSPRITE_SKILL}), 1)
            ctx.deal_damage(target, amount, types={MEMOSPRITE_SKILL}, attacker=sprite)
            ctx.reduce_toughness(target, 10, sprite)
        damages.append(amount)
    grant_energy(actor, 20, ctx, apply_efficiency=True)
    return targets, damages


# ============================================================
# フックと行動方針
# ============================================================

def _on_summoned(actor, ctx: BattleContext, sprite):
    if actor.eidolon >= 2:
        _apply_e2(actor, ctx, sprite)
    if sprite is _flight(actor, ctx):
        # 召喚時のEP+20はロビンのEP回復効率が乗る（ユーザー確認 2026-12-02）。
        grant_energy(actor, 20, ctx, apply_efficiency=True)
        _sync_flight(actor, ctx)
    elif has_buff(actor, FEVER):
        _apply_zone(actor, ctx, sprite, buff_stacks(actor, MOOD))


def _on_wave_start(actor, ctx: BattleContext):
    sprite = _flight(actor, ctx)
    if sprite is not None:
        _apply_vulnerability(actor, ctx, sprite.custom_state[MEMBER_COUNT])


def _on_before_attack(actor, ctx: BattleContext, attacker, action):
    guest = getattr(attacker, "summoner", attacker)
    bonus = 2 if has_buff(guest, GUEST) or has_buff(attacker, GUEST) else 0
    _gain_mood(actor, ctx, 1 + bonus, source=attacker, action=action)


def _on_before_heal(actor, ctx: BattleContext, source, target):
    if _first_in_turn(actor, ctx, "heal"):
        _gain_mood(actor, ctx, 1, source=source, action=ctx.action_of(source))


def _on_before_shield(actor, ctx: BattleContext, source, target):
    if _first_in_turn(actor, ctx, "shield"):
        _gain_mood(actor, ctx, 1, source=source, action=ctx.action_of(source))


def _on_support_received(actor, ctx: BattleContext, source, *, receiver=None):
    receiver = actor if receiver is None else receiver
    if source is not receiver and any(ally is source for ally in ctx.allies):
        _set_stacks(ctx, actor, GROOVE, 12)


def _flight_on_support_received(sprite, ctx: BattleContext, source):
    _on_support_received(sprite.summoner, ctx, source, receiver=sprite)


def _on_ally_damage(actor, ctx: BattleContext, attacker, target, amount, types):
    if TRUE in types:
        return
    sprite = _flight(actor, ctx)
    if sprite is not None:
        sprite.custom_state[DAMAGE_TALLY] = sprite.custom_state.get(DAMAGE_TALLY, 0.0) + amount


def _apply_e2(actor, ctx: BattleContext, ally):
    ctx.refresh_buff(ally, Buff(E2_RES_PEN, PERMANENT, stats=Stats(res_pen=0.18), owner=actor,
                              share_with_memosprites=False))


def _on_battle_start(actor, ctx: BattleContext):
    for ally in ctx.allies:
        if ally.alive:
            _apply_e2(actor, ctx, ally)


def _on_technique(actor, ctx: BattleContext):
    ctx.advance_action(actor, 0.20, source=actor)
    _gain_mood(actor, ctx, 6)
    for ally in ctx.allies:
        if ally.alive:
            ctx.refresh_buff(ally, Buff(TECHNIQUE, 2, stats=Stats(dmg_pct=0.30), owner=ally,
                                      source=actor, share_with_memosprites=False))


def _on_before_ultimate(actor, ctx: BattleContext, **kwargs):
    grant_energy(actor, actor.custom_state.pop("overflow_energy", 0.0), ctx)


def _on_knocked_out(actor, ctx: BattleContext):
    for ally in ctx.allies:
        ally.buffs = [buff for buff in ally.buffs
                      if not (buff.name == E2_RES_PEN and buff.owner is actor)]


def _action_policy(actor, party, ctx: BattleContext):
    sprite = _flight(actor, ctx)
    if party.can_use_skill() and (sprite is None or buff_stacks(actor, MOOD) >= 6):
        return "skill"
    return "basic"


def robin_summeretto(relics=None, ornament=None, light_cone=None, substats=None,
                     eidolon=0, use_technique=True):
    """ロビン・夏空の歌を組み立てる。夏空フライトは戦闘中に召喚する。"""
    kit = {
        "basic": robin_summeretto_basic,
        "skill": robin_summeretto_skill,
        "ultimate": robin_summeretto_ultimate,
        "on_technique": _on_technique,
        "on_wave_start": _on_wave_start,
        "on_memosprite_summoned": _on_summoned,
        "on_ally_before_attack": _on_before_attack,
        "on_before_heal": _on_before_heal,
        "on_before_shield": _on_before_shield,
        "on_before_heal_received": _on_support_received,
        "on_before_shield_received": _on_support_received,
        "on_before_ultimate": _on_before_ultimate,
    }
    if eidolon >= 1:
        kit["on_ally_damage"] = _on_ally_damage
    if eidolon >= 2:
        kit.update(on_battle_start=_on_battle_start, on_knocked_out=_on_knocked_out)
    return build_character(
        name="RobinSummeretto", element="wind", path="remembrance", max_energy=140,
        base=ROBIN_SUMMERETTO_CHARACTER, traces=ROBIN_SUMMERETTO_TRACES,
        relics=relics, ornament=ornament, light_cone=light_cone, substats=substats,
        eidolon=eidolon, use_technique=use_technique, kit=kit, action_policy=_action_policy,
    )
