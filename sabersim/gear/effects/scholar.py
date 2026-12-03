"""
知識の海に溺れる学者（4セット）。

  (2) 会心率+8%
  (4) 戦闘スキルと必殺技のダメージ+20%。
      必殺技を発動した後、次の1回の戦闘スキルまたは必殺技のダメージがさらに+25%。

「次の1回だけ」という状態を持つので、カタログではなくここに置く。
状態は装備キャラの custom_state に、このセット専用のキーで持たせる。
"""

from core.damage import SKILL, ULTIMATE
from core.engine import PERMANENT, Buff
from core.stats import Stats
from gear.relic_sets import RelicSet

SKILL_ULT_DMG = 0.20      # (4) スキル・必殺技のダメージアップ（常時）
CHARGED_BONUS = 0.25      # 必殺技後の次の1回に乗る追加分

_READY_KEY = "scholar_charged"
_SOURCE = "知識の海に溺れる学者#charged"


def _on_battle_start(character, ctx):
    """常時分（スキル・必殺技ダメージ+20%）を貼る。"""
    character.custom_state[_READY_KEY] = False
    for stat in ("dmg_skill", "dmg_ultimate"):
        ctx.refresh_buff(character, Buff(name=f"知識の海に溺れる学者#{stat}", duration=PERMANENT, stats=Stats(**{stat: SKILL_ULT_DMG}), tick_timing="turn_end", owner=character))


def _charge(character, ctx):
    """必殺技後、次の1回のスキル/必殺技に乗る追加分を用意する。"""
    character.custom_state[_READY_KEY] = True
    for stat in ("dmg_skill", "dmg_ultimate"):
        ctx.refresh_buff(character, Buff(name=f"知識の海に溺れる学者#{stat}", duration=PERMANENT, stats=Stats(**{stat: SKILL_ULT_DMG + CHARGED_BONUS}), tick_timing="turn_end", owner=character))


def _consume(character, ctx, attack=None):
    """スキルまたは必殺技を撃ったら追加分を使い切る。"""
    if attack is None or attack.attacker is not character:
        return
    if not character.custom_state.get(_READY_KEY):
        return
    if not (attack.types & {SKILL, ULTIMATE}):
        return
    character.custom_state[_READY_KEY] = False
    for stat in ("dmg_skill", "dmg_ultimate"):
        ctx.refresh_buff(character, Buff(name=f"知識の海に溺れる学者#{stat}", duration=PERMANENT, stats=Stats(**{stat: SKILL_ULT_DMG}), tick_timing="turn_end", owner=character))


def _on_after_ultimate(character, ctx):
    # 必殺技自身は追加分を受けたうえで、その後に次の1回分を用意する
    _charge(character, ctx)


SCHOLAR_4PC = RelicSet(
    name="知識の海に溺れる学者4",
    stats=Stats(crit_rate=0.08),
    hooks={
        "on_battle_start":   _on_battle_start,
        "on_ally_attack":    _consume,
        "on_after_ultimate": _on_after_ultimate,
    },
)
