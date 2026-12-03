"""
トリビー（量子・同諧）のキット実装。

セイバーとの最大の違いは、全ての攻撃がHP参照であること。
ダメージは「トリビーの最大HP × 倍率」で決まるので、攻撃力は火力に関与しない。

再現する要素:
  戦闘スキル  「神の啓示」を獲得（3ターン）。味方全体の全属性耐性貫通+24%
  必殺技      結界を展開（2ターン）。敵全体に最大HP30%分のダメージ
              結界中は敵の被ダメージ+30%、味方の攻撃後に付加ダメージ
  天賦        自分以外の味方が必殺技を発動した後、追加攻撃（敵全体に最大HP18%分）
              味方1人につき1回。トリビーの必殺技で回数がリセットされる
  追加能力    壁の外の子羊  : 追加攻撃後、与ダメージ+72%（最大3層、3ターン）
              羽の生えたガラス玉: 結界中、最大HPが味方全体の最大HP合計の9%分アップ
              分かれ道の傍の小石: 戦闘開始時EP+30、味方の攻撃で命中1体につきEP+1.5
  秘技        戦闘開始時に「神の啓示」を獲得
  E1          結界の付加ダメージを与えた時、引き金の攻撃の総ダメージ24%分の確定ダメージ

「神の啓示」と「結界」はどちらも “トリビーのターンが回るたびに継続時間-1” なので、
バフの owner をトリビー自身にして持続を管理する（味方や敵が持っていても減る主体は本人）。
"""

from core.context import adjacent_targets
from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.damage import ADDITIONAL, BASIC, FOLLOW_UP, TRUE, ULTIMATE
from core.engine import (Buff, BattleContext, Character, current_max_hp,
                         has_buff)
from core.stats import Stats, character_layer
from characters.common import build_character
from gear.light_cones import LightCone

# ============================================================
# 倍率・削靭値
# ============================================================
# 倍率は軌跡レベル最大時の値（通常攻撃 Lv.6、戦闘スキル・必殺技・天賦 Lv.10）。
# ---- 倍率（最大HPに対する割合）----
MULT_ULT = 0.30            # 必殺技: 敵全体へ
MULT_ADDITIONAL = 0.12     # 結界の付加ダメージ
MULT_FOLLOWUP = 0.18       # 天賦の追加攻撃: 敵全体へ
MULT_BASIC = 0.30     # 通常攻撃（拡散）主対象
MULT_BASIC_ADJ = 0.15      # 通常攻撃（拡散）隣接

# ---- バフ ----
REVELATION_RES_PEN = 0.24     # 神の啓示: 全属性耐性貫通
REVELATION_TURNS = 3
ZONE_DMG_TAKEN = 0.30         # 結界: 敵の被ダメージ増加
ZONE_TURNS = 2
GLASS_BEAD_HP_PCT = 0.09      # 羽の生えたガラス玉: 味方全体の最大HP合計に対する割合
LAMB_DMG_BONUS = 0.72         # 壁の外の子羊: 与ダメージ
LAMB_MAX_STACKS = 3
LAMB_TURNS = 3

# ---- EP ----
PEBBLE_START_EP = 30          # 分かれ道の傍の小石: 戦闘開始時
PEBBLE_EP_PER_HIT = 1.5       # 味方の攻撃で命中1体につき

# ---- 削靭値 ----
TOUGHNESS_BASIC = 10          # 通常攻撃 単体
TOUGHNESS_BASIC_ADJ = 5       # 通常攻撃 隣接
TOUGHNESS_ULT = 20            # 必殺技
TOUGHNESS_FOLLOWUP = 5        # 天賦の追加攻撃

# ---- EP ----
ULT_ENERGY_COST = 120         # 必殺技の消費EP
FOLLOWUP_ENERGY_GAIN = 5      # 天賦の追加攻撃によるEP回復

# ---- 凸 ----
E1_TRUE_DMG_PCT = 0.24        # E1: 引き金の攻撃の総ダメージに対する割合

REVELATION_SOURCE = "Numinosity"
ZONE_SOURCE = "Zone#Tribbie"
LAMB_SOURCE = "Lamb Outside the Wall..."


# ============================================================
# 補助
# ============================================================

def scaling_stat(actor) -> float:
    """ダメージの参照ステータス。トリビーは最大HP参照（結界中はバフ込みで増える）。"""
    return current_max_hp(actor)


def zone_active(actor) -> bool:
    """結界が展開中か。結界の持続はトリビー自身が持つバフで管理する。"""
    return has_buff(actor, ZONE_SOURCE)


def _grant_revelation(actor, ctx: BattleContext):
    """
    神の啓示: 味方全体に全属性耐性貫通+24%。
    継続時間はトリビーのターン開始時に減るので、owner をトリビー、tick_timing を turn_start にする。
    既に付いている場合は貼り直す（重複させない）。
    """
    for ally in ctx.party.members:
        ctx.refresh_buff(ally, Buff(name=REVELATION_SOURCE, duration=REVELATION_TURNS, stats=Stats(res_pen=REVELATION_RES_PEN), tick_timing="turn_start", owner=actor))


def _apply_zone_to_enemies(actor, ctx: BattleContext):
    """結界の被ダメージ増加を、現在の敵全体に付与する。"""
    for enemy in ctx.enemies:
        if not enemy.alive:
            continue
        ctx.refresh_buff(enemy, Buff(name=ZONE_SOURCE, duration=ZONE_TURNS, stats=Stats(dmg_taken_pct=ZONE_DMG_TAKEN), tick_timing="turn_start", owner=actor))


# ============================================================
# 行動
# ============================================================

def tribbie_basic(actor, ctx: BattleContext):
    """通常攻撃（拡散）。主対象と隣接に量子ダメージ。SP+1。"""
    alive = [e for e in ctx.enemies if e.alive]
    # 主対象 + 隣接。既定の主対象は先頭3体の中央（2体目。1体なら先頭）なので、
    # 3体以上いれば3体に当たる（セイバーの戦闘スキルと同じ既定）。
    # attack_target を探索する設定なら主対象を選べ、隣接は生存者の並びで決まる
    default = alive[min(1, len(alive) - 1)] if alive else None
    primary = ctx.choose_unit(ATTACK_TARGET, actor, alive, default, action="basic")
    targets = adjacent_targets(primary, alive) if primary is not None else []
    hp = scaling_stat(actor)

    hit, damages = [], []
    for i, t in enumerate(targets):
        if not t.alive:   # 撃破の連鎖で先に倒れた敵は殴らない
            continue
        pct = MULT_BASIC if i == 0 else MULT_BASIC_ADJ
        dmg = round(ctx.compute_damage(actor, t, hp * pct, types={BASIC}), 1)
        hit.append(t)
        damages.append(dmg)
        ctx.deal_damage(t, dmg, types={BASIC}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_BASIC if i == 0 else TOUGHNESS_BASIC_ADJ, actor)
    targets = hit

    ctx.party.use_basic()
    return targets, damages


def tribbie_skill(actor, ctx: BattleContext):
    """戦闘スキル。攻撃はせず、神の啓示を獲得して味方全体に耐性貫通を配る。SP-1。"""
    _grant_revelation(actor, ctx)
    ctx.party.use_skill()
    return [], []


def tribbie_ultimate(actor, ctx: BattleContext):
    """
    必殺技。結界を展開し、敵全体に最大HP30%分のダメージ。
    結界中はトリビーの最大HPが味方全体の最大HP合計の9%分アップするので、
    先に結界のバフを付けてからダメージを計算する。
    天賦の追加攻撃の使用回数もここでリセットされる。
    """
    # 羽の生えたガラス玉: 結界の持続管理も兼ねてトリビー自身に付ける
    party_total_hp = sum(current_max_hp(c) for c in ctx.party.members if c.alive)
    ctx.refresh_buff(actor, Buff(name=ZONE_SOURCE, duration=ZONE_TURNS, stats=Stats(hp_flat=party_total_hp * GLASS_BEAD_HP_PCT), tick_timing="turn_start", owner=actor))
    _apply_zone_to_enemies(actor, ctx)

    # 天賦の追加攻撃の回数をリセット
    actor.custom_state["followup_used"] = set()

    hp = scaling_stat(actor)
    targets = [e for e in ctx.enemies if e.alive]
    hit, damages = [], []
    for t in targets:
        if not t.alive:
            continue
        dmg = round(ctx.compute_damage(actor, t, hp * MULT_ULT, types={ULTIMATE}), 1)
        hit.append(t)
        damages.append(dmg)
        ctx.deal_damage(t, dmg, types={ULTIMATE}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_ULT, actor)
    targets = hit

    return targets, damages


def _followup_attack(actor, ctx: BattleContext):
    """天賦の追加攻撃の中身。敵全体に最大HP18%分のダメージ。"""
    hp = scaling_stat(actor)
    targets = [e for e in ctx.enemies if e.alive]
    hit, damages = [], []
    for t in targets:
        if not t.alive:
            continue
        dmg = round(ctx.compute_damage(actor, t, hp * MULT_FOLLOWUP, types={FOLLOW_UP}), 1)
        hit.append(t)
        damages.append(dmg)
        ctx.deal_damage(t, dmg, types={FOLLOW_UP}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_FOLLOWUP, actor)
    return hit, damages


# ============================================================
# フック
# ============================================================

def tribbie_on_battle_start(actor, ctx: BattleContext):
    """分かれ道の傍の小石: 戦闘開始時にEP+30。状態も初期化する。"""
    from core.engine import add_energy_flat
    actor.custom_state.setdefault("followup_used", set())
    add_energy_flat(actor, PEBBLE_START_EP, True, ctx=ctx)


def tribbie_on_technique(actor, ctx: BattleContext):
    """秘技: 戦闘に入る時に神の啓示を獲得する。"""
    _grant_revelation(actor, ctx)


def tribbie_on_wave_start(actor, ctx: BattleContext):
    """結界が続いている間に次のウェーブが来たら、新しい敵にも被ダメージ増加を付ける。"""
    if zone_active(actor):
        _apply_zone_to_enemies(actor, ctx)


def tribbie_on_ally_ultimate(actor, ctx: BattleContext, caster=None):
    """
    天賦: 自分以外の味方が必殺技を発動した後、追加攻撃を行う。
    味方1人につき1回で、トリビーの必殺技でリセットされる。
    """
    if caster is None or caster is actor or not actor.alive:
        return
    used = actor.custom_state.setdefault("followup_used", set())
    if caster.name in used:
        return
    used.add(caster.name)

    ctx.follow_up_attack(actor, _followup_attack, action="follow_up",
                         energy_gain=FOLLOWUP_ENERGY_GAIN)


def tribbie_on_after_follow_up(actor, ctx: BattleContext, action=None):
    """
    壁の外の子羊: 追加攻撃後、与ダメージ+72%（最大3層、3ターン）
    層は1つの残りターンを共有する。層を得るたびに層数+1（上限3）、残りターンを3に戻す。
    追加攻撃の実行後に付くので、その追加攻撃自身には乗らない。
    """
    lamb = next((b for b in actor.buffs if b.name == LAMB_SOURCE), None)
    if lamb is None:
        ctx.apply_buff(actor, Buff(name=LAMB_SOURCE, duration=LAMB_TURNS, stats=Stats(dmg_pct=LAMB_DMG_BONUS), tick_timing="turn_end", owner=actor))
    else:
        lamb.stacks = min(lamb.stacks + 1, LAMB_MAX_STACKS)
        lamb.renew(LAMB_TURNS)   # 付け直したターンは数えない


def tribbie_on_ally_attack(actor, ctx: BattleContext, attack=None):
    """
    結界の付加ダメージと、分かれ道の傍の小石のEP回復。

    付加ダメージ: 命中した敵の数だけ発生し、いずれも残りHPが最も高い敵に飛ぶ。
                  トリビー自身の攻撃も対象になる。
                  付加ダメージ自体は攻撃ではないので、これ以上連鎖しない。
    E1:           付加ダメージを与えた後、引き金の攻撃の総ダメージ24%分の確定ダメージ。
                  基数は攻撃ダメージのみで、確定ダメージは含まない。
    EP回復:       トリビー以外の味方の攻撃のとき、命中1体につきEP+1.5。
    """
    if attack is None or not actor.alive:
        return

    from core.engine import add_energy_flat, notify_energy_changed

    if zone_active(actor):
        hit_enemies = [t for t in attack.targets if getattr(t, "alive", False)]
        if hit_enemies:
            top = max(hit_enemies, key=lambda e: e.hp)
            hp = scaling_stat(actor)
            add_dmg = round(ctx.compute_damage(actor, top, hp * MULT_ADDITIONAL,
                                               types={ADDITIONAL}), 1)
            # 付加・確定ダメージは、引き金になった攻撃の攻撃者に帰属する。
            # ダメージの計算自体はトリビーのステータス基準（compute_damage の
            # 第1引数は actor のまま）だが、撃破EPは引き金を引いた側が受け取る。
            # 途中で top が倒れたら残りは撃たない（死体撃ちをしない）。
            for _ in range(attack.hit_count):
                if not top.alive:
                    break
                ctx.deal_damage(top, add_dmg, types={ADDITIONAL}, attacker=attack.attacker)

            if actor.eidolon >= 1 and top.alive:
                ctx.deal_damage(top, round(attack.total_damage * E1_TRUE_DMG_PCT, 1),
                                types={TRUE}, attacker=attack.attacker)

    if attack.attacker is not actor:
        # add_energy_flat が ctx 経由で on_energy_changed を発火する
        add_energy_flat(actor, PEBBLE_EP_PER_HIT * attack.hit_count, True, ctx=ctx)


# ============================================================
# 行動方針
# ============================================================

def tribbie_action_policy(actor, party, ctx=None):
    """
    神の啓示が残っていれば通常攻撃、切れていればスキルで貼り直す。
    SPが無い場合は通常攻撃。
    """
    has_revelation = has_buff(actor, REVELATION_SOURCE)
    if has_revelation or not party.can_use_skill():
        return "basic"
    return "skill"


# ============================================================
# ステータス
# ============================================================

# キャラ素の値（Lv.80 突破後）
TRIBBIE_CHARACTER = character_layer(
    base_hp=1047,
    base_atk=524,
    base_def=728,
    base_spd=96,
)

# 軌跡のステータスボーナス（全解放合計）
TRIBBIE_TRACES = Stats(
    crit_dmg=0.373,
    crit_rate=0.12,
    hp_pct=0.10,
)


# ============================================================
# ファクトリ
# ============================================================

# 複数が同時にEP満タンになったときの既定の順番（大きいほど先）。
# トリビー。バフ役なので、同時に満タンになったら真っ先に撃って
# 後続の必殺技に結界と与ダメージアップを乗せる。
# 既定値を決めるだけで、台本はこれを無視して指名できる。
ULTIMATE_PRIORITY = 4


def tribbie(relics=None, ornament=None, light_cone: LightCone | None = None, substats=None,
            eidolon: int = 1, use_technique: bool = True) -> Character:
    """
    トリビー（量子・同諧）。全ての攻撃がHP参照。

    substats: 遺物のメイン/サブステータスの厳選値（gear/substats.py 参照）
    eidolon: 既定は1凸（E1の確定ダメージまで実装済み）
    use_technique: 秘技を使って戦闘開始時に神の啓示を得るか
    """
    return build_character(
        name="Tribbie",
        element="quantum",
        path="harmony",
        base=TRIBBIE_CHARACTER,
        traces=TRIBBIE_TRACES,
        max_energy=ULT_ENERGY_COST,
        relics=relics,
        ornament=ornament,
        light_cone=light_cone,
        substats=substats,
        eidolon=eidolon,
        use_technique=use_technique,
        kit={
            "basic":            tribbie_basic,
            "skill":            tribbie_skill,
            "ultimate":         tribbie_ultimate,
            "on_battle_start":  tribbie_on_battle_start,
            "on_technique":     tribbie_on_technique,
            "on_wave_start":    tribbie_on_wave_start,
            "on_ally_ultimate": tribbie_on_ally_ultimate,
            "on_after_follow_up": tribbie_on_after_follow_up,
            "on_ally_attack":   tribbie_on_ally_attack,
        },
        action_policy=tribbie_action_policy,
    
        ultimate_priority=ULTIMATE_PRIORITY,
    )
