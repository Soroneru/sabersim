"""
ギルガメッシュ（雷・壊滅）のキャラキット。
仕様の正本は docs/content/characters/gilgamesh.md。
"""

from characters.common import build_character
from characters.saber_kit import saber_on_after_joint_follow_up
from core.context import adjacent_targets, choose_enemy_target
from core.damage import BASIC, FOLLOW_UP, SKILL, ULTIMATE
from core.decisions import ATTACK_TARGET
from core.engine import (Buff, PERMANENT, BattleContext, Character, add_energy_flat,
                         buff_stacks, has_buff)
from core.rng import STREAM_TARGET
from core.stats import Stats, character_layer, final_atk


# ============================================================
# 倍率・削靭値・状態
# ============================================================

MULT_BASIC = (1.00, 1.10)                    # Lv.6 / Lv.7（E3）
MULT_SKILL_MAIN = (2.80, 3.08)              # Lv.10 / Lv.12（E3）
MULT_SKILL_ADJ = (1.40, 1.54)
SKILL_DEF_IGNORE = (0.30, 0.33)
MULT_ULT = (4.00, 4.40)                     # Lv.10 / Lv.12（E5）
MULT_ULT_BOUNCE = (1.00, 1.10)
MULT_FOLLOW_UP = (4.00, 4.40)
MULT_SABER_FOLLOW_UP = (6.00, 6.60)
MULT_SABER_ULTIMATE = (2.00, 2.16)          # 天賦 Lv.10 / Lv.12（E5）
MULT_TECHNIQUE = 2.00

TOUGHNESS_BASIC = 10
TOUGHNESS_SKILL_MAIN = 20
TOUGHNESS_SKILL_ADJ = 10
TOUGHNESS_ULT = 40
TOUGHNESS_ULT_BOUNCE = 2
TOUGHNESS_FOLLOW_UP = 20
ULT_BOUNCE_COUNT = 10

INTEREST = "Gilgamesh_interest"
ELATED = "Gilgamesh_elated"
HAUTEUR = "Gilgamesh_hauteur"
BURDEN = "Gilgamesh_burden"
ACKNOWLEDGED = "Gilgamesh_acknowledged"
STRIFE = "Gilgamesh_strife"
GOLDEN_RULE = "Gilgamesh_golden_rule"
GOLDEN_RULE_USED = "Gilgamesh_golden_rule_used"
ATTACK_COUNT = "Gilgamesh_attack_count"
JOINT_FOLLOW_UP = "joint_follow_up"
FOLLOW_UP_PENDING = "Gilgamesh_follow_up_pending"

ELATION_THRESHOLD = 10
HAUTEUR_CAP = 6
FOLLOW_UP_THRESHOLD = 8
BUFF_TURNS = 3


def _add_interest(actor, ctx: BattleContext, amount: int):
    """興を加算し、孤高の英雄と興が乗った！を更新する。"""
    interest = buff_stacks(actor, INTEREST) + amount
    ctx.refresh_buff(actor, Buff(name=INTEREST, duration=PERMANENT, stacks=interest,
                                 stats=Stats(spd_pct=0.10), owner=actor))
    hauteur = buff_stacks(actor, HAUTEUR)
    if hauteur < HAUTEUR_CAP:
        ctx.refresh_buff(actor, Buff(name=HAUTEUR, duration=PERMANENT,
                                     stacks=min(hauteur + amount, HAUTEUR_CAP),
                                     stats=Stats(crit_dmg=0.25), owner=actor))
    if interest >= ELATION_THRESHOLD and not has_buff(actor, ELATED):
        ctx.apply_buff(actor, Buff(name=ELATED, duration=PERMANENT, owner=actor))


def _hit(actor, ctx: BattleContext, target, base: float, types=None, toughness: int = 0):
    amount = ctx.compute_damage(actor, target, base, types=types)
    ctx.deal_damage(target, amount, types=types, attacker=actor)
    if toughness:
        ctx.reduce_toughness(target, toughness, actor)
    return amount


def _living_saber(ctx: BattleContext):
    return next((ally for ally in ctx.party.members if ally.alive and
                 JOINT_FOLLOW_UP in ally.kit), None)


# ============================================================
# 行動
# ============================================================

def gilgamesh_action_policy(actor, party, ctx=None) -> str:
    """自分のターンでは興が乗るまで気まぐれ、以後は王の財宝を自動発動する。"""
    return "skill" if has_buff(actor, ELATED) else "basic"


def gilgamesh_basic(actor, ctx: BattleContext):
    """通常攻撃「気まぐれ」。"""
    ctx.party.use_basic()
    alive = [enemy for enemy in ctx.enemies if enemy.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, choose_enemy_target(alive),
                             action="basic")
    if target is None:
        return [], []
    ctx.notify_before_attack(actor, "basic")
    amount = _hit(actor, ctx, target, final_atk(actor) * MULT_BASIC[actor.eidolon >= 3],
                  {BASIC}, TOUGHNESS_BASIC)
    return [target], [amount]


def gilgamesh_skill(actor, ctx: BattleContext):
    """戦闘スキル「王の財宝」。攻撃前に王が認めるを付与し、攻撃後に興をクリアする。"""
    alive = [enemy for enemy in ctx.enemies if enemy.alive]
    primary = ctx.choose_unit(ATTACK_TARGET, actor, alive, choose_enemy_target(alive),
                              action="skill")
    e1 = actor.eidolon >= 1
    e2 = actor.eidolon >= 2
    e3 = actor.eidolon >= 3
    recipients = ctx.party.members if e1 else [actor]
    for ally in recipients:
        if ally.alive:
            ctx.refresh_buff(ally, Buff(
                name=ACKNOWLEDGED, duration=BUFF_TURNS, owner=actor,
                stats=Stats(def_ignore=SKILL_DEF_IGNORE[e3],
                            atk_pct=0.60 if e1 and ally is actor else 0.0),
            ))
    if e1:
        add_energy_flat(actor, 40, apply_efficiency=True, ctx=ctx)

    targets, damages = [], []
    if primary is not None:
        ctx.notify_before_attack(actor, "skill")
        atk = final_atk(actor)
        for target in adjacent_targets(primary, alive):
            if not target.alive:
                continue
            if target is primary:
                multiplier, toughness = MULT_SKILL_MAIN[e3] + 1.00 * e2, TOUGHNESS_SKILL_MAIN
            else:
                multiplier, toughness = MULT_SKILL_ADJ[e3] + 0.50 * e2, TOUGHNESS_SKILL_ADJ
            targets.append(target)
            damages.append(_hit(actor, ctx, target, atk * multiplier, {SKILL}, toughness))

    actor.buffs = [buff for buff in actor.buffs if buff.name != INTEREST]
    return targets, damages


def gilgamesh_ultimate(actor, ctx: BattleContext):
    """必殺技「天地乖離す開闢の星」。全体攻撃の後、生存中の敵へ10ヒット。"""
    e5 = actor.eidolon >= 5
    if any(target.alive for target in ctx.enemies):
        ctx.notify_before_attack(actor, "ultimate")
    atk = final_atk(actor)
    targets, totals = [], {}
    for target in ctx.enemies:
        if target.alive:
            targets.append(target)
            totals[id(target)] = _hit(actor, ctx, target, atk * MULT_ULT[e5],
                                      {ULTIMATE}, TOUGHNESS_ULT)

    bounce = MULT_ULT_BOUNCE[e5] + (0.80 if actor.eidolon >= 6 else 0.0)
    for _ in range(ULT_BOUNCE_COUNT):
        alive = [enemy for enemy in ctx.enemies if enemy.alive]
        if not alive:
            break
        target = ctx.rng(STREAM_TARGET).choice(alive)
        totals[id(target)] += _hit(actor, ctx, target, atk * bounce,
                                   {ULTIMATE}, TOUGHNESS_ULT_BOUNCE)
    return targets, [totals[id(target)] for target in targets]


def gilgamesh_joint_follow_up(actor, ctx: BattleContext):
    """天賦「攻撃を許す」。雷と風をそれぞれ計算し、行動1回にまとめる。"""
    saber = _living_saber(ctx)
    if saber is None:
        return [], []
    e5 = actor.eidolon >= 5
    if any(target.alive for target in ctx.enemies):
        ctx.notify_before_attack(actor, JOINT_FOLLOW_UP)
    base = final_atk(actor) * MULT_FOLLOW_UP[e5]
    targets, damages = [], []
    for target in ctx.enemies:
        if not target.alive:
            continue
        amount = _hit(actor, ctx, target, base, {FOLLOW_UP}, TOUGHNESS_FOLLOW_UP)
        if target.alive:
            amount += saber.kit[JOINT_FOLLOW_UP](saber, ctx, target, MULT_SABER_FOLLOW_UP[e5])
        targets.append(target)
        damages.append(amount)
    return targets, damages


# ============================================================
# フック
# ============================================================

def gilgamesh_on_battle_start(actor, ctx: BattleContext):
    """王の争覇を味方全体に付与し、E2なら興を5得る。"""
    for ally in ctx.party.members:
        if ally.alive:
            bonus = 0.20 + min(max(ally.max_energy - 140, 0) * 0.01, 1.00)
            ctx.refresh_buff(ally, Buff(
                name=STRIFE, duration=PERMANENT, owner=actor,
                stats=Stats(atk_pct=bonus, crit_dmg=bonus,
                            res_pen=0.20 if actor.eidolon >= 6 else 0.0),
            ))
    if actor.eidolon >= 2:
        _add_interest(actor, ctx, 5)


def gilgamesh_on_knocked_out(actor, ctx: BattleContext):
    """離脱時、在場と王が認めるの保持を条件とする効果を味方から外す。"""
    for ally in ctx.party.members:
        ally.buffs = [buff for buff in ally.buffs if
                      not (buff.owner is actor and buff.name in (STRIFE, ACKNOWLEDGED))]


def gilgamesh_on_technique(actor, ctx: BattleContext):
    """秘技「天の鎖」。戦闘開始時に全体を攻撃し、興を3得る。"""
    saved = ctx.begin_action()
    base = final_atk(actor) * MULT_TECHNIQUE
    targets, damages = [], []
    for target in ctx.enemies:
        if target.alive:
            targets.append(target)
            damages.append(_hit(actor, ctx, target, base))
    _add_interest(actor, ctx, 3)
    ctx.record_action(actor, "technique", targets, damages, saved, notify_attack=False)


def gilgamesh_on_ally_action(actor, ctx: BattleContext, actor_unit, action):
    if actor_unit is not actor:
        _add_interest(actor, ctx, 1)


def gilgamesh_on_ally_before_ultimate(actor, ctx: BattleContext, caster=None,
                                      consumed_energy: float = 0.0):
    """味方の必殺技発動時、王が背負うとA2「叙事詩の始源」を適用する。"""
    if caster is actor:
        return
    _add_interest(actor, ctx, 2)
    ctx.refresh_buff(actor, Buff(name=BURDEN, duration=BUFF_TURNS,
                                 stats=Stats(dmg_ultimate=0.40), owner=actor))
    add_energy_flat(actor, consumed_energy * 0.30, ctx=ctx)
    if actor.eidolon >= 6:
        stacks = min(buff_stacks(actor, GOLDEN_RULE) + 1, 3)
        ctx.refresh_buff(actor, Buff(name=GOLDEN_RULE, duration=PERMANENT,
                                     stacks=stacks, owner=actor))


def gilgamesh_on_before_ultimate(actor, ctx: BattleContext, **kwargs):
    """自身の必殺技発動時、興を得て、この必殺技に使う黄金律を取り出す。"""
    _add_interest(actor, ctx, 7 if actor.eidolon >= 2 else 2)
    stacks = buff_stacks(actor, GOLDEN_RULE)
    if stacks:
        actor.buffs = [buff for buff in actor.buffs if buff.name != GOLDEN_RULE]
        actor.custom_state[GOLDEN_RULE_USED] = stacks


def gilgamesh_crit_dmg_vs_target(actor, ctx: BattleContext, target, types) -> float:
    return actor.custom_state.get(GOLDEN_RULE_USED, 0) if types and ULTIMATE in types else 0.0


def gilgamesh_on_after_ultimate(actor, ctx: BattleContext):
    actor.custom_state.pop(GOLDEN_RULE_USED, None)


def _can_execute_joint_follow_up(actor, ctx: BattleContext) -> bool:
    """予約後にセイバーが戦闘不能になった場合は、回数を保持して予約を解除する。"""
    if _living_saber(ctx) is not None:
        return True
    actor.custom_state.pop(FOLLOW_UP_PENDING, None)
    return False


def gilgamesh_on_ally_attack(actor, ctx: BattleContext, attack=None):
    """攻撃行動を数え、8回に達すると連携追加攻撃を1件だけ予約する。"""
    if attack is None or attack.action == JOINT_FOLLOW_UP:
        return
    saber = _living_saber(ctx)
    if saber is None:
        return
    count = actor.custom_state.get(ATTACK_COUNT, 0)
    if attack.attacker is actor or attack.attacker is saber:
        count += 1
        actor.custom_state[ATTACK_COUNT] = count
    if count >= FOLLOW_UP_THRESHOLD and not actor.custom_state.get(FOLLOW_UP_PENDING):
        actor.custom_state[FOLLOW_UP_PENDING] = True
        ctx.follow_up_attack(actor, gilgamesh_joint_follow_up, action=JOINT_FOLLOW_UP,
                             notify_ally_action=False, can_execute=_can_execute_joint_follow_up)


def gilgamesh_on_after_follow_up(actor, ctx: BattleContext, action=None):
    if action != JOINT_FOLLOW_UP:
        return
    actor.custom_state[ATTACK_COUNT] = 0
    actor.custom_state.pop(FOLLOW_UP_PENDING, None)
    _add_interest(actor, ctx, 3)
    saber = _living_saber(ctx)
    if saber is not None:
        saber_on_after_joint_follow_up(saber, ctx, MULT_SABER_ULTIMATE[actor.eidolon >= 5])


# ============================================================
# ステータス・ファクトリ
# ============================================================

GILGAMESH_CHARACTER = character_layer(base_hp=1125, base_atk=717, base_def=509,
                                      base_spd=97, base_aggro=125)
GILGAMESH_TRACES = Stats(crit_rate=0.187, atk_pct=0.18, dmg_lightning=0.08)


def gilgamesh_eidolon_stats(eidolon: int) -> Stats:
    return Stats(energy_regen=0.20 if eidolon >= 4 else 0.0)


def gilgamesh(relics=None, ornament=None, light_cone=None, substats=None,
              eidolon=1, use_technique=True) -> Character:
    """ギルガメッシュ（雷・壊滅）。既定はE1、光円錐なし、秘技あり。"""
    return build_character(
        name="Gilgamesh",
        element="lightning",
        path="destruction",
        base=GILGAMESH_CHARACTER,
        traces=GILGAMESH_TRACES,
        max_energy=360,
        relics=relics,
        ornament=ornament,
        light_cone=light_cone,
        substats=substats,
        eidolon=eidolon,
        use_technique=use_technique,
        eidolon_stats=gilgamesh_eidolon_stats,
        kit={
            "basic": gilgamesh_basic,
            "skill": gilgamesh_skill,
            "ultimate": gilgamesh_ultimate,
            "forced_action": gilgamesh_action_policy,
            "on_battle_start": gilgamesh_on_battle_start,
            "on_technique": gilgamesh_on_technique,
            "on_ally_action": gilgamesh_on_ally_action,
            "on_ally_attack": gilgamesh_on_ally_attack,
            "on_before_ultimate": gilgamesh_on_before_ultimate,
            "on_ally_before_ultimate": gilgamesh_on_ally_before_ultimate,
            "on_after_ultimate": gilgamesh_on_after_ultimate,
            "on_after_follow_up": gilgamesh_on_after_follow_up,
            "on_knocked_out": gilgamesh_on_knocked_out,
            "crit_dmg_vs_target": gilgamesh_crit_dmg_vs_target,
        },
    )
