"""
分析層。1戦闘の結果を読み、比較のためのスカラーに畳む。

依存は analysis/ -> core/ の一方向。characters/ と gear/ は import しない
（指標はキャラの中身を知らなくても計算できる。知る必要が出たら設計が壊れている）。
matplotlib のような描画の依存も持たない。器（台帳・sweep）から呼ぶため。

外から import するのはここだけ。
"""

from analysis.closure import (BurstCache, BurstObservation, BurstResult,
                              BurstSearch, SnapPlan, best_burst,
                              install_snap_hook, leaf_rank, priority_burst,
                              remaining_hp, replay_burst, state_diff,
                              state_key)
from analysis.metrics import (BattleMetrics, LEDGER_FIELDS, compute_metrics,
                              rank_key)

__all__ = ["BattleMetrics", "LEDGER_FIELDS", "compute_metrics", "rank_key",
           "BurstCache", "BurstObservation", "BurstResult", "BurstSearch",
           "SnapPlan", "best_burst", "install_snap_hook", "leaf_rank",
           "priority_burst", "remaining_hp", "replay_burst", "state_diff",
           "state_key"]
