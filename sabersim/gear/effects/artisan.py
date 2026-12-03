"""
神業を探求する名匠（4セット）。

  (2) 最大HP+12%
  (4) 装備キャラが防御力ダウン状態の敵に与える会心ダメージ+28%。
      装備キャラが敵に防御力ダウン状態を付与した後、味方全体が「助燃」を獲得する（2ターン継続、累積しない）。
      「助燃」を持つ味方の与ダメージ+15%。
      この効果は装備キャラが攻撃を行った後に再度発動できる。

「再度発動できる」状態を持つので、カタログではなくここに置く。

実装上の読み替え:
- 防御力ダウン状態 = 敵の効果のうち stats.def_pct が負のものがある状態。
  エンジンの Buff にはバフ/デバフの区別が無いので、数値で判定する。
- 「付与した後」は on_debuff_inflicted（付与者 = Buff.source、無ければ Buff.owner）で拾う。
- 発動すると次に装備キャラの攻撃が終わるまで再発動しない。1回の攻撃で複数の敵に
  防御力ダウンを付けても「助燃」の付与は1回になる。
- 「助燃」は各味方が自分のターンで残りターンを減らす（owner=None）。
"""

from core.engine import Buff
from core.stats import Stats
from gear.relic_sets import RelicSet

CRIT_DMG_VS_DEF_DOWN = 0.28
KINDLING_DMG = 0.15
KINDLING_TURNS = 2
KINDLING_SOURCE = "助燃"

_READY_KEY = "artisan_ready"


def is_def_down(enemy) -> bool:
    """敵が防御力ダウン状態か。"""
    return any(b.stats is not None and b.stats.def_pct < 0
               for b in getattr(enemy, "buffs", ()))


def _on_battle_start(character, ctx):
    character.custom_state[_READY_KEY] = True


def _crit_dmg_vs_target(character, ctx, target=None, types=None) -> float:
    return CRIT_DMG_VS_DEF_DOWN if target is not None and is_def_down(target) else 0.0


def _on_debuff_inflicted(character, ctx, target=None, buff=None):
    if buff is None or buff.stats is None or buff.stats.def_pct >= 0:
        return
    if not character.custom_state.get(_READY_KEY, True):
        return
    character.custom_state[_READY_KEY] = False
    for ally in ctx.party.members:
        if ally.alive:
            ctx.refresh_buff(ally, Buff(name=KINDLING_SOURCE, duration=KINDLING_TURNS,
                                        stats=Stats(dmg_pct=KINDLING_DMG)))


def _on_ally_attack(character, ctx, attack=None):
    if attack is not None and attack.attacker is character:
        character.custom_state[_READY_KEY] = True


ARTISAN_4PC = RelicSet(
    name="神業を探求する名匠4",
    stats=Stats(hp_pct=0.12),
    hooks={
        "on_battle_start":     _on_battle_start,
        "crit_dmg_vs_target":  _crit_dmg_vs_target,
        "on_debuff_inflicted": _on_debuff_inflicted,
        "on_ally_attack":      _on_ally_attack,
    },
)
