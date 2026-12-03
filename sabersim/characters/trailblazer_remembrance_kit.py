"""開拓者・記憶（氷・記憶）とミュリオン。仕様は docs/content/characters/trailblazer_remembrance.md。"""

from dataclasses import replace

from characters.common import build_character
from core.damage import BASIC, MEMOSPRITE_SKILL, TRUE, ULTIMATE
from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.engine import (BattleContext, Buff, Memosprite, PERMANENT, buff_stacks,
                         choose_enemy_target, current_max_hp, grant_energy)
from core.rng import STREAM_TARGET
from core.stats import Stats, character_layer, effective_stats, final_atk


# ============================================================
# 倍率・削靭値・状態
# ============================================================

MULT_BASIC = (1.00, 1.10)                  # Lv.6 / Lv.7（E5）
MULT_ENHANCED_BASIC = (1.20, 1.32)
MULT_SKILL_HEAL = (0.60, 0.66)             # Lv.10 / Lv.12（E3）
MULT_ULTIMATE = (2.40, 2.64)               # Lv.10 / Lv.12（E5）
SPRITE_HP_PCT = (0.80, 0.86)               # Lv.10 / Lv.12（E3）
SPRITE_HP_FLAT = (640, 688)
SPRITE_SPD = 130
MULT_SPRITE_BOUNCE = (0.36, 0.396)         # Lv.6 / Lv.7（E5）
MULT_SPRITE_AOE = (0.90, 0.99)
MULT_CHEER = (0.28, 0.30)
MULT_CD_SHARE = (0.12, 0.132)              # Lv.6 / Lv.7（E3）
CD_FLAT = (0.24, 0.264)

CHARGE = "TBMem_charge"
EPIC = "TBMem_epic"
CHEER = "TBMem_cheer"
CD_SUPPORT = "TBMem_cd"
MYURION_NAME = "ミュリオン"
SPRITE_ATTACK_NAME = "厄介な悪者さん！"
SPRITE_HELP_NAME = "あたしが助ける！"
ENHANCED_BASIC_NAME = "明日を一緒に紡ごう！"


def _myurion(actor, ctx: BattleContext):
    return next((sprite for sprite in ctx.memosprites
                 if sprite.summoner is actor and sprite.name == MYURION_NAME), None)


def _set_stacks(unit, ctx: BattleContext, name: str, stacks: int):
    if stacks:
        ctx.refresh_buff(unit, Buff(name, PERMANENT, stacks=stacks, share_with_memosprites=False))
    else:
        unit.buffs = [buff for buff in unit.buffs if buff.name != name]


def _gain_charge(sprite, ctx: BattleContext, amount: int):
    before = buff_stacks(sprite, CHARGE)
    if before < 100 and amount > 0:
        charge = min(100, before + amount)
        _set_stacks(sprite, ctx, CHARGE, charge)
        if charge == 100:
            ctx.immediate_action(sprite)


def _cd_support(buff: Buff) -> Stats:
    sprite = buff.source
    upgraded = sprite.summoner.eidolon >= 3
    crit_dmg = effective_stats(sprite, exclude_buff=CD_SUPPORT).crit_dmg
    return Stats(crit_dmg=crit_dmg * MULT_CD_SHARE[upgraded] + CD_FLAT[upgraded])


def _apply_cd(sprite, ctx: BattleContext, target):
    ctx.refresh_buff(target, Buff(CD_SUPPORT, PERMANENT, source=sprite,
                                  stat_formula=_cd_support, share_with_memosprites=False))


def _summon(actor, ctx: BattleContext):
    upgraded = actor.eidolon >= 3
    return ctx.summon_memosprite(
        actor, MYURION_NAME, max_hp=current_max_hp(actor) * SPRITE_HP_PCT[upgraded] + SPRITE_HP_FLAT[upgraded],
        spd=SPRITE_SPD, kit={
            "memosprite_skill": myurion_skill,
            "on_before_memosprite_summoned": _myurion_on_before_summoned,
            "on_before_memosprite_dismissed": _myurion_on_before_dismissed,
            "on_memosprite_dismissed": _myurion_on_dismissed,
        },
    )


def _cheer_from(actor, unit):
    return next((buff for buff in unit.buffs if buff.name == CHEER and buff.source is actor), None)


def _apply_cheer(actor, ctx: BattleContext, target):
    buff = Buff(CHEER, 3, stats=Stats(crit_rate=0.10) if actor.eidolon >= 1 else None,
                owner=target, source=actor, share_with_memosprites=False,
                damage_trigger=_cheer_damage)
    ctx.refresh_buff(target, buff)
    if actor.eidolon >= 1:
        partners = ([target.summoner] if isinstance(target, Memosprite) else
                    [sprite for sprite in ctx.memosprites if sprite.summoner is target])
        for partner in partners:
            if partner.alive:
                ctx.refresh_buff(partner, replace(buff))


# ============================================================
# 行動
# ============================================================

def _hit(actor, ctx: BattleContext, target, base, toughness, types, *, crit_rate=None):
    amount = round(ctx.compute_damage(actor, target, base, types=types, crit_rate=crit_rate), 1)
    ctx.deal_damage(target, amount, types=types, attacker=actor)
    if toughness:
        ctx.reduce_toughness(target, toughness, actor)
    return amount


def _aoe(actor, ctx: BattleContext, multiplier, toughness, types, *, crit_rate=None):
    base = final_atk(actor) * multiplier
    targets, damages = [], []
    for target in ctx.enemies:
        if target.alive:
            targets.append(target)
            damages.append(_hit(actor, ctx, target, base, toughness, types, crit_rate=crit_rate))
    return targets, damages


def trailblazer_remembrance_basic(actor, ctx: BattleContext):
    alive = [target for target in ctx.enemies if target.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, choose_enemy_target(alive), action="basic")
    ctx.party.use_basic()
    if target is None:
        return [], []
    ctx.notify_before_attack(actor, "basic")
    base = final_atk(actor) * MULT_BASIC[actor.eidolon >= 5]
    return [target], [_hit(actor, ctx, target, base, 10, {BASIC})]


def trailblazer_remembrance_enhanced_basic(actor, ctx: BattleContext):
    sprite = _myurion(actor, ctx)
    epic = buff_stacks(actor, EPIC)
    if sprite is None or not epic:
        raise ValueError("強化通常攻撃には叙事詩とミュリオンが必要です")
    ctx.label_action(ENHANCED_BASIC_NAME)
    ctx.party.use_basic()
    _set_stacks(actor, ctx, EPIC, epic - 1)
    sprite.buffs = [buff for buff in sprite.buffs if not buff.action_restriction]
    multiplier = MULT_ENHANCED_BASIC[actor.eidolon >= 5]
    ctx.notify_before_attack(actor, "enhanced_basic")
    targets, damages = _aoe(actor, ctx, multiplier, 10, {BASIC})
    if any(target.alive for target in ctx.enemies):
        saved = ctx.begin_action(sprite, "enhanced_basic")
        ctx.label_action(ENHANCED_BASIC_NAME)
        ctx.notify_before_attack(sprite, "enhanced_basic")
        sprite_targets, sprite_damages = _aoe(sprite, ctx, multiplier, 0, {BASIC})
        ctx.record_action(sprite, "enhanced_basic", sprite_targets, sprite_damages, saved)
    _gain_charge(sprite, ctx, 10)
    return targets, damages


def trailblazer_remembrance_skill(actor, ctx: BattleContext):
    ctx.party.use_skill()
    sprite = _myurion(actor, ctx)
    if sprite is None:
        _summon(actor, ctx)
    else:
        ctx.heal(sprite, current_max_hp(sprite) * MULT_SKILL_HEAL[actor.eidolon >= 3], source=actor)
        _gain_charge(sprite, ctx, 10)
    return [], []


def trailblazer_remembrance_ultimate(actor, ctx: BattleContext):
    sprite = _myurion(actor, ctx) or _summon(actor, ctx)
    _gain_charge(sprite, ctx, 40)
    ctx.notify_before_attack(actor, "ultimate")
    return _aoe(actor, ctx, MULT_ULTIMATE[actor.eidolon >= 5], 20, {ULTIMATE},
                crit_rate=1.0 if actor.eidolon >= 6 else None)


def _myurion_attack(sprite, ctx: BattleContext):
    ctx.label_action(SPRITE_ATTACK_NAME)
    actor = sprite.summoner
    _gain_charge(sprite, ctx, 5)
    ctx.notify_before_attack(sprite, "memosprite_skill")
    upgraded = actor.eidolon >= 5
    base = final_atk(sprite) * MULT_SPRITE_BOUNCE[upgraded]
    targets, damages = [], []
    for _ in range(3):
        alive = [target for target in ctx.enemies if target.alive]
        if not alive:
            break
        target = ctx.rng(STREAM_TARGET).choice(alive)
        targets.append(target)
        damages.append(_hit(sprite, ctx, target, base, 5, {MEMOSPRITE_SKILL}))
    aoe_targets, aoe_damages = _aoe(sprite, ctx, MULT_SPRITE_AOE[upgraded], 15, {MEMOSPRITE_SKILL})
    grant_energy(actor, 10, ctx, apply_efficiency=True)
    return targets + aoe_targets, damages + aoe_damages


def _myurion_help(sprite, ctx: BattleContext):
    ctx.label_action(SPRITE_HELP_NAME)
    actor = sprite.summoner
    candidates = [ally for ally in ctx.allies if ally.alive]
    others = [ally for ally in ctx.party.members if ally is not actor and ally.alive]
    default = next((ally for ally in others if ally.name == "Saber"), None)
    if default is None:
        default = max(others, key=lambda ally: ally.max_energy, default=actor)
    target = ctx.choose_unit(ALLY_TARGET, actor, candidates, default, action="memosprite_skill")
    if target is not sprite:
        ctx.advance_action(target, 1.0, source=sprite)
    _apply_cheer(actor, ctx, target)
    _set_stacks(sprite, ctx, CHARGE, 0)
    return [target], []


def myurion_skill(sprite, ctx: BattleContext):
    if buff_stacks(sprite, CHARGE) == 100:
        return _myurion_help(sprite, ctx)
    return _myurion_attack(sprite, ctx)


# ============================================================
# フックと行動方針
# ============================================================

def _myurion_on_before_summoned(sprite, ctx: BattleContext):
    actor = sprite.summoner
    first = not actor.custom_state.get("myurion_summoned")
    actor.custom_state["myurion_summoned"] = True
    _gain_charge(sprite, ctx, 50 + (40 if first else 0))
    for ally in ctx.allies:
        if ally.alive:
            _apply_cd(sprite, ctx, ally)


def _myurion_on_before_dismissed(sprite, ctx: BattleContext):
    if sprite.summoner.alive:
        ctx.advance_action(sprite.summoner, 0.25, source=sprite)


def _myurion_on_dismissed(unit, ctx: BattleContext, sprite):
    if unit is sprite:
        for ally in ctx.allies:
            ally.buffs = [buff for buff in ally.buffs if not (
                buff.name == CD_SUPPORT and buff.source is sprite
            )]


def _on_summoned(actor, ctx: BattleContext, sprite):
    myurion = _myurion(actor, ctx)
    if myurion is not None and myurion is not sprite:
        _apply_cd(myurion, ctx, sprite)
    cheer = _cheer_from(actor, sprite.summoner)
    if actor.eidolon >= 1 and cheer is not None and cheer.owner is sprite.summoner:
        mirrored = replace(cheer)
        ctx.refresh_buff(sprite, mirrored)
        mirrored.fresh = cheer.fresh


def _on_dismissed(actor, ctx: BattleContext, sprite):
    for ally in ctx.allies:
        ally.buffs = [buff for buff in ally.buffs if not (
            buff.name == CHEER and buff.source is actor and buff.owner is sprite
        )]


def _on_turn_start(actor, ctx: BattleContext):
    actor.custom_state["memosprite_energy_used"] = False


def _on_ally_action(actor, ctx: BattleContext, actor_unit, action):
    if (actor.eidolon >= 2 and isinstance(actor_unit, Memosprite) and actor_unit.name != MYURION_NAME
            and not actor.custom_state.get("memosprite_energy_used")):
        actor.custom_state["memosprite_energy_used"] = True
        grant_energy(actor, 8, ctx)
    if actor.eidolon >= 4 and action == "skill" and getattr(actor_unit, "max_energy", None) == 0:
        sprite = _myurion(actor, ctx)
        if sprite is not None:
            _gain_charge(sprite, ctx, 3)


def _on_ally_energy_recovered(actor, ctx: BattleContext, ally, amount):
    sprite = _myurion(actor, ctx)
    if sprite is not None:
        total = actor.custom_state.get("charge_ep_remainder", 0.0) + amount
        charge = int((total + 1e-9) // 10)
        actor.custom_state["charge_ep_remainder"] = max(0.0, total - charge * 10)
        _gain_charge(sprite, ctx, charge)


def _cheer_damage(buff: Buff, ctx: BattleContext, attacker, target, amount, types):
    if TRUE in types or not buff.owner.alive:
        return
    actor = buff.source
    energy_owner = (attacker.summoner if actor.eidolon >= 1 and isinstance(attacker, Memosprite)
                    else attacker)
    max_energy = getattr(energy_owner, "max_energy", None)
    multiplier = MULT_CHEER[actor.eidolon >= 5]
    if max_energy is not None:
        multiplier += min(10, max(0, (max_energy - 100) // 10)) * 0.02
        if actor.eidolon >= 4 and max_energy == 0:
            multiplier += 0.06
    ctx.deal_damage(target, round(amount * multiplier, 1), types={TRUE}, attacker=attacker)


def _on_after_ultimate(actor, ctx: BattleContext):
    _set_stacks(actor, ctx, EPIC, min(2, buff_stacks(actor, EPIC) + 1))


def _on_battle_start(actor, ctx: BattleContext):
    ctx.advance_action(actor, 0.30, source=actor)


def _on_technique(actor, ctx: BattleContext):
    saved = ctx.begin_action(actor, "technique")
    for target in ctx.enemies:
        if target.alive:
            ctx.delay_action(target, 0.50)
    targets, damages = _aoe(actor, ctx, 1.00, 0, ())
    ctx.record_action(actor, "technique", targets, damages, saved, notify_attack=False)


def trailblazer_remembrance_options(actor, party, ctx=None):
    has_sprite = ctx is not None and _myurion(actor, ctx) is not None
    basic = "enhanced_basic" if has_sprite and buff_stacks(actor, EPIC) else "basic"
    if not party.can_use_skill():
        return [basic]
    return [basic, "skill"] if has_sprite else ["skill", basic]


def _action_policy(actor, party, ctx: BattleContext):
    return trailblazer_remembrance_options(actor, party, ctx)[0]


# ============================================================
# ステータス・ファクトリ
# ============================================================

TRAILBLAZER_REMEMBRANCE_CHARACTER = character_layer(
    base_hp=1048, base_atk=543, base_def=630, base_spd=103,
)
TRAILBLAZER_REMEMBRANCE_TRACES = Stats(crit_dmg=0.373, atk_pct=0.14, hp_pct=0.14)


def trailblazer_remembrance(relics=None, ornament=None, light_cone=None, substats=None,
                            eidolon=6, use_technique=True):
    """開拓者・記憶を組み立てる。ミュリオンは戦闘中に召喚する。"""
    return build_character(
        name="TrailblazerRemembrance", element="ice", path="remembrance", max_energy=160,
        base=TRAILBLAZER_REMEMBRANCE_CHARACTER, traces=TRAILBLAZER_REMEMBRANCE_TRACES,
        relics=relics, ornament=ornament, light_cone=light_cone, substats=substats,
        eidolon=eidolon, use_technique=use_technique, action_policy=_action_policy,
        energy_gain={"enhanced_basic": (30, 0)},
        kit={
            "basic": trailblazer_remembrance_basic,
            "enhanced_basic": trailblazer_remembrance_enhanced_basic,
            "skill": trailblazer_remembrance_skill,
            "ultimate": trailblazer_remembrance_ultimate,
            "on_battle_start": _on_battle_start,
            "on_technique": _on_technique,
            "on_memosprite_summoned": _on_summoned,
            "on_memosprite_dismissed": _on_dismissed,
            "on_turn_start": _on_turn_start,
            "on_ally_action": _on_ally_action,
            "on_ally_energy_recovered": _on_ally_energy_recovered,
            "on_after_ultimate": _on_after_ultimate,
        },
    )
