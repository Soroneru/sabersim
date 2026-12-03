"""
行動方針（ポリシー）。

エンジンは「誰がいつ動くか」だけを扱い、「動けるときに何をするか」はここで決める。
最適化では方針そのものを差し替えて比較することになるので、エンジン本体からは分離してある。

2種類の方針がある:

  action_policy(actor, party, ctx) -> str
      通常ターン（行動値を消費するターン）に何をするかを返す。
      返す文字列は "basic" / "enhanced_basic" / "skill" など、キャラの kit のキー。
      必殺技はここでは選ばない（行動値を消費しない追加行動なので別枠）。

  ultimate_trigger_policy(character, ctx) -> bool
      EPが満タンになったときに、その場で必殺技を撃つか保留するかを返す。
      True で即発動、False なら保留し、次にEPが変化したタイミングで再度判定される。

どちらも engine には依存しないので、循環インポートは起きない。

方針の表現は2種類ある。

  ScriptedPlan  キャラ単位の解禁カウンタ。「セイバーの必殺技を2回目のスキルの後に解禁」
                といった、キャラごとの手順を書くのに向く。
  Plan          決定点インデックス方式。パーティ全員で1つのインスタンスを共有し、
                「エンジンが方針を呼んだ順番」に通し番号を振る。探索が
                「6番目の決定点だけ差し替える」という指定をできる（§Plan を参照）。
"""

from dataclasses import dataclass
from typing import Any

from core.decisions import ACTION, DEFAULT_SCOPE, ULTIMATE_ORDER


# ============================================================
# デフォルト方針
# ============================================================

def default_action_policy(actor, party, ctx=None) -> str:
    """SPがあればスキル、なければ通常攻撃。"""
    if party.can_use_skill():
        return "skill"
    return "basic"


def default_ultimate_trigger_policy(character, ctx) -> bool:
    """EPが満タンになり次第、即座に必殺技を撃つ。"""
    return True


# ============================================================
# 決め打ちシーケンス（再現性のある比較用）
# ============================================================

class ScriptedPlan:
    """
    必殺技を含めて行動シーケンスを決め打ちする。

    リスト中の "skill" / "basic" / "enhanced_basic" は通常ターンの行動として順に消費される。
    "ultimate" は行動値を消費しないので通常ターンとしては消費されず、
    「これ以降、必殺技の発動を解禁する」というマーカーとして扱う
    （実際に発動するのはEPが満タンになったタイミング）。

    使用例:
        plan = ScriptedPlan(["skill", "ultimate", "skill", "basic"])
        char.action_policy = plan.action_policy
        char.ultimate_trigger_policy = plan.ultimate_trigger_policy
        # 1回目のskillの後に必殺技を解禁し、EPが満タンになり次第発動する。
    """

    def __init__(self, actions: list, fallback_policy=default_action_policy):
        self.actions = actions
        self.fallback_policy = fallback_policy
        self.index = 0
        self.ultimates_unlocked = 0
        self.ultimates_used = 0

    def action_policy(self, actor, party, ctx=None) -> str:
        # 連続する "ultimate" マーカーは、通常ターンの行動を決める前にまとめて解禁する
        while self.index < len(self.actions) and self.actions[self.index] == "ultimate":
            self.ultimates_unlocked += 1
            self.index += 1

        if self.index < len(self.actions):
            action = self.actions[self.index]
            self.index += 1
            return action
        return self.fallback_policy(actor, party, ctx)

    def ultimate_trigger_policy(self, character, ctx) -> bool:
        """解禁済みの必殺技が残っていれば発動する。"""
        if self.ultimates_used < self.ultimates_unlocked:
            self.ultimates_used += 1
            return True
        return False


    def __init__(self, index, actor, kind, options, chosen):
        self.index = index
        self.actor = actor
        self.kind = kind
        self.options = options
        self.chosen = chosen
        super().__init__(
            f"決定点{index}（{actor} / {kind}）で選べない手が指定された: "
            f"{chosen!r} / 選択肢={list(options)!r}")


class IllegalPlanChoice(ValueError):
    """台本が、その決定点で選べない手を指定していた。"""

    def __init__(self, index, actor, kind, options, chosen):
        self.index = index
        self.actor = actor
        self.kind = kind
        self.options = options
        self.chosen = chosen
        super().__init__(
            f"決定点{index}（{actor} / {kind}）で選べない手が指定された: "
            f"{chosen!r} / 選択肢={list(options)!r}")


class PlanOverrun(RuntimeError):
    """決定点が max_decisions を超えた。台本が戦闘を終わらせない形になっている。"""


@dataclass
class Decision:
    """
    1つの決定点の記録（観測専用）。

    探索はこれを読んで「次にどの枝を伸ばせるか」を決めるので、
    台本から来た手か fallback が選んだ手かに関わらず、全ての決定点を記録する。

    `elapsed_av` は分枝限定法の**下界**として使う。経過行動値は単調非減少なので、
    この決定点から先をどう選んでも、決着時の行動値がこれを下回ることはない。
    """
    index: int          # 戦闘全体での通し番号（0始まり）
    actor: str          # 判断を求められたキャラの名前
    kind: str           # "action"（通常ターンの行動選択）
                        # / "ultimate_order"（同時に満タンの中から誰が撃つか。actor は "party"）
                        # / "ally_target" / "attack_target"（キャラの対象選択。手は対象の名前）
                        # / "enemy_target"（敵の狙い。actor は敵の名前、手は味方の名前）
                        # 種類と既定の範囲は core/decisions.py
    options: tuple      # その時点で実際に選べた手
    chosen: Any         # 実際に選んだ手
    from_script: bool   # True=台本の指定 / False=台本を使い切って fallback が選んだ
    elapsed_av: float   # この判断が求められた時点の経過行動値

    def __repr__(self):
        src = "script" if self.from_script else "auto"
        return (f"<{self.index:>3} {self.actor}/{self.kind} "
                f"{self.chosen!r} of {list(self.options)!r} ({src})>")


# fallback_* に渡す番人。「そのキャラ本来の方針（キットの既定）に落とす」の意。
KIT_DEFAULT = "kit_default"


def generic_action_options(actor, party, ctx=None, base_policy=None) -> list:
    """
    行動の選択肢を求める汎用ルール。core は kit の中身を知らないので、
    ここで分かるのは「キットにキーがあるか」と「SPがあるか」だけ。

    そのキャラ本来の方針が返す手は、定義上その時点で合法なので必ず含める。
    これで enhanced_basic のような条件付きの手も、キットが選ぶ時だけ入る。

    ⚠ このルールは安全ではない。SPを消費しないスキル（Mortenax Blade）や、
    ガードを持たない強化通常のように、「呼べば通ってしまうが本来は選べない」手を
    提示しうる。実際の探索では、コンテンツ層が用意した合法手の表
    （characters/plan_options.py）を options_fn に渡すこと。
    """
    options = []
    if base_policy is not None:
        native = base_policy(actor, party, ctx)
        if native:
            options.append(native)
    for key in ("skill", "basic"):
        if key not in actor.kit:
            continue
        if key == "skill" and not party.can_use_skill():
            continue
        if key not in options:
            options.append(key)
    if not options:
        options.append("basic")
    return options


def _now(ctx) -> float:
    """決定点の時刻。ctx が無い呼び出し（単体テストなど）では0とみなす。"""
    return float(getattr(ctx, "current_time", 0.0) or 0.0) if ctx is not None else 0.0


def script_sort_key(script) -> tuple:
    """
    台本を辞書式に比較するためのキー。

    v24 で `ultimate_order` の手が「キャラ名か None」になったため、台本の中に
    文字列と None が混ざる。素の tuple 比較は `None < str` で TypeError になるので、
    比較はここを通すこと（探索が同点の枝を安定した順序で並べるために使う）。

    None は「誰も撃たない」なので、どの名前よりも後ろに置く。
    """
    out = []
    for x in script:
        if x is None:
            out.append((2, ""))
        elif isinstance(x, bool):        # 旧形式の台本が混ざった場合の保険
            out.append((0, str(int(x))))
        else:
            out.append((1, str(x)))
    return tuple(out)


ULTIMATE_OPTIONS = (True, False)   # 互換のため残す。v24 の Plan は使わない

# 同じ瞬間に何巡まで必殺技を撃てるか。セイバーのようにEP が即座に満タンへ戻る
# 組み合わせがあるので、無限ループは現実に起こり得る。黙って打ち切ると
# 原因から遠い場所で結果が狂うため、超えたら落とす。
ULTIMATE_ROUND_LIMIT = 16


class UltimateLoopError(RuntimeError):
    """同じ瞬間の必殺技の発動が ULTIMATE_ROUND_LIMIT を超えた。"""


def default_ultimate_order_policy(candidates, ctx):
    """
    「今この瞬間、誰が必殺技を撃つか」の既定の答え。

    候補は「生存 かつ EP満タン」の味方（呼び出し側が作る）。ここでは
    そのうち **キットの方針が撃つと言った者の中で、優先度が最大の1人**を返す。
    誰も撃たないなら None。

    キットの方針（`ultimate_trigger_policy`）も優先度（`ultimate_priority`）も
    **既定値を決めるだけのヒューリスティック**で、合法性の判定ではない。
    台本はこの関数を通さずに、候補の誰でも指名できる。
    セイバーの「強化通常が待っている間は撃たない」を台本が破れるのは意図どおり。

    優先度が同値のときは編成順（先に並んでいるほうが先）。
    暗黙の順序を残すと、編成の書き方で結果が変わってしまう。
    """
    order = {id(c): i for i, c in enumerate(ctx.party.members)}
    eligible = []
    for c in candidates:
        policy = c.ultimate_trigger_policy or default_ultimate_trigger_policy
        if policy(c, ctx):
            eligible.append(c)
    if not eligible:
        return None
    return max(eligible, key=lambda c: (getattr(c, "ultimate_priority", 0),
                                        -order.get(id(c), 0)))


class Plan:
    """
    決定点の通し番号で行動を指定する台本。**パーティ全員で1つを共有する。**

        plan = Plan(["skill", True, "basic"], options_fn=action_options)
        plan.attach(party)
        result = run_simulation(party, enemies, ...)
        plan.trace   # 全決定点の記録

    script に載っている範囲は台本どおりに動き、使い切った後は fallback に落ちる。
    fallback の既定は KIT_DEFAULT（そのキャラ本来の方針）。ここを
    default_action_policy にしないのは、探索での使い方が
    「prefix を台本で固定し、残りは通常どおり戦って最後まで走らせる」であり、
    その残りを素の方針にすると prefix の良し悪し以外の差が混ざるため。

    trace は台本区間・fallback 区間の両方を記録する。探索は
    trace[len(script)] を見て「次に伸ばせる枝」を知る。

    注意:
      - 台本に合法でない手が書かれていたら IllegalPlanChoice を投げる。
        黙って丸めると、探索側のバグが「なぜか遅い台本」として紛れ込む。
      - 1インスタンスは1戦闘ぶん。使い回さず、戦闘ごとに作り直すこと
        （パーティもファクトリで作り直すため）。
    """

    def __init__(self, script=(), options_fn=None,
                 fallback_action_policy=KIT_DEFAULT,
                 fallback_ultimate_policy=KIT_DEFAULT,
                 max_decisions: int = 1000, scope=None):
        self.script = list(script)
        # どの決定点を探索するか（core/decisions.DecisionScope）。
        # 範囲の外の判断はキット既定で答え、決定点として数えない。
        self.scope = scope or DEFAULT_SCOPE
        self.options_fn = options_fn
        self.fallback_action_policy = fallback_action_policy
        self.fallback_ultimate_policy = fallback_ultimate_policy
        self.max_decisions = max_decisions
        self.trace: list = []
        self._party = None
        self._base_action: dict = {}
        self._base_ultimate: dict = {}

    # ---- 取り付け ----

    def attach(self, party) -> "Plan":
        """
        パーティ全員の方針をこの Plan に差し替える。
        差し替える前の方針は「そのキャラ本来の手」を問い合わせるために保存する。

        party への参照を保持するのは、id() をキーにした表が
        キャラの寿命より先に壊れないようにするため。
        """
        self._party = party
        for member in party.members:
            self._base_action[id(member)] = member.action_policy or default_action_policy
            member.action_policy = self.action_policy
        # 必殺技はキャラごとではなくパーティ単位の1つの判断に変わった（v24）。
        # キットの ultimate_trigger_policy はそのまま残す。既定値を決める材料として
        # default_ultimate_order_policy が読むため、差し替えてはいけない。
        party.ultimate_order_policy = self.ultimate_order_policy
        # 対象選択も同じ通し番号に載せる。範囲はパーティに預け、閉包の複製
        # （deepcopy された ctx）でも同じ範囲が効くようにする。
        party.choice_policy = self.choice_policy
        party.decision_scope = self.scope
        return self

    # ---- エンジンから呼ばれる2つの窓口 ----

    def action_policy(self, actor, party, ctx=None) -> str:
        base = self._base_action.get(id(actor)) or default_action_policy
        if not self.scope.searchable(ACTION, actor.name):
            return base(actor, party, ctx)      # 固定。決定点として数えない
        if self.options_fn is not None:
            options = tuple(self.options_fn(actor, party, ctx, base))
        else:
            options = tuple(generic_action_options(actor, party, ctx, base))

        index = self._next_index()
        if index < len(self.script):
            chosen = self.script[index]
            if chosen not in options:
                raise IllegalPlanChoice(index, actor.name, "action", options, chosen)
            from_script = True
        else:
            fb = self.fallback_action_policy
            chosen = base(actor, party, ctx) if fb is KIT_DEFAULT else fb(actor, party, ctx)
            from_script = False

        self.trace.append(Decision(index, actor.name, "action", options, chosen,
                                   from_script, _now(ctx)))
        return chosen

    def ultimate_order_policy(self, candidates, ctx):
        """
        「今この瞬間、誰が必殺技を撃つか」。台本が指定するのは**キャラ名**か None。

        選択肢は候補全員の名前 + None。候補は「生存 かつ EP満タン」なので、
        キットの方針が保留を選ぶ状況（セイバーの強化通常待ちなど）でも
        台本は名指しで撃たせられる。既定値のほうがそれを避けるだけ。

        選択肢の順序は優先度の降順（同値なら編成順）に揃えてある。
        ビームサーチが同点の枝を安定した順序で並べられるようにするため。
        """
        if not self.scope.searchable(ULTIMATE_ORDER, "party"):
            return default_ultimate_order_policy(candidates, ctx)   # 固定
        order = {id(c): i for i, c in enumerate(ctx.party.members)}
        ranked = sorted(candidates,
                        key=lambda c: (-getattr(c, "ultimate_priority", 0),
                                       order.get(id(c), 0)))
        options = tuple([c.name for c in ranked] + [None])

        index = self._next_index()
        if index < len(self.script):
            chosen = self.script[index]
            if chosen not in options:
                raise IllegalPlanChoice(index, "party", "ultimate_order",
                                        options, chosen)
            from_script = True
        else:
            fb = self.fallback_ultimate_policy
            picked = (default_ultimate_order_policy(candidates, ctx)
                      if fb is KIT_DEFAULT else fb(candidates, ctx))
            chosen = picked.name if picked is not None else None
            from_script = False

        self.trace.append(Decision(index, "party", "ultimate_order", options,
                                   chosen, from_script, _now(ctx)))
        if chosen is None:
            return None
        return next(c for c in candidates if c.name == chosen)

    def choice_policy(self, kind, actor_name, options, default, ctx):
        """
        対象選択（ally_target / attack_target / enemy_target）。手は対象の名前。

        範囲の判定と「選択肢が1つなら聞かない」は呼び出し側
        （`BattleContext.choose_unit`）が済ませてある。ここに来たら必ず決定点。
        fallback は常にキット既定（options の先頭 = default）。
        """
        index = self._next_index()
        if index < len(self.script):
            chosen = self.script[index]
            if chosen not in options:
                raise IllegalPlanChoice(index, actor_name, kind, options, chosen)
            from_script = True
        else:
            chosen = default
            from_script = False
        self.trace.append(Decision(index, actor_name, kind, tuple(options), chosen,
                                   from_script, _now(ctx)))
        return chosen

    # ---- 内部 ----

    def _next_index(self) -> int:
        index = len(self.trace)
        if index >= self.max_decisions:
            raise PlanOverrun(
                f"決定点が {self.max_decisions} を超えた。"
                f"必殺技の保留が解けない台本になっている可能性がある。")
        return index

    # ---- 観測 ----

    @property
    def script_choices(self) -> list:
        """この戦闘で実際に選ばれた手の列。台本として書き戻せる形。"""
        return [d.chosen for d in self.trace]

    def format_trace(self) -> str:
        """決定点の一覧を人間が読める形にする。"""
        lines = []
        for d in self.trace:
            mark = " " if d.from_script else "*"
            others = [o for o in d.options if o != d.chosen]
            alt = f"  他: {others}" if others else ""
            lines.append(f"{mark}{d.index:>3}  {d.actor:<14} {d.kind:<8} "
                         f"{str(d.chosen):<14}{alt}")
        return "\n".join(lines)
