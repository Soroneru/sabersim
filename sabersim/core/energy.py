"""
EP（必殺技エネルギー）の増減。

行動による回復、固定量の回復、上限を超えた分の保持、他者からの付与を扱う。
「誰がEPを得るか」だけを担当し、必殺技を撃つかどうかの判断は戦闘コンテキスト側にある。
"""

from core.entities import Character, Memosprite, current_energy_regen, fire_hooks


# ============================================================
# EP（必殺技エネルギー）
# ============================================================

# 行動ごとの基礎EP: (通常EP, 特殊EP)
#   通常EP: EP回復効率の影響を受ける
#   特殊EP: 回復効率の影響を受けない固定値
BASE_EP_GAIN = {
    "basic":          (20, 0),
    "enhanced_basic": (20, 0),
    "skill":          (30, 0),
    "ultimate":       (5, 0),   # 必殺技を撃つこと自体でも少量入る
    "hit_taken":      (5, 0),   # 被弾時。EP回復効率がかかる
    "enemy_defeated": (10, 0),  # 敵撃破ボーナス（仮値。実際は5〜15）
}


def gain_energy(character: Character, action_key: str, ctx=None) -> float:
    """
    行動によるEP回復。通常EPには回復効率が掛かり、特殊EPには掛からない。
    戻り値: 上限を超えた分（超過保持を持つキャラはそれを拾う）。

    ctx を渡すと on_energy_changed を発火する。EPの増加を条件にする効果
    （セイバーの即行動など）が拾えるよう、EPを動かす箇所では原則渡すこと。
    """
    if isinstance(character, Memosprite):
        return 0.0
    normal_ep, special_ep = character.energy_gain.get(action_key) or BASE_EP_GAIN[action_key]
    gain = normal_ep * current_energy_regen(character) + special_ep
    return _apply_energy(character, gain, ctx)


def add_energy_flat(character: Character, amount: float, apply_efficiency: bool = False,
                    ctx=None, *, count_as_recovery: bool = True) -> float:
    """
    テーブルに載らない特殊なEP回復（炉心共鳴のEP変換、凸効果の固定回復、光円錐の割合回復など）。
    これらは通常、回復効率の影響を受けないので apply_efficiency はデフォルトFalse。

    ctx を渡すと on_energy_changed を発火する（gain_energy と同じ）。
    """
    if isinstance(character, Memosprite):
        return 0.0
    gain = amount * (current_energy_regen(character) if apply_efficiency else 1.0)
    return _apply_energy(character, gain, ctx, count_as_recovery=count_as_recovery)


def _apply_energy(character: Character, gain: float, ctx=None, *,
                  count_as_recovery: bool = True) -> float:
    """EPを加算し、上限超過分を超過保持枠へ回す。戻り値は超過量。"""
    before = character.energy
    raw = before + gain
    character.energy = min(character.max_energy, raw)
    overflow = max(0.0, raw - character.max_energy)
    _route_overflow(character, overflow)
    if ctx is not None:
        recovered = character.energy - before
        if count_as_recovery and recovered > 0:
            ctx.notify_energy_recovered(character, recovered)
        notify_energy_changed(character, ctx)
    return overflow


def _route_overflow(character: Character, overflow: float):
    """
    超過EPを保持枠へ回す。custom_state["overflow_cap"] を持つキャラだけが対象
    （例: セイバーの湖の祝福）。持たないキャラは超過分を捨てる。
    """
    if overflow <= 0:
        return
    cap = character.custom_state.get("overflow_cap")
    if cap is None:
        return
    current = character.custom_state.get("overflow_energy", 0.0)
    character.custom_state["overflow_energy"] = min(cap, current + overflow)


def grant_energy(character: Character, amount: float, ctx, apply_efficiency: bool = False):
    """
    他者からEPを与える（Huohuoの必殺技、光円錐の等価交換など）。
    付与後にEP変化を通知するので、セイバーの即行動や必殺技の発動判定が走る。
    """
    if character is None or isinstance(character, Memosprite) or not character.alive or amount <= 0:
        return
    add_energy_flat(character, amount, apply_efficiency=apply_efficiency, ctx=ctx)


def notify_energy_changed(character: Character, ctx):
    """
    EPの変化をキャラ固有フックに通知する。
    味方からのEP回復でセイバーの即行動が誘発される、といったケースで使う。
    """
    fire_hooks(character, "on_energy_changed", ctx)
