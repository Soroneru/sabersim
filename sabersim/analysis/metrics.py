"""
指標層。1戦闘の結果を、台帳に「1構成=1行」で載るスカラーへ畳む。

集計元は保存したCSVではなく BattleResult（メモリ上）。ファイルの読み直しに
依存させない。CSV は人が読むための整形済みの表であって、指標の一次情報源にすると
書式を変えた瞬間に例外も出さずに壊れる。

指標は2種類に分かれる。混ぜないこと。

  目的関数   outcome / elapsed_av / enemy_hp_removed の3つだけ。
             順位付けは rank_key() が持つ。
  診断量     残り全部。方向も単調性も持たない読み物で、順位付けには使わない。
             「なぜその順位になったか」を log_analyzer を開かずに読むためにある。

ここは読むだけで、状態も乱数も触らない（ARCHITECTURE §6-5）。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields

# "Saber[2446.5/3234.5]" / "Huohuo[0/5259.1,ko]"
_ALLY_HP_RE = re.compile(r"^(?P<name>.+?)\[(?P<cur>-?[\d.]+)/(?P<max>-?[\d.]+)(?P<ko>,ko)?\]$")
# "Enemy_2:4544.4(additional)"
_EXTRA_RE = re.compile(r"^(?P<target>[^:]+):(?P<amount>-?[\d.]+)\((?P<kind>[^()]+)\)$")
# "Huohuo:1820.5"
_HEALING_RE = re.compile(r"^(?P<name>.+):(?P<amount>-?[\d.]+)$")

# 敵の行動と、行動者を持たない副作用の行。味方の行動を数えるときに除く。
ENEMY_ACTIONS = frozenset({"enemy_attack"})
SYSTEM_ACTIONS = frozenset({"wave_start", "weakness_break", "countdown_expire",
                            "knocked_out", "revive"})


def _split(text) -> list:
    """カンマ区切りを、空要素を落として分解する。"""
    if text is None:
        return []
    return [s for s in (p.strip() for p in str(text).split(",")) if s]


def _to_float(text, default=0.0) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def _to_int(text, default=0) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class BattleMetrics:
    """
    1戦闘ぶんの指標。全てスカラー。

    キャラ別の分解（誰が何ダメージ出したか）と時系列（AVに対する累積の推移）は
    ここに入れない。列数が編成に依存して台帳の列が揃わなくなるため。
    どちらも1戦闘の診断なので log_analyzer.py の領分。
    """

    # ---- 決着 ----
    outcome: str            # "victory" / "timeout" / "defeat"
    elapsed_av: float       # 決着時点の経過行動値（生値。ペナルティを混ぜない）
    waves_cleared: int
    total_waves: int
    rows: int               # ログの行数

    # ---- 進捗 ----
    enemy_hp_removed: float  # 敵から実際に削ったHPの合計（オーバーキルを含まない）
    enemy_hp_total: float    # 全ウェーブの敵の開始時HPの合計
    progress: float          # removed / total（0〜1）

    # ---- 火力 ----
    damage_dealt: float      # ログ上の総ダメージ。残HPを超えた分も含む
    overkill: float          # damage_dealt - enemy_hp_removed

    # ---- 行動 ----
    basic_count: int
    skill_count: int
    enhanced_basic_count: int
    ultimate_count: int
    follow_up_count: int
    break_count: int         # 弱点撃破の回数
    enemy_turn_count: int    # 敵の攻撃回数

    # ---- 資源 ----
    sp_min: int
    sp_end: int

    # ---- 耐久 ----
    ally_min_hp_ratio: float  # 全味方・全行を通じた残HP割合の最小値
    deaths: int               # 一度でも戦闘不能になった味方の数
    total_healing: float      # 回復量の合計（溢れた分は含まない）

    def to_row(self) -> dict:
        """台帳の1行にする。"""
        return asdict(self)


LEDGER_FIELDS = [f.name for f in fields(BattleMetrics)]


# ============================================================
# 順位付け
# ============================================================

def rank_key(metrics_or_result):
    """
    戦闘の優劣。**昇順で最小が最良**。

        勝利     (0, 撃破AV)          小さいほど良い
        非勝利   (1, -削ったHP)       削った量が多いほど良い

    勝利は非勝利に無条件で勝つ。倒し切れなかった戦闘どうしは
    「どれだけ勝利に近づいたか」で並べる。

    削ったHPを使い、ログ上の総ダメージ（damage_dealt）を使わないのは、
    残HPを超えた分（オーバーキル）が混ざると
    「最後の一撃が大きいだけの構成」が過大評価されるため。
    heal が溢れた分を回復量に数えないのと同じ理由。

    **この順序は枝刈りに直接は使えない。** enemy_hp_removed は
    「最大化 × 単調非減少」なので途中の値が下界にしかならず、上界が無い。
    分枝限定法の上界に使えるのは勝利した台本の撃破AVだけで、
    勝利の暫定解が出るまでは枝刈りが一切効かない（ARCHITECTURE §11）。
    """
    m = metrics_or_result
    outcome = m.outcome
    if outcome == "victory":
        return (0, m.elapsed_av)
    return (1, -_removed_of(m))


def _removed_of(m) -> float:
    """BattleMetrics と BattleResult のどちらでも削ったHPを取り出す。"""
    return float(getattr(m, "enemy_hp_removed", 0.0) or 0.0)


# ============================================================
# 集計
# ============================================================

def compute_metrics(result) -> BattleMetrics:
    """
    BattleResult から指標を計算する。

    enemy_hp_removed / enemy_hp_total だけは BattleResult が直接持つ値を使う。
    敵の最大HPはログのどの列にも現れず（enemy_state は残HPしか出さない）、
    倒し終えたウェーブは snapshot_state の対象から外れるので、
    削った量はログから復元できないため。それ以外は全て result.rows から数える。
    """
    rows = list(getattr(result, "rows", result) or [])

    damage_dealt = 0.0
    healing_total = 0.0
    action_counts = {}
    break_count = 0
    enemy_turn_count = 0
    sp_values = []
    min_hp_ratio = 1.0
    downed = set()

    for row in rows:
        action = str(row.get("action") or "")

        # ---- ダメージ（本体 + 付加・確定・持続）----
        for token in _split(row.get("damage")):
            damage_dealt += _to_float(token)
        for token in _split(row.get("extra_damage")):
            m = _EXTRA_RE.match(token)
            if m:
                damage_dealt += float(m.group("amount"))

        # ---- 回復 ----
        for token in _split(row.get("healing")):
            m = _HEALING_RE.match(token)
            if m:
                healing_total += float(m.group("amount"))

        # ---- 行動の内訳 ----
        if action in ENEMY_ACTIONS:
            enemy_turn_count += 1
        elif action == "weakness_break":
            break_count += 1
        elif action and action not in SYSTEM_ACTIONS:
            action_counts[action] = action_counts.get(action, 0) + 1

        # ---- SP ----
        sp = row.get("sp_after")
        if sp != "" and sp is not None:
            sp_values.append(_to_int(sp))

        # ---- 味方のHP ----
        for entry in str(row.get("ally_hp") or "").split("|"):
            entry = entry.strip()
            if not entry:
                continue
            m = _ALLY_HP_RE.match(entry)
            if not m:
                continue
            cur, hp_max = float(m.group("cur")), float(m.group("max"))
            if m.group("ko"):
                downed.add(m.group("name"))
            if hp_max > 0:
                min_hp_ratio = min(min_hp_ratio, cur / hp_max)

    hp_total = float(getattr(result, "enemy_hp_total", 0.0) or 0.0)
    hp_removed = float(getattr(result, "enemy_hp_removed", 0.0) or 0.0)

    return BattleMetrics(
        outcome=getattr(result, "outcome", ""),
        elapsed_av=float(getattr(result, "elapsed_av", 0.0) or 0.0),
        waves_cleared=int(getattr(result, "waves_cleared", 0) or 0),
        total_waves=int(getattr(result, "total_waves", 0) or 0),
        rows=len(rows),

        enemy_hp_removed=round(hp_removed, 1),
        enemy_hp_total=round(hp_total, 1),
        progress=round(hp_removed / hp_total, 6) if hp_total > 0 else 0.0,

        damage_dealt=round(damage_dealt, 1),
        overkill=round(damage_dealt - hp_removed, 1),

        basic_count=action_counts.get("basic", 0),
        skill_count=action_counts.get("skill", 0),
        enhanced_basic_count=action_counts.get("enhanced_basic", 0),
        ultimate_count=action_counts.get("ultimate", 0),
        follow_up_count=action_counts.get("follow_up", 0),
        break_count=break_count,
        enemy_turn_count=enemy_turn_count,

        sp_min=min(sp_values) if sp_values else 0,
        sp_end=sp_values[-1] if sp_values else 0,

        ally_min_hp_ratio=round(min_hp_ratio, 6),
        deaths=len(downed),
        total_healing=round(healing_total, 1),
    )
