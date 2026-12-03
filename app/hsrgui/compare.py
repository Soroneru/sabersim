"""Run の比較（/api/runs/compare）。指標の差分と、実行時点の条件（スナップショット）の差分。"""

from __future__ import annotations

from typing import Any

# スナップショットのうち、比べても意味のない欄（ID と、埋め込んだ取り込みデータの中身）
IGNORE_KEYS = {"id", "records"}


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in IGNORE_KEYS:
                continue
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list) and obj and any(isinstance(v, (dict, list)) for v in obj):
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def metrics(run: dict) -> dict:
    result = run.get("result") or {}
    routes = result.get("routes") or []
    best = routes[0] if routes else None
    st = result.get("stats") or {}
    return {
        "run_id": run["run_id"],
        "summary": run.get("summary", ""),
        "status": run.get("status"),
        "outcome": best["outcome"] if best else None,
        "clear_av": best["clear_av"] if best and best["outcome"] == "victory" else None,
        "rounds": best["rounds"] if best else None,
        "sp_used": best["sp_used"] if best else None,
        "ult_count": best["ult_count"] if best else None,
        "actions": sum(1 for e in best["timeline"] if e["actor"] and e["depth"] == 0) if best else None,
        "battles": st.get("battles"),
        "seconds": st.get("seconds"),
        "truncated": st.get("truncated"),
    }


def _normalized(snapshot: dict) -> dict:
    """
    古い Run（決定点の範囲を持たない頃のもの）は既定の範囲で探索していたので、
    既定値で埋めてから比べる。埋めないと「（なし）と true」の差が毎回並ぶ。
    """
    solver = snapshot.get("solver")
    if isinstance(solver, dict) and "decisions" not in solver:
        from .models import DecisionConfig
        snapshot = {**snapshot, "solver": {**solver, "decisions": DecisionConfig().model_dump()}}
    return snapshot


def compare_runs(runs: list[dict]) -> dict:
    if len(runs) < 2:
        raise ValueError("比較するには Run を2つ以上選んでください")
    rows = [metrics(r) for r in runs]
    base = rows[0]
    for row in rows:
        row["diff"] = {k: (round(row[k] - base[k], 2)
                           if isinstance(row[k], (int, float)) and isinstance(base[k], (int, float))
                           and not isinstance(row[k], bool) else None)
                       for k in ("clear_av", "rounds", "sp_used", "ult_count", "actions")}
    flats = [flatten(_normalized(r.get("snapshot") or {})) for r in runs]
    keys = sorted(set().union(*flats))
    cond = [{"path": k, "values": [f.get(k) for f in flats]}
            for k in keys if len({repr(f.get(k)) for f in flats}) > 1]
    return {"runs": rows, "condition_diff": cond}
