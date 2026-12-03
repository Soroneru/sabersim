"""
戦闘エンジンの公開窓口。

キットや装備は、内部がどのファイルに分かれているかを知る必要がないので、
すべてここから import する。実体は以下に分かれている。

  core/entities.py   キャラ・敵・パーティなどのデータ構造とバフの継続管理
  core/energy.py     EPの増減
  core/context.py    キットから戦況を操作するための窓口（BattleContext）
  core/simulation.py 戦闘ループと勝敗判定
"""

from core.entities import (
    AP_THRESHOLD, BREAK_DELAY_PCT, ACTION_DAMAGE_TYPES,
    Buff, PERMANENT, tick_buffs, has_buff, buff_stacks, format_buffs,
    Character, Memosprite, Enemy, Party, AttackResult, Countdown, TurnKind, TurnPhase, TurnState,
    current_spd, current_max_hp, hp_ratio, current_energy_regen,
    collect_hooks, fire_hooks,
)
from core.energy import (
    BASE_EP_GAIN, gain_energy, add_energy_flat, grant_energy, notify_energy_changed,
)
from core.stats import current_aggro
from core.context import (
    BattleContext, choose_enemy_target, choose_player_target, default_resolve,
    TAUNT_KEY, TAUNT_SOURCE,
)
from core.simulation import (
    LOG_FIELDS, BattleResult, normalize_waves, run_simulation,
)

__all__ = [
    "AP_THRESHOLD", "BREAK_DELAY_PCT", "ACTION_DAMAGE_TYPES",
    "Buff", "PERMANENT", "tick_buffs", "has_buff", "buff_stacks", "format_buffs",
    "Character", "Memosprite", "Enemy", "Party", "AttackResult", "Countdown",
    "TurnKind", "TurnPhase", "TurnState",
    "current_spd", "current_max_hp", "hp_ratio", "current_energy_regen", "current_aggro",
    "collect_hooks", "fire_hooks",
    "BASE_EP_GAIN", "gain_energy", "add_energy_flat", "grant_energy",
    "notify_energy_changed",
    "BattleContext", "choose_enemy_target", "choose_player_target", "default_resolve",
    "TAUNT_KEY", "TAUNT_SOURCE",
    "LOG_FIELDS", "BattleResult", "normalize_waves", "run_simulation",
]
