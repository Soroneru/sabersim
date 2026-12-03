"""手順エディタの API。whatif.py を呼ぶだけで、エンジンには触れない。"""
from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import whatif
from .storage import Storage
from .models import EnemyLineup, PartyDef, SolverConfig

router = APIRouter()


def _load(run_id: str, route: int):
    try:
        r = Storage().load_run(run_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Run が見つかりません")
    if not r.get("result"):
        raise HTTPException(400, "結果のない Run です")
    snap = r["snapshot"]
    P = PartyDef(**snap["party"]); L = EnemyLineup(**snap["lineup"]); C = SolverConfig(**snap["solver"])
    rt = r["result"]["routes"][route]
    return P, L, C, rt


def _ident_out(ident):
    """判断の身元を JSON にする（タプルは配列になる）"""
    return json.loads(json.dumps(ident)) if ident is not None else None


def _ident_in(x):
    """JSON の配列から判断の身元（入れ子のタプル）に戻す"""
    return tuple(_ident_in(v) for v in x) if isinstance(x, list) else x


def _attach(tl, trace, notes, sources=None, idents=None):
    """決定点を行に付ける。行番号 -> タグ、ターン -> 見送り"""
    tags, holds, used = {}, {}, set()
    for k, (d, n) in enumerate(zip(trace, notes)):
        src = sources[k] if sources else None
        base = {"dec": k, "src": src, "kind": d.kind, "actor": d.actor,
                "options": list(d.options), "chosen": d.chosen, "av": round(d.elapsed_av, 1),
                "phase": n.phase, "ident": _ident_out(idents[k]) if idents else None}
        if d.kind == "action":
            for i, e in enumerate(tl):
                if (e["turn_id"] == n.turn_id and e["actor"] == d.actor
                        and e["turn_phase"] == "main_action" and i not in used):
                    used.add(i); tags[i] = base; break
        elif d.kind == "ultimate_order":
            if d.chosen is None:
                holds.setdefault(n.turn_id, []).append(base)
            else:
                for i, e in enumerate(tl):
                    if (e["turn_id"] == n.turn_id and e["actor"] == d.chosen
                            and e["action"] == "ultimate" and i not in used):
                        used.add(i); tags[i] = base; break
    return ({str(k): v for k, v in tags.items()}, {str(k): v for k, v in holds.items()})


@router.get("/api/runs/{run_id}/steps")
def steps(run_id: str, route: int = 0) -> dict:
    P, L, C, rt = _load(run_id, route)
    plan, _ = whatif.annotate(P, L, rt["full_script"], C.effective_max_time(), C.crit_mode, C.decisions.to_engine())
    tags, holds = _attach(rt["timeline"], plan.trace, plan.notes, idents=plan.idents)
    return {"tags": tags, "holds": holds}


class WhatIfRequest(BaseModel):
    route: int = 0
    index: int
    choice: Optional[Any] = None


@router.post("/api/runs/{run_id}/whatif")
def what_if(run_id: str, req: WhatIfRequest) -> dict:
    P, L, C, rt = _load(run_id, req.route)
    try:
        w = whatif.what_if(P, L, rt["full_script"], req.index, req.choice,
                           C.effective_max_time(), C.crit_mode, C.decisions.to_engine())
    except AssertionError as exc:
        raise HTTPException(500, str(exc))
    ot, tt = rt["timeline"], w["route"]["timeline"]
    otags, oholds = _attach(ot, w["base_trace"], w["base_notes"])
    ttags, tholds = _attach(tt, w["trace"], w["notes"], w["sources"])
    blocked = {}
    for x in w["issues"]:
        n = w["notes"][x.index] if x.index is not None and x.index < len(w["notes"]) else None
        if n:
            blocked.setdefault(str(n.turn_id), []).append(
                {"kind": x.kind, "actor": x.actor, "wanted": x.wanted, "reason": x.reason})
    d0 = w["base_trace"][req.index]
    return {
        "index": req.index, "kind": d0.kind, "actor": d0.actor, "from": d0.chosen, "to": req.choice,
        "av": round(d0.elapsed_av, 1),
        "route": w["route"], "align": whatif.align_actions(ot, tt),
        "otags": otags, "oholds": oholds, "ttags": ttags, "tholds": tholds,
        "blocked": blocked,
        "lost": [{"kind": x.kind, "actor": x.actor, "reason": x.reason} for x in w["lost"]],
        "late": sum(1 for s in w["sources"] if s == "late"),
        "newk": sum(1 for s in w["sources"] if s == "new"),
        "script": w["script"],
    }


class ChainRequest(BaseModel):
    route: int = 0
    # [[判断の身元, 選ぶ手], ...] を変更した順に。列 k は先頭 k 個の変更をかけた結果
    edits: list = []


@router.post("/api/runs/{run_id}/chain")
def chain(run_id: str, req: ChainRequest) -> dict:
    """元の手順 ＋ 変更リストで、変更を1つずつ足した各段階の結果を返す。
    変えていない判断はいつも元から引き継ぐので、元の手に戻せば元に戻る。"""
    P, L, C, rt = _load(run_id, req.route)
    MT, CM, DS = C.effective_max_time(), C.crit_mode, C.decisions.to_engine()
    base_plan, _ = whatif.annotate(P, L, rt["full_script"], MT, CM, DS)
    tags, holds = _attach(rt["timeline"], base_plan.trace, base_plan.notes, idents=base_plan.idents)
    cols = [{"route": rt, "tags": tags, "holds": holds, "blocked": {}, "unapplied": [],
             "change": None, "align": None, "edits": 0}]
    prev_tl = rt["timeline"]
    prev_choice = {i: d.chosen for i, d in zip(base_plan.idents, base_plan.trace)}
    edits: dict = {}
    for k, (raw_ident, choice) in enumerate(req.edits):
        ident = _ident_in(raw_ident)
        edits[ident] = choice
        try:
            w = whatif.what_if_multi(P, L, rt["full_script"], edits, MT, CM, DS)
        except AssertionError as exc:
            raise HTTPException(500, str(exc))
        tl = w["route"]["timeline"]
        ttags, tholds = _attach(tl, w["trace"], w["notes"], w["sources"], w["idents"])
        blocked = {}
        for x in w["issues"]:
            n = w["notes"][x.index] if x.index is not None and x.index < len(w["notes"]) else None
            if n:
                blocked.setdefault(str(n.turn_id), []).append(
                    {"kind": x.kind, "actor": x.actor, "wanted": x.wanted, "reason": x.reason})
        # この段で足した変更（直前の段で何だったか → 何にしたか）
        di = next((i for i, x in enumerate(w["idents"]) if x == ident), None)
        d = w["trace"][di] if di is not None else None
        change = {"kind": ident[1], "actor": ident[2], "from": prev_choice.get(ident), "to": choice,
                  "av": round(d.elapsed_av, 1) if d else None, "dec": di,
                  "applied": ident not in w["unapplied"] and ident in w["edits"],
                  "reverted": ident not in w["edits"]}
        cols.append({"route": w["route"], "tags": ttags, "holds": tholds, "blocked": blocked,
                     "unapplied": [_ident_out(x) for x in w["unapplied"]],
                     "change": change, "align": whatif.align_actions(prev_tl, tl),
                     "edits": len(w["edits"]), "script": w["script"]})
        prev_tl = tl
        prev_choice = {i: d.chosen for i, d in zip(w["idents"], w["trace"])}
    return {"cols": cols}


@router.post("/api/runs/{run_id}/chain/save")
def chain_save(run_id: str, req: ChainRequest) -> dict:
    """変更リストをすべてかけた手順を、新しい Run として保存する。元の Run は変えない。"""
    from datetime import datetime, timezone
    st = Storage()
    try:
        src = st.load_run(run_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Run が見つかりません")
    P, L, C, rt = _load(run_id, req.route)
    MT, CM, DS = C.effective_max_time(), C.crit_mode, C.decisions.to_engine()
    edits = {}
    for raw, choice in req.edits:
        edits[_ident_in(raw)] = choice
    if not edits:
        raise HTTPException(400, "変更がありません")
    try:
        w = whatif.what_if_multi(P, L, rt["full_script"], edits, MT, CM, DS)
    except AssertionError as exc:
        raise HTTPException(500, str(exc))
    n = len(w["edits"])
    route = w["route"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_id = st.next_run_id()
    run = {
        "run_id": new_id,
        "solver_id": src.get("solver_id"),
        "solver_name": f"{run_id} ＋{n}手",
        "summary": f"手順編集: {run_id}（{src.get('solver_name')}）に {n} 手の変更 / {src.get('summary', '')}",
        "status": "done",
        "best_clear_av": route["clear_av"] if route["outcome"] == "victory" else None,
        "best_outcome": route["outcome"],
        "started_at": now,
        "finished_at": now,
        "snapshot": src["snapshot"],
        "result": {
            "routes": [route],
            "stats": {"battles": 0, "pruned": None, "dropped": None, "depth": len(route["full_script"]),
                      "truncated": False, "stopped_by": None, "seconds": 0, "cancelled": False,
                      "victories_found": 0, "kit_default_av": None, "kit_default_outcome": None},
        },
        "derived_from": {"run_id": run_id, "route": req.route, "edits": n,
                         "edit_list": [[_ident_out(k), v] for k, v in w["edits"].items()],
                         "base_clear_av": rt["clear_av"]},
    }
    st.save_run(run)
    return {"run_id": new_id, "clear_av": route["clear_av"], "outcome": route["outcome"], "edits": n}
