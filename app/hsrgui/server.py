"""ローカルサーバ（FastAPI）。127.0.0.1 だけで待ち受ける。"""

from __future__ import annotations

import asyncio
import json
import multiprocessing as mp
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__, paths
from . import assets, bridge, equipment, names
from .compare import compare_runs
from .fetch import FetchError
from .models import (ELEMENTS, EnemyLineup, EnemyPreset, PartyDef, RunRequest, StatDelta,
                     Workspace)
from .presets import PresetError, PresetStore
from .profiles import ProfileError, kit_status, summary as profile_summary
from .runner import job_main
from .storage import Storage

storage = Storage()
preset_store = PresetStore()
_processes: dict[str, mp.Process] = {}

app = FastAPI(title="HSR 最速撃破シミュレーター", version=__version__)
from .whatif_api import router as _whatif_router
app.include_router(_whatif_router)


@app.middleware("http")
async def protect_local_api(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    if ((origin is not None and origin != f"http://{request.headers['host']}")
            or site in ("same-site", "cross-site")):
        return JSONResponse(status_code=403, content={"detail": "別オリジンからのアクセスは受け付けません"})
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-store")
    return response


# Vite の同一オリジンプロキシでは localhost も使う。
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "入力の形式を確認してください"})


def _recover_stale_runs() -> None:
    """前回のサーバ終了で取り残された running を failed にする。"""
    for item in storage.list_runs():
        if item["status"] == "running" and item["run_id"] not in _processes:
            run = storage.load_run(item["run_id"])
            run["status"] = "failed"
            run["error"] = "サーバの再起動で中断されました"
            storage.save_run(run)


_recover_stale_runs()


# ---------------- メタ・ワークスペース ----------------

@app.get("/api/meta")
def meta() -> dict:
    return {
        "elements": list(ELEMENTS),
        "enka_files": bridge.list_enka_files(),
        "providers": ["enka", "mihomo"],
        "stat_delta_fields": list(StatDelta.model_fields.keys()),
        "round1_av": bridge.ROUND1_AV,
        "round_av": bridge.ROUND_AV,
    }


@app.get("/api/names")
def display_names() -> dict:
    """画面に出す日本語名を StarRailRes から引く。"""
    return names.display_names()


@app.get("/api/workspace")
def get_workspace() -> dict:
    ws = storage.load_workspace()
    # 古い形の編成（1回分の取り込みに結び付けていた）を UID + 装備を持つ形へ移す
    if any([bridge.migrate_party(p) for p in ws.problem.parties]):
        storage.save_workspace(ws)
    return ws.model_dump()


@app.put("/api/workspace")
def put_workspace(ws: Workspace) -> dict:
    storage.save_workspace(ws)
    return {"ok": True}


# ---------------- プレビュー・単発シミュレーション ----------------

@app.post("/api/preview/party")
def preview_party(party: PartyDef) -> dict:
    try:
        return bridge.party_preview(party)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}")


class RelicCandidatesRequest(BaseModel):
    party: PartyDef
    avatar_id: int
    slot: str


@app.post("/api/preview/relic-candidates")
def party_relic_candidates(req: RelicCandidatesRequest) -> dict:
    try:
        return bridge.relic_candidates(req.party, req.avatar_id, req.slot)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}")


class TurnOrderRequest(BaseModel):
    party: PartyDef
    lineup: EnemyLineup
    horizon: float = 250.0


@app.post("/api/preview/turn-order")
def preview_turn_order(req: TurnOrderRequest) -> list:
    try:
        return bridge.turn_order_preview(req.party, req.lineup, req.horizon)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}")


class SimulateRequest(BaseModel):
    party: PartyDef
    lineup: EnemyLineup
    script: list[Any] = []
    max_time: float = 400.0
    crit_mode: str = "expected"
    decisions: Optional[dict] = None     # 探索したときの決定点の範囲（DecisionConfig.to_engine()）


@app.post("/api/simulate")
def simulate(req: SimulateRequest) -> dict:
    try:
        return bridge.replay(req.party, req.lineup, req.script, req.max_time, req.crit_mode,
                             req.decisions)
    except Exception as exc:
        raise HTTPException(400, f"{type(exc).__name__}: {exc}")


# ---------------- 取り込み（プロフィール） ----------------

class FetchRequest(BaseModel):
    uid: str
    source: str = "enka"


def _character_view(rec: dict, override: Optional[dict]) -> dict:
    from core.stats import effective_stats, final_atk, final_def, final_hp, final_spd
    factory, missing = kit_status(rec)
    view = {
        "avatar_id": rec["avatar_id"], "name": assets.display_name(rec.get("character_name")), "tag": rec.get("tag"),
        "level": rec["level"], "eidolon": rec["eidolon"], "assist": rec.get("assist", False),
        "light_cone": (None if not rec.get("light_cone") else
                       {"name": rec["light_cone"].get("name"),
                        "superimpose": rec["light_cone"].get("superimpose"),
                        "level": rec["light_cone"].get("level")}),
        "relic_sets": rec.get("relic_sets", []),
        "kit": factory, "missing": missing,
        "reference_stats": rec.get("reference_stats"),
        "override": override, "element": None, "path": None, "stats": None, "error": None,
    }
    try:
        m = bridge.enka_party.build_character_from_record(rec)
        s = effective_stats(m)
        view.update(element=m.element, path=m.path, max_energy=m.max_energy, stats={
            "hp": round(final_hp(m), 1), "atk": round(final_atk(m), 1),
            "def": round(final_def(m), 1), "spd": round(final_spd(m), 2),
            "crit_rate": round(s.crit_rate, 4), "crit_dmg": round(s.crit_dmg, 4),
            "break_effect": round(s.break_effect, 4), "energy_regen": round(s.energy_regen, 4),
            "effect_hit": round(s.effect_hit, 4)})
    except Exception as exc:  # sabersim で組めないキャラ（最大EPが無い等）
        view["error"] = f"{type(exc).__name__}: {exc}"
    return view


def _profile_detail(profile: dict) -> dict:
    out = profile_summary(profile)
    out["characters"] = [_character_view(r, profile["overrides"].get(str(r["avatar_id"])))
                         for r in profile["data"]["characters"]]
    return out


@app.get("/api/profiles")
def list_profiles() -> list:
    return bridge.profile_store().list()


@app.post("/api/profiles/fetch")
def fetch_profile(req: FetchRequest) -> dict:
    try:
        profile, cached = bridge.profile_store().fetch(req.uid, req.source)
    except FetchError as exc:
        code = exc.code if isinstance(exc.code, int) else 502
        raise HTTPException(code if 400 <= code < 600 else 502, exc.message)
    except ProfileError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(500, f"取り込みに失敗しました（{type(exc).__name__}）") from None
    detail = _profile_detail(profile)
    detail["cached"] = cached
    try:
        detail["inventory"] = equipment.inventory_store().merge_import(
            profile["uid"], profile["id"], profile["data"]["characters"])
    except Exception:  # 所持品の更新に失敗しても取り込み自体は成功として返す
        detail["inventory"] = {"error": "所持品の更新に失敗しました"}
    return detail


@app.get("/api/profiles/{profile_id}")
def get_profile(profile_id: str) -> dict:
    try:
        return _profile_detail(bridge.profile_store().load(profile_id))
    except ProfileError as exc:
        raise HTTPException(404, str(exc))


class ProfilePatch(BaseModel):
    label: str


@app.patch("/api/profiles/{profile_id}")
def patch_profile(profile_id: str, req: ProfilePatch) -> dict:
    try:
        return profile_summary(bridge.profile_store().set_label(profile_id, req.label))
    except ProfileError as exc:
        raise HTTPException(404, str(exc))


@app.patch("/api/profiles/{profile_id}/{avatar_id}")
def patch_profile_character(profile_id: str, avatar_id: int, delta: StatDelta) -> dict:
    try:
        profile = bridge.profile_store().set_override(profile_id, avatar_id, delta)
    except ProfileError as exc:
        raise HTTPException(404, str(exc))
    return _profile_detail(profile)


@app.delete("/api/profiles/{profile_id}")
def delete_profile(profile_id: str) -> dict:
    try:
        bridge.profile_store().delete(profile_id)
    except ProfileError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


# ---------------- 装備（光円錐の一覧・遺物の所持品） ----------------

@app.get("/api/catalog/light-cones")
def light_cone_catalog() -> list:
    try:
        return equipment.light_cone_catalog()
    except FetchError as exc:
        raise HTTPException(502, exc.message)


@app.get("/api/catalog/relics")
def relic_catalog() -> dict:
    try:
        sets = equipment.relic_sets_catalog()
    except FetchError as exc:
        raise HTTPException(502, exc.message)
    return {"sets": sets, **equipment.relic_form_options()}


def _inventory_view(uid: str) -> dict:
    store = equipment.inventory_store()
    profiles = [bridge.profile_store().load(p["id"]) for p in bridge.profile_store().list()
                if p["uid"] == uid]
    store.sync_profiles(uid, profiles)
    inv = store.load(uid)
    names_by_id = {}
    for prof in profiles:
        for c in prof["data"]["characters"]:
            names_by_id.setdefault(int(c["avatar_id"]), assets.display_name(c.get("character_name")))
    relics = []
    for r in inv["relics"]:
        wb = r.get("worn_by")
        relics.append({**r, "worn_by_name": names_by_id.get(int(wb[0])) if wb else None})
    return {"uid": uid, "relics": relics}


@app.get("/api/roster/{uid}")
def get_roster(uid: str) -> dict:
    """UID の手持ちのキャラ（キャラごとに最新の取り込み）と、最後に取り込んだときの装備。"""
    try:
        roster = bridge.profile_store().roster(uid)
        seen = bridge.last_seen_loadouts(uid)
    except (ValueError, OSError):
        raise HTTPException(400, "取り込みデータを読み込めませんでした") from None
    chars = [{"avatar_id": aid, "name": assets.display_name(rec.get("character_name")),
              "fetched_at": prof["fetched_at"], "loadout": seen[str(aid)].model_dump()}
             for aid, (rec, prof) in roster.items()]
    chars.sort(key=lambda c: c["fetched_at"], reverse=True)
    return {"uid": uid, "characters": chars}


@app.get("/api/inventory/{uid}")
def get_inventory(uid: str) -> dict:
    try:
        return _inventory_view(uid)
    except equipment.EquipmentError as exc:
        raise HTTPException(400, str(exc))


class ManualRelicRequest(BaseModel):
    set_id: int
    slot: str
    main_property: str
    substats: list[dict] = []


@app.post("/api/inventory/{uid}/relics")
def add_relic(uid: str, req: ManualRelicRequest) -> dict:
    try:
        relic = equipment.make_manual_relic(req.set_id, req.slot, req.main_property, req.substats)
        entry = equipment.inventory_store().add_manual(uid, relic)
    except equipment.EquipmentError as exc:
        raise HTTPException(400, str(exc))
    return entry


@app.delete("/api/inventory/{uid}/relics/{relic_id}")
def delete_relic(uid: str, relic_id: str) -> dict:
    try:
        equipment.inventory_store().delete(uid, relic_id)
    except equipment.EquipmentError as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


# ---------------- 敵プリセット ----------------

@app.get("/api/presets/enemies")
def list_presets() -> list:
    return [p.model_dump() for p in preset_store.list()]


@app.post("/api/presets/enemies")
def create_preset(p: EnemyPreset) -> dict:
    return preset_store.create(p).model_dump()


@app.put("/api/presets/enemies/{preset_id}")
def update_preset(preset_id: str, p: EnemyPreset) -> dict:
    try:
        return preset_store.update(preset_id, p).model_dump()
    except PresetError as exc:
        raise HTTPException(403, str(exc))
    except KeyError:
        raise HTTPException(404, "プリセットが見つかりません")


@app.delete("/api/presets/enemies/{preset_id}")
def delete_preset(preset_id: str) -> dict:
    try:
        preset_store.delete(preset_id)
    except PresetError as exc:
        raise HTTPException(403, str(exc))
    except KeyError:
        raise HTTPException(404, "プリセットが見つかりません")
    return {"ok": True}


# ---------------- Run ----------------

@app.get("/api/runs")
def list_runs() -> list:
    return storage.list_runs()


@app.post("/api/runs")
def create_run(req: RunRequest) -> dict:
    ws = storage.load_workspace()
    solver = next((s for s in ws.solvers if s.id == req.solver_id), None)
    if solver is None:
        raise HTTPException(404, "ソルバー設定が見つかりません")
    party = next((p for p in ws.problem.parties if p.id == solver.party_id), None)
    lineup = next((e for e in ws.problem.enemy_lineups if e.id == solver.enemy_lineup_id), None)
    if party is None or lineup is None:
        raise HTTPException(400, "ソルバー設定にパーティと敵編成を紐付けてください")
    try:
        if party.source == "profile":
            # 条件のスナップショットに取り込みデータを埋め込む（後で取り直しても再生できる）
            party = party.model_copy(update={"records": bridge.resolve_records(party)})
        bridge.build_party(party)
        bridge.build_waves(lineup)
    except Exception as exc:
        raise HTTPException(400, f"問題定義に誤りがあります: {exc}")
    run = storage.create_run(solver, party, lineup)
    ctx = mp.get_context("spawn")
    proc = ctx.Process(target=job_main, args=(str(storage.run_path(run["run_id"])),),
                       daemon=False)
    proc.start()
    _processes[run["run_id"]] = proc
    return {k: run[k] for k in ("run_id", "solver_id", "solver_name", "summary", "status",
                                "best_clear_av", "best_outcome", "started_at", "finished_at")}


@app.get("/api/runs/compare")
def compare(ids: str) -> dict:
    runs = []
    for rid in [x for x in ids.split(",") if x]:
        try:
            runs.append(storage.load_run(rid))
        except (ValueError, FileNotFoundError):
            raise HTTPException(404, f"Run が見つかりません: {rid}")
    try:
        return compare_runs(runs)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    try:
        return storage.load_run(run_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Run が見つかりません")


@app.delete("/api/runs/{run_id}/job")
@app.post("/api/runs/{run_id}/stop")
def stop_run(run_id: str) -> dict:
    wd = storage.workdir(run_id)
    wd.mkdir(parents=True, exist_ok=True)
    (wd / "cancel").write_text("1", encoding="utf-8")
    return {"ok": True}


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str) -> dict:
    proc = _processes.get(run_id)
    if proc is not None and proc.is_alive():
        raise HTTPException(409, "実行中の Run は削除できません。先に停止してください")
    storage.delete_run(run_id)
    _processes.pop(run_id, None)
    return {"ok": True}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, start: int = 0):
    """SSE。events.jsonl を start 行目から流し、done で閉じる。"""
    try:
        path = storage.workdir(run_id) / "events.jsonl"
    except ValueError:
        raise HTTPException(404, "Run が見つかりません")

    async def gen():
        line_no = 0
        idle = 0
        while True:
            lines = []
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    lines = f.readlines()
            new = lines[max(start, line_no):]
            line_no = max(start, line_no) + len(new)
            finished = False
            for ln in new:
                ln = ln.strip()
                if not ln:
                    continue
                yield f"data: {ln}\n\n"
                if json.loads(ln).get("kind") == "done":
                    finished = True
            if finished:
                return
            proc = _processes.get(run_id)
            if not new:
                idle += 1
                if (proc is None or not proc.is_alive()) and idle > 10:
                    try:
                        status = storage.load_run(run_id).get("status")
                    except Exception:
                        status = "failed"
                    if status != "running":
                        yield f"data: {json.dumps({'kind': 'done', 'status': status})}\n\n"
                        return
                if idle % 30 == 0:
                    yield ": keepalive\n\n"
            else:
                idle = 0
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


# ---------------- アイコン画像 ----------------

@app.get("/api/asset/{kind}/{key}")
def asset(kind: str, key: str):
    """キャラの顔・属性・運命のアイコン（assets.py）。初回だけ取得し、以後はキャッシュを返す。
    取れないときは 404（画面は頭文字の丸などで代える）。"""
    f = assets.get(kind, key)
    if f is None:
        raise HTTPException(404, "アイコンがありません")
    return FileResponse(f, media_type="image/png",
                        headers={"Cache-Control": "public, max-age=604800"})


# ---------------- 静的ファイル（ビルド済みのGUI） ----------------

if paths.WEB_DIST_DIR.exists():
    app.mount("/assets", StaticFiles(directory=paths.WEB_DIST_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        # index.html は毎回確かめさせる。キャッシュされると、GUI を作り直した後も
        # 古い画面（古い assets/*.js）が読み込まれ、新しいサーバーと噛み合わなくなる
        return FileResponse(paths.WEB_DIST_DIR / "index.html",
                            headers={"Cache-Control": "no-cache"})
