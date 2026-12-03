"""
台本探索で「その決定点に何が選べたか」を返す表。

なぜコンテンツ層に置くのか
--------------------------
合法手はキットの知識であって、エンジンの知識ではない。
`core/policies.py` の `generic_action_options` はキットのキーとSPしか見られないので、
以下のような手を「選べる」と誤って提示してしまう。

  - Mortenax Blade の戦闘スキル
      `party.use_skill()` を呼ばない（SPを消費しない）ので `can_use_skill()` では弾けない。
      本来の条件は「結界展開中（無量忿怒）かつ HP が1超」。
  - セイバーの強化通常
      `saber_enhanced_basic` は `enhanced_basic_ready` を確認しないので、
      条件を満たさなくても呼べば通ってしまう。

どちらもエンジンは弾いてくれない。探索が不正な台本を「速い台本」として
拾ってしまうため、合法性はここで閉じる。

使い方（実行スクリプト層から）
------------------------------
    from core.policies import Plan
    from characters.plan_options import action_options

    plan = Plan(script, options_fn=action_options)
    plan.attach(party)

選択肢の順序について
--------------------
先頭を「そのキャラ本来の方針が選ぶ手」に揃えてある。
ビームサーチが同点の枝を安定した順序で並べられるようにするため。

置き換え（replace）の扱い
-------------------------
原作では、条件が揃うと通常攻撃そのものが強化通常に差し替わる。
「素の通常攻撃」は選べなくなるので、選択肢からも外す。
分岐が減るぶん探索も軽くなる。
"""

from characters.mortenax_blade_kit import in_fury
from characters.trailblazer_remembrance_kit import trailblazer_remembrance_options
from core.policies import generic_action_options


# ============================================================
# キャラごとの合法手
# ============================================================

def saber_options(actor, party, ctx=None) -> list:
    """
    セイバー。
      強化通常が待っている間は、通常攻撃が強化通常に差し替わる（素の basic は選べない）。
      強化通常が待っている間は強化通常で確定。スキルには回せない。
    """
    if actor.custom_state.get("enhanced_basic_ready"):
        return ["enhanced_basic"]
    if party.can_use_skill():
        return ["skill", "basic"]
    return ["basic"]


def mortenax_blade_options(actor, party, ctx=None) -> list:
    """
    Mortenax Blade。
      結界の外では通常攻撃しかできない（分岐なし）。
      結界中は通常攻撃が強化通常に差し替わり、戦闘スキルはHPが1超のときだけ選べる。
      戦闘スキルはSPを消費しないので、SP残量は条件にならない。
    """
    if not in_fury(actor):
        return ["basic"]
    options = []
    if actor.hp > 1:
        options.append("skill")
    options.append("enhanced_basic")
    return options


def sp_only_options(actor, party, ctx=None) -> list:
    """
    強化通常も特殊な発動条件も持たないキャラ（トリビー・フォフォ）。
    SPがあればスキルか通常攻撃、無ければ通常攻撃だけ。
    """
    if party.can_use_skill():
        return ["skill", "basic"]
    return ["basic"]


# ============================================================
# 表と窓口
# ============================================================

# Character.name をキーにする。コンテンツ層がコンテンツの名前を知るのは問題ない。
LEGAL_OPTIONS = {
    "Saber":         saber_options,
    "Tribbie":       sp_only_options,
    "Huohuo":        sp_only_options,
    "MortenaxBlade": mortenax_blade_options,
    "RobinSummeretto": sp_only_options,
    "TrailblazerRemembrance": trailblazer_remembrance_options,
}


# キャラごとに「探索に開ける決定点の種類」（core/decisions.py）。GUI が切り替えの欄を
# 出すのに使う。ここに無い種類は、そのキャラのキットが ctx.choose_unit を呼ばないので
# 探索する設定にしても決定点が出ない（害は無い）。表に無いキャラは action だけ。
#   Saber          通常攻撃の対象、戦闘スキル（拡散）の主対象
#   Huohuo         戦闘スキルの回復対象、通常攻撃の対象
#   Tribbie        通常攻撃（拡散）の主対象
#   MortenaxBlade  通常攻撃・強化通常の対象（挑発する相手も変わる）
# 対象選択は行動ごと（"attack_target.basic" = 通常攻撃の対象）。
DECISION_KINDS = {
    "Saber":         ("action", "attack_target.basic", "attack_target.skill"),
    "Tribbie":       ("action", "attack_target.basic"),
    "Huohuo":        ("action", "ally_target.skill", "attack_target.basic"),
    "MortenaxBlade": ("action", "attack_target.basic", "attack_target.enhanced_basic"),
    "RobinSummeretto": ("action", "ally_target.ultimate", "attack_target.basic"),
    "TrailblazerRemembrance": ("action", "ally_target.memosprite_skill", "attack_target.basic"),
}


def decision_kinds(name: str) -> tuple:
    return DECISION_KINDS.get(name, ("action",))


def action_options(actor, party, ctx=None, base_policy=None) -> list:
    """
    `Plan(options_fn=...)` に渡す窓口。シグネチャは Plan が呼ぶ形に合わせてある。

    表に無いキャラ（placeholder_ally や新しいキット）は汎用ルールに落とす。
    新しいキャラを追加して探索の対象にするときは、ここに1行足すこと。
    """
    resolver = LEGAL_OPTIONS.get(actor.name)
    if resolver is not None:
        return resolver(actor, party, ctx)
    return generic_action_options(actor, party, ctx, base_policy)
