"""手順エディタの「もしこの手を変えたら」。

sabersim のファイルは書き換えない。やることは3つ。

1. 1手を変えて再生する。後ろの手は通し番号ではなく
   「どのターン（誰の何回目のターン）の、どの判断か」で元の手順と対応づけて引き継ぐ。
   必殺技は「そのターンに誰が撃ったか」を引き継ぎ、撃てなければ次の判断へ持ち越す。
2. 引き継げなかった手（選べない、決定点が現れない）を理由つきで記録する。
3. 出来上がった手順を素の Plan（探索と同じ再生）でもう一度走らせ、
   同じ結果になることを確かめてから、元との差（状態・ダメージ）を出す。

エンジンへの介入は bridge と同じ流儀に限る: BattleContext.begin_turn を
「この再生の間だけ」包んで、ターンの持ち主と回数を数える（挙動は変えない）。
"""

from __future__ import annotations

import contextlib
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from . import paths  # noqa: F401
from . import bridge
from .models import EnemyLineup, PartyDef

from characters.plan_options import action_options
from core import context as core_context
from core.decisions import ACTION, ULTIMATE_ORDER, DecisionScope
from core.engine import run_simulation
from core.policies import (KIT_DEFAULT, Decision, Plan, default_action_policy,
                           default_ultimate_order_policy)


# ============================================================
# ターンの数え上げ（観測のみ）
# ============================================================

@contextlib.contextmanager
def _count_turns(counter: dict):
    """begin_turn を包み、(持ち主, 種類) ごとの回数を counter['now'] に置く。"""
    original = core_context.BattleContext.begin_turn

    def wrapped(self, kind, owner=None):
        original(self, kind, owner)
        name = getattr(owner, "name", owner) if owner is not None else ""
        key = (str(name), str(getattr(kind, "value", kind)))
        counter[key] = counter.get(key, 0) + 1
        counter["now"] = (key[0], key[1], counter[key], self.turn_state.turn_id)

    core_context.BattleContext.begin_turn = wrapped
    try:
        yield
    finally:
        core_context.BattleContext.begin_turn = original


@dataclass
class Note:
    """決定点1つの付帯情報。"""
    anchor: tuple            # (持ち主, ターンの種類, その持ち主の何回目)
    turn_id: Any
    phase: str
    sp: int
    energy: dict             # 名前 -> (EP, 最大)
    alive: dict
    rank: int = 1            # 同じ時刻の中で、その持ち主の何番目のターンか


def _note(ctx, counter) -> Note:
    now = counter.get("now") or ("", "", 0, "")
    st = getattr(ctx, "turn_state", None)
    party = ctx.party
    return Note(anchor=now[:3], turn_id=now[3],
                phase=getattr(getattr(st, "phase", None), "value", "") if st else "",
                sp=party.shared_sp,
                energy={m.name: (round(m.energy, 1), m.max_energy) for m in party.members},
                alive={m.name: bool(getattr(m, "alive", True)) for m in party.members})


# ============================================================
# 引き継ぎつきの台本
# ============================================================

@dataclass
class Issue:
    """引き継げなかった手。"""
    index: int | None        # 試作側の決定点番号（現れなかった場合は None）
    orig_index: int | None
    kind: str
    actor: str
    wanted: Any
    got: Any
    reason: str
    av: float | None = None
    anchor: tuple | None = None


class AdaptivePlan(Plan):
    """
    先頭 `prefix` 手は台本どおり、`override` で1手を差し替え、その後ろは
    `intent`（元の手順をターンで引いた表）に従って答える。合法でなければキット既定。

    Plan の窓口を上書きするが、手の選び方（選択肢の作り方・既定の手）は Plan と
    同じ関数を呼ぶ。最後に素の Plan で再生し直して一致を確かめるので、
    ここで挙動がずれていればそこで分かる。
    """

    def __init__(self, prefix, override=None, intent=None, scope=None, mode="inherit", edits=None,
                 base_choice=None):
        super().__init__(script=(), options_fn=action_options, scope=scope)
        self.prefix = list(prefix)
        self.override = override           # (index, choice) or None
        self.intent = intent or Intent()
        self.mode = mode                   # "inherit" | "kit"
        self.counter: dict = {}
        self._ranks: dict = {}
        self.notes: list[Note] = []
        self.issues: list[Issue] = []
        self.sources: list[str] = []       # "prefix" | "changed" | "inherit" | "fallback" | "new"
        # 変更リスト: 判断の身元（誰の何回目のターンの、どの判断か）-> 選ぶ手
        self.edits: dict = dict(edits or {})
        self.base_choice: dict = dict(base_choice or {})   # 身元 -> (元の手, 元の通し番号)
        self._idc: dict = defaultdict(int)
        self.idents: list = []

    # ---- 手の決め方 ----
    def _ident(self, note, kind, actor):
        """判断の身元。通し番号の代わりに使う（前の手が変わってもずれない）。"""
        k = (note.anchor, kind, actor, note.phase)
        self._idc[k] += 1
        return k + (self._idc[k],)

    def _scripted(self, index, ident=None):
        if index < len(self.prefix):
            return True, self.prefix[index], "prefix"
        if ident is not None and ident in self.edits:
            return True, self.edits[ident], "changed"
        if self.override and index == self.override[0]:
            return True, self.override[1], "changed"
        return False, None, None

    def action_policy(self, actor, party, ctx=None):
        base = self._base_action.get(id(actor)) or default_action_policy
        if not self.scope.searchable(ACTION, actor.name):
            return base(actor, party, ctx)
        options = tuple(self.options_fn(actor, party, ctx, base))
        index = self._next_index()
        note = _note(ctx, self.counter)
        ident = self._ident(note, ACTION, actor.name)
        default = base(actor, party, ctx)
        ok, chosen, src = self._scripted(index, ident)
        if not ok:
            if self.mode == "inherit":
                want = self.intent.action(note.anchor, actor.name)
                if want is None:
                    chosen, src = default, "new"
                elif want[0] in options:
                    chosen, src = want[0], "inherit"
                else:
                    chosen, src = default, "fallback"
                    self.issues.append(Issue(index, want[1], ACTION, actor.name, want[0], default,
                                             _why_action(want[0], options, note),
                                             _now(ctx), note.anchor))
                if want is not None:
                    self.intent.used.add(want[1])
            else:
                chosen, src = default, "kit"
        elif chosen not in options:
            # 前置・変更した手が選べないことは無い（元と同じ局面）はずだが念のため
            self.issues.append(Issue(index, None, ACTION, actor.name, chosen, default,
                                     _why_action(chosen, options, note), _now(ctx), note.anchor))
            chosen, src = default, "fallback"
        self._record(index, actor.name, ACTION, options, chosen, src, ctx, note, ident)
        return chosen

    def ultimate_order_policy(self, candidates, ctx):
        if not self.scope.searchable(ULTIMATE_ORDER, "party"):
            return default_ultimate_order_policy(candidates, ctx)
        order = {id(c): i for i, c in enumerate(ctx.party.members)}
        ranked = sorted(candidates, key=lambda c: (-getattr(c, "ultimate_priority", 0),
                                                   order.get(id(c), 0)))
        options = tuple([c.name for c in ranked] + [None])
        index = self._next_index()
        note = _note(ctx, self.counter)
        ident = self._ident(note, ULTIMATE_ORDER, "party")
        ok, chosen, src = self._scripted(index, ident)
        if ok and src == "changed" and ident in self.edits:
            if chosen not in options:
                self.issues.append(Issue(index, None, ULTIMATE_ORDER, str(chosen), chosen, None,
                                         "変更した必殺技を撃てる状態でない", _now(ctx), note.anchor))
                chosen, src = None, "fallback"
            self._apply_ult_edit(ident, chosen)
        if not ok:
            if self.mode == "inherit":
                chosen, src = self._ult_inherit(note, options, index, ctx, candidates)
            else:
                picked = default_ultimate_order_policy(candidates, ctx)
                chosen, src = (picked.name if picked is not None else None), "kit"
        self._record(index, "party", ULTIMATE_ORDER, options, chosen, src, ctx, note, ident)
        if chosen is None:
            return None
        return next(c for c in candidates if c.name == chosen)

    def _rank(self, now, owner, turn_id):
        """同じ時刻の中で、その持ち主の何番目のターンか（セイバーの即行動など）。"""
        key = (round(now, 6), owner)
        seen = self._ranks.setdefault(key, [])
        if turn_id not in seen:
            seen.append(turn_id)
        return seen.index(turn_id) + 1

    def _ult_inherit(self, note, options, index, ctx, candidates):
        """
        必殺技は「誰の何回目の必殺を、いつ撃ったか」を引き継ぐ。ターンの通し番号は
        セイバーの即行動などで簡単にずれるので、時刻（AV）と、同じ時刻の中では
        「誰のターンのどの位相か」で合わせる。予定の時刻を過ぎても撃てない
        （EP が足りない）ものは持ち越し、撃てるようになった最初の判断で撃つ。
        """
        now = _now(ctx)
        owner = note.anchor[0]
        rank = self._rank(now, owner, note.turn_id)
        for f in self.intent.fires:
            if f["done"]:
                continue
            same = abs(now - f["t"]) < 1e-6
            if same and (owner, rank, note.phase) == (f["owner"], f["rank"], f["phase"]):
                f["passed"] = True
            due = now > f["t"] + 1e-6 or f["passed"]
            if not due:
                continue
            self.intent.used.add(f["idx"])
            if f["name"] in options:
                f["done"] = True
                late = now > f["t"] + 1e-6
                if late:
                    f["late_by"] = now - f["t"]
                return f["name"], ("late" if late else "inherit")
            if not f["blocked"]:
                f["blocked"] = True
                e, mx = note.energy.get(f["name"], (None, None))
                why = (f"EP {e:g} / {mx:g}（満タンでない）" if e is not None and e < mx
                       else "撃てる状態でない")
                self.issues.append(Issue(index, f["idx"], ULTIMATE_ORDER, f["name"], f["name"],
                                         None, why, now, note.anchor))
        # 元の手順にもう予定の無いキャラは、保留し続けず キット既定に任せる
        # （元より戦闘が長引いたとき、誰も撃たずに時間切れになるのを防ぐ）
        planned = {f["name"] for f in self.intent.fires if not f["done"]}
        free = [c for c in candidates if c.name not in planned]
        if free:
            picked = default_ultimate_order_policy(free, ctx)
            if picked is not None:
                return picked.name, "new"
        return None, "inherit"

    def choice_policy(self, kind, actor_name, options, default, ctx):
        index = self._next_index()
        note = _note(ctx, self.counter)
        ident = self._ident(note, kind, actor_name)
        ok, chosen, src = self._scripted(index, ident)
        if not ok:
            want = self.intent.choice(note.anchor, kind, actor_name) if self.mode == "inherit" else None
            if want is not None and want[0] in options:
                chosen, src = want[0], "inherit"
            else:
                chosen, src = default, ("kit" if self.mode != "inherit" else
                                        ("new" if want is None else "fallback"))
                if want is not None:
                    self.issues.append(Issue(index, want[1], kind, actor_name, want[0], default,
                                             f"{want[0]} は選べない（倒れている・対象外）",
                                             _now(ctx), note.anchor))
            if want is not None:
                self.intent.used.add(want[1])
        self._record(index, actor_name, kind, tuple(options), chosen, src, ctx, note, ident)
        return chosen

    def _apply_ult_edit(self, ident, chosen):
        """必殺の順番を変更リストで変えたとき: 先打ちした分の予定を消し、押し出された分は次の判断で撃つ。"""
        orig, oidx = self.base_choice.get(ident, (None, None))
        if chosen == orig:
            # 元と同じ手を明示した: 元のこの判断で撃った予定を、ここで撃ったものとして消す
            if chosen is not None:
                f = next((f for f in self.intent.fires if f["idx"] == oidx and not f["done"]), None)
                if f is not None:
                    f["done"] = True
                    self.intent.used.add(f["idx"])
                else:
                    self.intent.consume(chosen)
            return
        if chosen is not None:
            self.intent.consume(chosen)
        if orig is not None:
            for f in self.intent.fires:
                if f["idx"] == oidx and not f["done"]:
                    f["passed"] = True

    def _record(self, index, actor, kind, options, chosen, src, ctx, note, ident=None):
        self.idents.append(ident)
        note.rank = self._rank(_now(ctx), note.anchor[0], note.turn_id)
        self.trace.append(Decision(index, actor, kind, tuple(options), chosen,
                                   src in ("prefix", "changed", "inherit", "late"), _now(ctx)))
        self.notes.append(note)
        self.sources.append(src)


def _now(ctx):
    return float(getattr(ctx, "current_time", 0.0) or 0.0) if ctx is not None else 0.0


ACTION_JA = {"skill": "戦闘スキル", "basic": "通常攻撃", "enhanced_basic": "強化通常"}


def _why_action(want, options, note: Note) -> str:
    if want == "skill" and "skill" not in options:
        return f"SP {note.sp}（戦闘スキルに 1 必要）"
    return f"{ACTION_JA.get(want, want)} はこの時点で選べない（選べた手: " \
           f"{'、'.join(ACTION_JA.get(o, str(o)) for o in options)}）"


# ============================================================
# 元の手順をターンで引く表
# ============================================================

@dataclass
class Intent:
    actions: dict = field(default_factory=dict)        # (anchor, actor) -> (choice, orig_index)
    choices: dict = field(default_factory=dict)        # (anchor, kind, actor, k) -> (choice, idx)
    fires: list = field(default_factory=list)          # 元で撃った必殺技（時刻順）
    used: set = field(default_factory=set)
    _choice_seen: dict = field(default_factory=lambda: defaultdict(int))

    def action(self, anchor, actor):
        return self.actions.get((anchor, actor))

    def choice(self, anchor, kind, actor):
        k = (anchor, kind, actor)
        self._choice_seen[k] += 1
        return self.choices.get((anchor, kind, actor, self._choice_seen[k]))

    def consume(self, name) -> None:
        """name の、まだ撃っていない最初の予定を撃ち終えたことにする（先打ちした分）。"""
        for f in self.fires:
            if not f["done"] and f["name"] == name:
                f["done"] = True
                f["pulled"] = True
                self.used.add(f["idx"])
                return

    @classmethod
    def from_run(cls, trace, notes, start: int) -> "Intent":
        it = cls()
        seen = defaultdict(int)
        for d, n in zip(trace[start:], notes[start:]):
            if d.kind == ACTION:
                it.actions[(n.anchor, d.actor)] = (d.chosen, d.index)
            elif d.kind == ULTIMATE_ORDER:
                if d.chosen is not None:
                    it.fires.append({"t": d.elapsed_av, "owner": n.anchor[0], "phase": n.phase,
                                     "rank": n.rank,
                                     "name": d.chosen, "idx": d.index, "done": False,
                                     "passed": False, "blocked": False, "late_by": 0.0})
            else:
                key = (n.anchor, d.kind, d.actor)
                seen[key] += 1
                it.choices[(n.anchor, d.kind, d.actor, seen[key])] = (d.chosen, d.index)
        return it


# ============================================================
# 実行
# ============================================================

def _run(pdef, lineup, plan, max_time, crit_mode):
    party = bridge.build_party(pdef, crit_mode)
    plan.attach(party)
    with _count_turns(plan.counter):
        result = run_simulation(party, bridge.build_waves(lineup), max_time=max_time,
                                settings=bridge.settings_for())
    return result


def annotate(pdef, lineup, script, max_time, crit_mode, decisions):
    """元の手順を、ターンの情報つきで再生する（手は台本どおり）。"""
    plan = AdaptivePlan(prefix=script, scope=DecisionScope.from_dict(decisions))
    result = _run(pdef, lineup, plan, max_time, crit_mode)
    return plan, result


def what_if(pdef: PartyDef, lineup: EnemyLineup, orig_script, index: int, choice,
            max_time: float, crit_mode: str = "expected", decisions: dict | None = None,
            mode: str = "inherit") -> dict:
    scope = DecisionScope.from_dict(decisions)
    base_plan, base_result = annotate(pdef, lineup, orig_script, max_time, crit_mode, decisions)
    intent = Intent.from_run(base_plan.trace, base_plan.notes, index + 1)
    # 必殺技の先打ち: 変更した手で撃ったキャラの「次に予定していた必殺」は、この先打ちで撃ち終えたとみなす
    d0 = base_plan.trace[index]
    if d0.kind == ULTIMATE_ORDER and choice is not None and choice != d0.chosen:
        intent.consume(choice)
    # 順番の入れ替え・見送り: 元でここで撃っていたキャラは、次の判断で撃てるよう予定の先頭に戻す
    if d0.kind == ULTIMATE_ORDER and d0.chosen is not None and choice != d0.chosen:
        n0 = base_plan.notes[index]
        intent.fires.insert(0, {"t": d0.elapsed_av, "owner": n0.anchor[0], "phase": n0.phase,
                                "rank": n0.rank, "name": d0.chosen, "idx": d0.index, "done": False,
                                "passed": True, "blocked": False, "late_by": 0.0})
    plan = AdaptivePlan(prefix=list(orig_script[:index]), override=(index, choice),
                        intent=intent, scope=scope, mode=mode)
    result = _run(pdef, lineup, plan, max_time, crit_mode)

    # 元の手順にあったのに、試作では対応する判断が現れなかった手
    lost = []
    if mode == "inherit":
        for d, n in zip(base_plan.trace[index + 1:], base_plan.notes[index + 1:]):
            if d.index in intent.used:
                continue
            if d.kind == ULTIMATE_ORDER:
                continue
            lost.append(Issue(None, d.index, d.kind, d.actor, d.chosen, None,
                              "対応するターンの判断が試作に現れない", d.elapsed_av, n.anchor))
        # 必殺: 最後まで撃てずに残ったもの
        for f in intent.fires:
            if not f["done"]:
                lost.append(Issue(None, f["idx"], ULTIMATE_ORDER, f["name"], f["name"], None,
                                  "撃つ予定の必殺技を撃てないまま戦闘が終わった", f["t"], None))

    new_script = [d.chosen for d in plan.trace]
    # 検算: 素の Plan で同じ手順を再生し、同じ結果になること
    check = bridge.replay(pdef, lineup, new_script, max_time, crit_mode, decisions)
    if check["outcome"] != result.outcome or abs(check["clear_av"] - result.elapsed_av) > 1e-6:
        raise AssertionError(f"再生の検算が合わない: {check['clear_av']} vs {result.elapsed_av}")
    return {
        "script": new_script,
        "outcome": result.outcome,
        "clear_av": result.elapsed_av,
        "route": check,
        "trace": plan.trace, "notes": plan.notes, "sources": plan.sources,
        "issues": plan.issues, "lost": lost,
        "base_trace": base_plan.trace, "base_notes": base_plan.notes,
        "base_result": base_result,
    }


def what_if_multi(pdef: PartyDef, lineup: EnemyLineup, orig_script, edits: dict,
                  max_time: float, crit_mode: str = "expected", decisions: dict | None = None) -> dict:
    """
    元の手順 ＋ 変更リストで再生する。edits は {判断の身元: 選ぶ手}。
    変えていない判断は、いつも元の手順から引き継ぐ（直前の試作からではない）。
    元と同じ手に戻した変更はリストから消す。リストが空なら元の再生そのもの。
    """
    scope = DecisionScope.from_dict(decisions)
    base_plan, base_result = annotate(pdef, lineup, orig_script, max_time, crit_mode, decisions)
    base_choice = {ident: (d.chosen, d.index) for ident, d in zip(base_plan.idents, base_plan.trace)}
    # 元と同じ手の変更は、外しても戦闘結果が完全に一致するときだけ外す
    out = _play_multi(pdef, lineup, orig_script, dict(edits), max_time, crit_mode, decisions,
                      scope, base_plan, base_choice)
    for k in [k for k, v in edits.items() if k in base_choice and base_choice[k][0] == v]:
        rest = {x: v for x, v in out["edits"].items() if x != k}
        alt = _play_multi(pdef, lineup, orig_script, rest, max_time, crit_mode, decisions,
                          scope, base_plan, base_choice)
        if _same_battle(alt["route"], out["route"]):
            out = alt
    return out


def _same_battle(a: dict, b: dict) -> bool:
    import json as _json
    if a.get("outcome") != b.get("outcome") or abs(a.get("clear_av", 0) - b.get("clear_av", 0)) > 1e-9:
        return False
    dump = lambda r: _json.dumps(r.get("timeline"), sort_keys=True, default=str)
    return dump(a) == dump(b)


def _play_multi(pdef, lineup, orig_script, edits, max_time, crit_mode, decisions,
                scope, base_plan, base_choice) -> dict:
    # 前置: 変更する判断のうち、元で最も早いものの手前まで（元に無い判断だけなら、その時刻の手前まで）
    first = len(base_plan.trace)
    for i, ident in enumerate(base_plan.idents):
        if ident in edits:
            first = i
            break
    intent = Intent.from_run(base_plan.trace, base_plan.notes, first)
    plan = AdaptivePlan(prefix=list(orig_script[:first]), intent=intent, scope=scope,
                        edits=edits, base_choice=base_choice)
    result = _run(pdef, lineup, plan, max_time, crit_mode)
    new_script = [d.chosen for d in plan.trace]
    check = bridge.replay(pdef, lineup, new_script, max_time, crit_mode, decisions)
    if check["outcome"] != result.outcome or abs(check["clear_av"] - result.elapsed_av) > 1e-6:
        raise AssertionError(f"再生の検算が合わない: {check['clear_av']} vs {result.elapsed_av}")
    applied = {ident for ident, src in zip(plan.idents, plan.sources) if src == "changed"}
    return {
        "script": new_script, "outcome": result.outcome, "clear_av": result.elapsed_av,
        "route": check, "trace": plan.trace, "notes": plan.notes, "sources": plan.sources,
        "idents": plan.idents, "issues": plan.issues, "edits": edits,
        "unapplied": [k for k in edits if k not in applied],
        "base_trace": base_plan.trace, "base_notes": base_plan.notes, "base_idents": base_plan.idents,
    }


# ============================================================
# 診断: なぜ崩れたか
# ============================================================

def _key(e):
    return (e["actor"], e["action"], round(e["av"], 1))


def _buffs_on(entry, unit_name, side="allies"):
    st = entry.get("before") or {}
    for u in st.get(side, []):
        if u["name"] == unit_name:
            return {b["name"]: b for b in u.get("buffs", [])}
    return {}


def _target_buffs(entry):
    st = entry.get("before") or {}
    tgt = entry.get("target")
    for u in st.get("enemies", []):
        if u["name"] == tgt:
            return {b["name"]: b for b in u.get("buffs", [])}
    return {}


def diagnose(orig_route: dict, trial_route: dict, issues=(), lost=()) -> dict:
    """元と試作の再生結果を突き合わせる。"""
    a, b = orig_route["timeline"], trial_route["timeline"]
    # 1. 最初にずれた行
    first = None
    for i in range(min(len(a), len(b))):
        if _key(a[i]) != _key(b[i]):
            first = i
            break
    if first is None and len(a) != len(b):
        first = min(len(a), len(b))

    # 2. 必殺技の発動時刻（キャラごと）
    def ults(tl):
        out = defaultdict(list)
        for e in tl:
            if e["action"] == "ultimate":
                out[e["actor"]].append(e)
        return out
    ua, ub = ults(a), ults(b)
    ult_shift = []
    for name in orig_route["units"]["allies"]:
        xa, xb = ua.get(name, []), ub.get(name, [])
        for k in range(max(len(xa), len(xb))):
            ea = xa[k] if k < len(xa) else None
            eb = xb[k] if k < len(xb) else None
            ult_shift.append({"actor": name, "k": k + 1,
                              "orig_av": ea["av"] if ea else None,
                              "trial_av": eb["av"] if eb else None,
                              "orig_dmg": ea["damage"] if ea else 0.0,
                              "trial_dmg": eb["damage"] if eb else 0.0})

    # 3. 元の撃破時刻までに与えたダメージ（行動者 × 行動の種類）
    t_end = orig_route["clear_av"]
    def dmg_until(tl, t):
        out = defaultdict(float)
        for e in tl:
            if e["av"] <= t + 1e-6:
                out[(e["actor"], e["action"])] += e["damage"]
        return out
    da, db = dmg_until(a, t_end), dmg_until(b, t_end)
    shortfall = []
    for k in sorted(set(da) | set(db), key=lambda k: -(abs(da.get(k, 0) - db.get(k, 0)))):
        d = db.get(k, 0.0) - da.get(k, 0.0)
        if abs(d) >= 1.0:
            shortfall.append({"actor": k[0], "action": k[1], "orig": da.get(k, 0.0),
                              "trial": db.get(k, 0.0), "diff": d})
    total_hp = sum(u["max_hp"] for u in (a[0]["before"]["enemies"] if a else []))

    # 4. 同じ k 回目の大きな攻撃で、掛かっていたバフの差（行動者と対象）
    hits = []
    def nth(tl):
        cnt = defaultdict(int)
        out = {}
        for e in tl:
            if e["damage"] > 0 and e["actor"] in orig_route["units"]["allies"]:
                cnt[(e["actor"], e["action"])] += 1
                out[(e["actor"], e["action"], cnt[(e["actor"], e["action"])])] = e
        return out
    na, nb = nth(a), nth(b)
    for key in na:
        ea, eb = na[key], nb.get(key)
        if eb is None:
            continue
        diff = eb["damage"] - ea["damage"]
        if abs(diff) < max(1.0, 0.02 * ea["damage"]):
            continue
        ba, bb = _buffs_on(ea, key[0]), _buffs_on(eb, key[0])
        ta, tb = _target_buffs(ea), _target_buffs(eb)
        hits.append({
            "actor": key[0], "action": key[1], "k": key[2],
            "orig_av": ea["av"], "trial_av": eb["av"],
            "orig_dmg": ea["damage"], "trial_dmg": eb["damage"], "diff": diff,
            "self_missing": sorted(set(ba) - set(bb)), "self_extra": sorted(set(bb) - set(ba)),
            "target_missing": sorted(set(ta) - set(tb)), "target_extra": sorted(set(tb) - set(ta)),
            "coeffs_orig": ea.get("dmg_coeffs", {}), "coeffs_trial": eb.get("dmg_coeffs", {}),
        })
    hits.sort(key=lambda h: h["diff"])

    # 5. SP の差がどこで生まれたか（同じ行動者の k 回目の行動どうしで sp_delta を比べる）
    sp_diff = []
    def acts(tl):
        cnt = defaultdict(int)
        out = []
        for e in tl:
            if e["actor"] in orig_route["units"]["allies"] and e["turn_phase"] == "main_action":
                cnt[e["actor"]] += 1
                out.append(((e["actor"], cnt[e["actor"]]), e))
        return out
    am = dict(acts(a))
    for key, eb in acts(b):
        ea = am.get(key)
        if ea is None:
            continue
        if (ea["action"], ea["sp_delta"]) != (eb["action"], eb["sp_delta"]):
            sp_diff.append({"actor": key[0], "k": key[1], "orig_action": ea["action"],
                            "trial_action": eb["action"], "orig_sp": ea["sp_delta"],
                            "trial_sp": eb["sp_delta"], "trial_av": eb["av"], "orig_av": ea["av"]})

    return {
        "first_divergence": first,
        "first_orig": a[first] if first is not None and first < len(a) else None,
        "first_trial": b[first] if first is not None and first < len(b) else None,
        "ult_shift": ult_shift, "shortfall": shortfall, "total_hp": total_hp,
        "hits": hits, "sp_diff": sp_diff,
        "issues": [vars(i) for i in issues], "lost": [vars(i) for i in lost],
    }


def _ally(state, name):
    for u in (state or {}).get("allies", []):
        if u["name"] == name:
            return u
    return None


def _nth_index(tl, allies):
    """(行動者, 行動, k回目) -> 行。元と試作の同じ行動を対応づける。"""
    cnt = defaultdict(int)
    out = {}
    for e in tl:
        cnt[(e["actor"], e["action"])] += 1
        out[(e["actor"], e["action"], cnt[(e["actor"], e["action"])])] = e
    return out


def turn_delay(orig_route, trial_route) -> dict | None:
    """
    撃破したターン（最後の行の持ち主）が元より何AV遅れたか、
    そして元でその持ち主の手番を早めた効果（行動値の短縮）が試作で起きたか。
    """
    a, b = orig_route["timeline"], trial_route["timeline"]
    if not a or not b:
        return None
    owner = a[-1]["turn_owner"]
    ta = next(e["av"] for e in a if e["turn_owner"] == owner and e["turn_id"] == a[-1]["turn_id"])
    # 試作の撃破ターン（最後の行のターン）
    tb = next(e["av"] for e in b if e["turn_id"] == b[-1]["turn_id"])
    owner_b = b[-1]["turn_owner"]
    # 元で、持ち主の直前の（時刻の違う）ターンから撃破ターンまでに持ち主の行動値を縮めた行
    prev = [e["av"] for e in a if e["turn_owner"] == owner and e["av"] < ta - 1e-6]
    prev_av = max(prev) if prev else 0.0
    nb = _nth_index(b, None)
    advances = []
    cnt = defaultdict(int)
    for e in a:
        cnt[(e["actor"], e["action"])] += 1
        if not (prev_av - 1e-6 <= e["av"] <= ta + 1e-6) or e["actor"] == owner:
            continue
        ub, ua = _ally(e["before"], owner), _ally(e["after"], owner)
        if not ub or not ua or ub["av_remaining"] is None or ua["av_remaining"] is None:
            continue
        cut = ub["av_remaining"] - ua["av_remaining"]
        if cut > 0.5:
            m = nb.get((e["actor"], e["action"], cnt[(e["actor"], e["action"])]))
            advances.append({"actor": e["actor"], "action": e["action"], "av": e["av"],
                             "cut": round(cut, 2),
                             "trial_av": m["av"] if m else None})
    return {"owner": owner, "trial_owner": owner_b, "orig_turn_av": ta, "trial_turn_av": tb,
            "prev_av": prev_av, "advances": advances}


def energy_trace(orig_route, trial_route, name: str, until_av: float) -> list:
    """name の EP の増え方が元と違った行（同じ k 回目の行動どうし）。"""
    a, b = orig_route["timeline"], trial_route["timeline"]
    def gains(tl):
        cnt = defaultdict(int)
        out = {}
        for e in tl:
            cnt[(e["actor"], e["action"])] += 1
            if e["av"] > until_av + 1e-6:
                continue
            ub, ua = _ally(e["before"], name), _ally(e["after"], name)
            if ub and ua:
                out[(e["actor"], e["action"], cnt[(e["actor"], e["action"])])] = (e, ua["energy"] - ub["energy"])
        return out
    ga, gb = gains(a), gains(b)
    rows = []
    for key in sorted(set(ga) | set(gb), key=lambda k: (ga.get(k) or gb.get(k))[0]["av"]):
        xa, xb = ga.get(key), gb.get(key)
        da = xa[1] if xa else 0.0
        db = xb[1] if xb else 0.0
        if abs(da - db) > 0.05:
            rows.append({"actor": key[0], "action": key[1], "k": key[2],
                         "av": (xa or xb)[0]["av"], "orig": round(da, 1), "trial": round(db, 1),
                         "in_orig": xa is not None, "in_trial": xb is not None})
    return rows


def ep_at(route, name, av):
    """av の時点（その時刻の最初の行の直前）の EP。"""
    last = None
    for e in route["timeline"]:
        if e["av"] > av + 1e-6:
            break
        last = e
        if abs(e["av"] - av) < 1e-6:
            u = _ally(e["before"], name)
            return u["energy"], u["max_energy"]
    u = _ally(last["after"], name) if last else None
    return (u["energy"], u["max_energy"]) if u else (None, None)


# ============================================================
# 行動の対応づけ（入れ替わり・移動・片側だけ）
# ============================================================

def align_actions(orig_tl: list, trial_tl: list, window: float = 30.0) -> list:
    """
    元と試作の行（行動）を「誰の・何の行動か」の並びとして最長共通部分列で対応づける。
    戻り値は表示順の行の列。各要素は
      {"o": 元の行番号 or None, "t": 試作の行番号 or None, "kind": 種類, "dav": AVのずれ}
    種類: "same"（同じ位置）/ "moved"（片側で消えて近くに現れた。入れ替わりを含む）
          / "only_o"（元だけ）/ "only_t"（試作だけ）
    """
    import difflib
    tok = lambda e: (e["actor"], e["action"])
    a = [tok(e) for e in orig_tl]
    b = [tok(e) for e in trial_tl]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    pairs, dels, ins = [], [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            pairs += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        else:
            dels += list(range(i1, i2))
            ins += list(range(j1, j2))
    # 消えた行と現れた行で、同じ行動が近い時刻にあれば「移動」とみなす
    moved = {}
    used = set()
    for i in dels:
        best = None
        for j in ins:
            if j in used or b[j] != a[i]:
                continue
            d = abs(trial_tl[j]["av"] - orig_tl[i]["av"])
            if d <= window and (best is None or d < best[0]):
                best = (d, j)
        if best is not None:
            moved[i] = best[1]
            used.add(best[1])
    # 片側だけの行どうしで、同じ時刻・同じ行動者のものは「置き換え」（別の手を選んだ）
    left_o = [i for i in dels if i not in moved]
    left_t = [j for j in ins if j not in used]
    replaced = {}
    for i in left_o:
        for j in left_t:
            if j in replaced.values():
                continue
            if (orig_tl[i]["actor"] == trial_tl[j]["actor"]
                    and abs(orig_tl[i]["av"] - trial_tl[j]["av"]) < 1e-6
                    and orig_tl[i].get("turn_phase") == trial_tl[j].get("turn_phase")):
                replaced[i] = j
                break
    used |= set(replaced.values())
    out = []
    for i, j in replaced.items():
        out.append({"o": i, "t": j, "kind": "replaced", "dav": 0.0})
    for i, j in pairs:
        out.append({"o": i, "t": j, "kind": "same",
                    "dav": round(trial_tl[j]["av"] - orig_tl[i]["av"], 1)})
    for i in dels:
        if i in replaced:
            continue
        if i in moved:
            j = moved[i]
            out.append({"o": i, "t": j, "kind": "moved",
                        "dav": round(trial_tl[j]["av"] - orig_tl[i]["av"], 1)})
        else:
            out.append({"o": i, "t": None, "kind": "only_o", "dav": None})
    for j in ins:
        if j not in used:
            out.append({"o": None, "t": j, "kind": "only_t", "dav": None})
    # 表示順: 試作の位置を優先し、元だけの行は元の時刻で差し込む
    def key(r):
        if r["t"] is not None:
            return (trial_tl[r["t"]]["av"], 0, r["t"])
        return (orig_tl[r["o"]]["av"], 1, r["o"])
    out.sort(key=key)
    return out
