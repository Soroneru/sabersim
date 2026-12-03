"""
セイバーの行動方針のバリエーション。

セイバーは「強化通常を先に撃つか、必殺技を先に撃つか」で行動値の消費が変わる。
どちらが速く倒せるかは編成と敵の靭性次第なので、両方を比較できるようにしておく。
"""

from core.policies import ScriptedPlan  # noqa: F401  決め打ちシーケンスを組む場合に使う


def ultimate_asap(character, ctx) -> bool:
    """EPが満タンになり次第、強化通常より必殺技を優先する。"""
    return True


def hold_for_enhanced_basic(character, ctx) -> bool:
    """強化通常が撃てる間は必殺技を保留する（キットの既定と同じ挙動）。"""
    return not character.custom_state.get("enhanced_basic_ready")


# 比較対象の一覧。最適化ループはこれを回せばよい
ULTIMATE_POLICIES = {
    "即撃ち": ultimate_asap,
    "強化通常優先": hold_for_enhanced_basic,
}
