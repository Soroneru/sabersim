"""
遺物セット効果の定義。

ここに書くのは「セット効果そのもの」だけで、メイン/サブステータスの厳選値は含めない。
厳選値は gear/substats.py に別に置き、StatSources の substats レイヤーに入る。
分けている理由は、この2つが独立に差し替わるため。同じ鷹4を攻撃力型とHP型で
比べたいとき、セット効果の定義を触らずに厳選値だけを差し替えられる。

各セットは2つの部分からなる。
  stats: 常時発動する数値（属性ダメージ、会心率など）
  hooks: 条件付き効果（「必殺技後に行動順25%前倒し」など）

状態を持つセット効果（スタックを溜める、次の1回だけ強化するなど）は
このカタログには置かず、gear/effects/ に1セット1ファイルで実装する。
"""

from dataclasses import dataclass, field

from core.engine import PERMANENT, Buff
from core.stats import Stats, final_spd


@dataclass
class RelicSet:
    name: str
    stats: Stats = field(default_factory=Stats)
    hooks: dict = field(default_factory=dict)


# ============================================================
# トンネル遺物（4部位）
# ============================================================

HAWK_ADVANCE_PCT = 0.25


def _hawk_on_after_ultimate(character, ctx):
    """昼夜の狭間を翔ける鷹4セット: 必殺技発動後、行動順25%前倒し。"""
    ctx.advance_action(character, HAWK_ADVANCE_PCT)


# (2) 風属性ダメージ+10% /(4) 必殺技発動後に行動順25%前倒し
# 属性ダメージは属性ごとの枠に入るので、風以外のキャラが装備しても乗らない。
HAWK_4PC = RelicSet(
    name="昼夜の狭間を翔ける鷹4",
    stats=Stats(dmg_wind=0.10),
    hooks={"on_after_ultimate": _hawk_on_after_ultimate},
)

# (2) 会心ダメージ+16% /(4) 必殺技時に攻撃力+48%（条件付きなので未実装）
CAPTAIN_4PC = RelicSet(
    name="荒海を越える船長4",
    stats=Stats(crit_dmg=0.16),
)


# ============================================================
# 次元界オーナメント（2部位）
# ============================================================

SALSOTTO = RelicSet(name="自転が止まったサルソット", stats=Stats(crit_rate=0.08))
VONWACQ_ART = RelicSet(name="奇想天外のバナダイス", stats=Stats(crit_dmg=0.16))
GLAMOTH = RelicSet(name="蒼穹戦線グラモス", stats=Stats(spd_pct=0.06))

VONWACQ_SPD_THRESHOLD = 120
VONWACQ_ADVANCE_PCT = 0.40


def _vonwacq_on_battle_start(character, ctx):
    """生命のウェンワーク: 速度120以上なら、戦闘に入る時に行動順40%前倒し。"""
    if final_spd(character) >= VONWACQ_SPD_THRESHOLD:
        ctx.advance_action(character, VONWACQ_ADVANCE_PCT)


SPRIGHTLY_VONWACQ = RelicSet(
    name="生命のウェンワーク",
    stats=Stats(energy_regen=0.05),
    hooks={"on_battle_start": _vonwacq_on_battle_start},
)


# ---- 海に沈んだルサカ ----
# 装備キャラのEP回復効率+5%。装備キャラがパーティの1枠目でなければ、
# 1枠目のキャラの攻撃力+12%。複数人が装備しても名前が同じなので重ならない。
LUSHAKA_ATK_PCT = 0.12
LUSHAKA_SOURCE = "海に沈んだルサカ"


def _lushaka_on_battle_start(character, ctx):
    members = ctx.party.members
    if not members or members[0] is character:
        return
    ctx.refresh_buff(members[0], Buff(name=LUSHAKA_SOURCE, duration=PERMANENT,
                                      stats=Stats(atk_pct=LUSHAKA_ATK_PCT)))


LUSHAKA = RelicSet(
    name="海に沈んだルサカ",
    stats=Stats(energy_regen=0.05),
    hooks={"on_battle_start": _lushaka_on_battle_start},
)


# ---- 宇宙生命科学研究院 ----
# 戦闘に入る時、最大EPが200以上なら、超過分1につき与ダメージ+0.2%（最大+32%）。
# 判定は戦闘に入る時の1回だけなので、その時点の最大EPで固定する。
INSTITUTE_EP_THRESHOLD = 200
INSTITUTE_DMG_PER_EP = 0.002
INSTITUTE_DMG_CAP = 0.32
INSTITUTE_SOURCE = "宇宙生命科学研究院"


def institute_dmg_bonus(max_energy: float) -> float:
    excess = max(0.0, max_energy - INSTITUTE_EP_THRESHOLD)
    return min(INSTITUTE_DMG_CAP, excess * INSTITUTE_DMG_PER_EP)


def _institute_on_battle_start(character, ctx):
    bonus = institute_dmg_bonus(character.max_energy)
    if bonus <= 0:
        return
    ctx.refresh_buff(character, Buff(name=INSTITUTE_SOURCE, duration=PERMANENT,
                                     stats=Stats(dmg_pct=bonus)))


SPACE_LIFE_INSTITUTE = RelicSet(
    name="宇宙生命科学研究院",
    hooks={"on_battle_start": _institute_on_battle_start},
)
