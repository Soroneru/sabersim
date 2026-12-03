"""sabersim のエンジンを GUI 用の形で呼ぶブリッジ。

ここがやること
  - GUI のワークスペースモデル（PartyDef / EnemyLineup）から sabersim の
    Party と敵ウェーブを組み立てる
  - 決定点の台本（script）を1本再生し、タイムライン表示用の行（TimelineEntry）を作る
  - 編成のプレビュー（最終ステータス、Enka 取り込みの不足）を返す

sabersim のファイルは書き換えない。行動値テーブルを取るために
BattleContext.reserve_row を「再生のときだけ」包む（ログは観測専用という
sabersim の不変条件5を守り、戦闘の挙動には一切触れない）。
"""

from __future__ import annotations

import contextlib
import math
from pathlib import Path
from typing import Any, Iterable

from . import paths  # noqa: F401  sabersim を sys.path に入れる
from .models import EnemyDef, EnemyLineup, PartyDef, SolverConfig, StatDelta
from . import assets

import enka_party
import hsr_sim
from characters.plan_options import action_options, decision_kinds
from core import context as core_context
from core.engine import (AP_THRESHOLD, PERMANENT, Buff, Enemy, Party, current_max_hp, current_spd,
                         run_simulation)
from core.decisions import DecisionScope
from core.policies import Plan
from core.rng import CRIT_EXPECTED, SimSettings
from core.stats import (EnemyStats, Stats, buff_stats, effective_stats, final_atk, final_def,
                        final_hp, final_spd)

ENKA_DIR = paths.SABERSIM_DIR / "gear" / "data" / "enka"
MANUAL_BUFF_NAME = "GUI_manual_adjust"
PROFILE_BUFF_NAME = "GUI_profile_adjust"
ALWAYS_CRIT_BUFF_NAME = "GUI_always_crit"

ROUND1_AV = 150.0
ROUND_AV = 100.0


# ============================================================
# ラウンド
# ============================================================

def round_index(av: float) -> int:
    """0始まりのラウンド番号。第1ラウンドは [0,150)、以降 100 ずつ。
    境界ちょうど（150.0）は次のラウンドに入る。"""
    if av < ROUND1_AV - 1e-9:
        return 0
    return 1 + int(math.floor((av - ROUND1_AV) / ROUND_AV + 1e-9))


def round_boundaries(max_av: float) -> list[float]:
    out, b = [], ROUND1_AV
    while b <= max_av + ROUND_AV:
        out.append(b)
        b += ROUND_AV
    return out


# ============================================================
# 編成と敵の組み立て
# ============================================================

def list_enka_files() -> list[str]:
    if not ENKA_DIR.exists():
        return []
    return sorted(p.name for p in ENKA_DIR.glob("*.json")
                  if not p.name.endswith(".source.json"))


def _enka_path(name: str) -> Path:
    p = (ENKA_DIR / name).resolve()
    if p.parent != ENKA_DIR.resolve() or not p.exists():
        raise ValueError(f"Enka の取り込みファイルが見つかりません: {name}")
    return p


def _delta_stats(delta: StatDelta) -> Stats:
    return Stats(**delta.model_dump())


_stores: dict = {}


def profile_store():
    from .profiles import ProfileStore
    root = str(paths.USER_DATA_DIR)
    if root not in _stores:
        _stores[root] = ProfileStore(paths.USER_DATA_DIR)
    return _stores[root]


def party_uid(pdef: PartyDef) -> str:
    """source="profile" の編成の UID。古い形（profile_id だけ）はそのプロフィールの UID。"""
    if pdef.uid:
        return pdef.uid
    if pdef.profile_id:
        return profile_store().load(pdef.profile_id)["uid"]
    raise ValueError("UID が選ばれていません")


def resolve_records(pdef: PartyDef) -> list[dict]:
    """
    source="profile" の編成が使う取り込みデータ（装備を当てた後）。
    キャラは UID の取り込みデータのうち最新、装備は編成が持つ loadouts。
    スナップショットに埋め込み済みならそれを使う。
    """
    if pdef.records is not None:
        return pdef.records
    if not pdef.members:
        raise ValueError("キャラを選んでください")
    if len(pdef.members) > 4:
        raise ValueError("パーティは最大4名です")
    from . import equipment
    if pdef.uid:
        uid = pdef.uid
        records = profile_store().roster_records(uid, pdef.members)
    else:   # 古い形: 1回分の取り込み（migrate_party で uid の形へ移す）
        if not pdef.profile_id:
            raise ValueError("UID が選ばれていません")
        uid = profile_store().load(pdef.profile_id)["uid"]
        records = profile_store().records(pdef.profile_id, pdef.members)
    loadouts = {k: v for k, v in (pdef.loadouts or {}).items() if not v.is_empty()}
    if not loadouts:
        return records
    need_relics = any(v.relics for v in loadouts.values())
    inventory = inventory_for(uid) if need_relics else {}
    res = equipment.static_data.load_equipment() if any(
        v.light_cone for v in loadouts.values()) else None
    return [equipment.apply_loadout(rec, loadouts.get(str(rec["avatar_id"])), inventory, res)
            for rec in records]


def inventory_for(uid: str) -> dict:
    """UID の所持品（遺物 ID -> 遺物）。まだ所持品に入れていない取り込みがあれば先に入れる。"""
    from . import equipment
    store = equipment.inventory_store()
    ids = [p["id"] for p in profile_store().list() if p["uid"] == str(uid)]
    if set(ids) - set(store.load(uid)["synced_profiles"]):
        store.sync_profiles(uid, [profile_store().load(i) for i in ids])
    return store.relics_by_id(uid)


def last_seen_loadouts(uid: str) -> dict:
    """avatar_id（文字列）-> 最後に取り込んだときの装備（Loadout）。"""
    from . import equipment
    return {str(aid): equipment.loadout_from_record(rec)
            for aid, (rec, _prof) in profile_store().roster(uid).items()}


def migrate_party(pdef: PartyDef) -> bool:
    """
    古い形の編成（1回分の取り込み + そこからの付け替え）を、UID + 装備をそのまま持つ形へ移す。
    装備は今見えているもの（その回の装備 + 付け替え）を書き出すので、編成の中身は変わらない。
    メンバーの装備が欠けていれば、最後に取り込んだときの装備で埋める。変えたら True。
    """
    if pdef.source != "profile" or pdef.records is not None:
        return False
    from . import equipment
    changed = False
    try:
        if not pdef.uid:
            if not pdef.profile_id:
                return False
            old = profile_store().records(pdef.profile_id, pdef.members) if pdef.members else []
            uid = profile_store().load(pdef.profile_id)["uid"]
            inv = inventory_for(uid)
            res = equipment.static_data.load_equipment()
            new = {}
            for rec in old:
                key = str(rec["avatar_id"])
                applied = equipment.apply_loadout(rec, pdef.loadouts.get(key), inv, res)
                new[key] = equipment.loadout_from_record(applied)
            pdef.loadouts = new
            pdef.uid = uid
            changed = True
        missing = [aid for aid in pdef.members if not _is_full(pdef.loadouts.get(str(aid)))]
        if missing:
            seen = last_seen_loadouts(pdef.uid)
            for aid in missing:
                cur = pdef.loadouts.get(str(aid))
                base = seen.get(str(aid))
                if base is None:
                    continue
                if cur is not None:   # 付け替えた部分は残し、欠けた部分だけ埋める
                    base = base.model_copy(update={
                        "light_cone": cur.light_cone or base.light_cone,
                        "relics": {**base.relics, **cur.relics}})
                pdef.loadouts[str(aid)] = base
                changed = True
    except (ValueError, OSError):
        return changed   # プロフィールが消えているなど。画面でエラーを出す
    return changed


def _is_full(lo) -> bool:
    from .equipment import SLOT_ORDER
    return lo is not None and lo.light_cone is not None and all(s in lo.relics for s in SLOT_ORDER)


def build_party(pdef: PartyDef, crit_mode: str = "expected") -> Party:
    """PartyDef から sabersim の Party を毎回新しく作る（探索の評価ごとに呼ばれる）。"""
    if pdef.source == "profile":
        records = resolve_records(pdef)
        members = []
        for rec in records:
            m = enka_party.build_character_from_record(rec)
            if rec.get("manual_delta"):
                delta = StatDelta(**rec["manual_delta"])
                if not delta.is_zero():
                    m.buffs.append(Buff(name=PROFILE_BUFF_NAME, duration=PERMANENT,
                                        stats=_delta_stats(delta)))
            members.append(m)
        names = [m.name for m in members]
        if len(set(names)) != len(names):
            raise ValueError(f"同じ名前のキャラが2人います: {names}")
        party = Party(members=members, shared_sp=enka_party.SHARED_SP)
    elif pdef.source == "enka":
        if not pdef.enka_file:
            raise ValueError("Enka の取り込みファイルが選ばれていません")
        party = enka_party.build_party(str(_enka_path(pdef.enka_file)))
    else:
        party = hsr_sim.build_party()

    if pdef.order:
        by_name = {m.name: m for m in party.members}
        ordered = [by_name[n] for n in pdef.order if n in by_name]
        rest = [m for m in party.members if m.name not in pdef.order]
        party.members[:] = ordered + rest

    for m in party.members:
        if m.name in pdef.techniques:
            m.use_technique = bool(pdef.techniques[m.name])
        delta = pdef.deltas.get(m.name)
        if delta is not None and not delta.is_zero():
            m.buffs.append(Buff(name=MANUAL_BUFF_NAME, duration=PERMANENT,
                                stats=_delta_stats(delta)))
        if crit_mode == "always":
            # 期待値モードで会心率を100%以上にすると「確定会心」と同じ値になる
            m.buffs.append(Buff(name=ALWAYS_CRIT_BUFF_NAME, duration=PERMANENT,
                                stats=Stats(crit_rate=1.0)))
    return party


def build_enemy(edef: EnemyDef, name: str) -> Enemy:
    weaknesses = tuple(w for w in edef.weaknesses if w)
    return Enemy(
        name=name, spd=float(edef.spd), hp=float(edef.hp), max_hp=float(edef.hp),
        flat_damage=float(edef.flat_damage),
        stats=EnemyStats(level=int(edef.level), max_toughness=float(edef.max_toughness),
                         weaknesses=weaknesses, res=dict(edef.res)),
    )


def build_waves(lineup: EnemyLineup) -> list[list[Enemy]]:
    waves = []
    for wi, wave in enumerate(lineup.waves):
        built = [build_enemy(e, f"W{wi + 1}E{ei + 1}") for ei, e in enumerate(wave.enemies)]
        if built:
            waves.append(built)
    if not waves:
        raise ValueError("敵編成に敵がいません")
    return waves


def settings_for(config: SolverConfig | None = None) -> SimSettings:
    # 探索の比較を成立させるため、会心は常に期待値（sabersim plan_search と同じ）。
    return SimSettings(crit_mode=CRIT_EXPECTED)


# ============================================================
# プレビュー
# ============================================================

def battle_start_av(pdef: PartyDef, waves: list | None = None) -> dict:
    """
    戦闘開始の処理（初期EP・on_battle_start・秘技・開始時の反応）まで進めた時点で、
    各味方が最初に行動するまでの行動値。キャラ名 -> 行動値。
    ウェンワークの繰り上げや開始時の速度バフを含む（10000÷速度ではない）。
    エンジンの run_simulation を max_time<0 で呼び、開始処理だけを走らせる
    （開始処理を写して書くと、エンジンとずれるため）。
    """
    party = build_party(pdef)
    if waves is None:
        waves = [[build_enemy(EnemyDef(), "E1")]]
    run_simulation(party, waves, max_time=-1.0, settings=settings_for())
    out = {}
    for m in party.members:
        spd = current_spd(m)
        out[m.name] = (round(max(0.0, (AP_THRESHOLD - m.action_point) / spd), 2)
                       if spd > 0 else None)
    return out


def member_stats(m) -> dict:
    """表示用の最終ステータス（戦闘外。遺物・光円錐・補正込み）。"""
    s = effective_stats(m)
    return {
        "hp": round(final_hp(m), 1), "atk": round(final_atk(m), 1),
        "def": round(final_def(m), 1), "spd": round(final_spd(m), 2),
        "crit_rate": round(s.crit_rate, 4), "crit_dmg": round(s.crit_dmg, 4),
        "break_effect": round(s.break_effect, 4),
        "energy_regen": round(s.energy_regen, 4),
        "effect_hit": round(s.effect_hit, 4),
        "dmg_pct": round(s.dmg_pct, 4),
    }


def relic_candidates(pdef: PartyDef, avatar_id: int, slot: str) -> dict:
    """
    1キャラの1部位を所持品の各遺物に替えたときのステータス（そのキャラ単体・戦闘外）。
    ほかのキャラのバフや戦闘中の効果は入れない。候補一覧の「速度 +20」などの比較に使う。
    """
    from . import equipment
    from .models import Loadout
    if pdef.source != "profile":
        raise ValueError("UID の取り込みデータの編成だけで使えます")
    records = resolve_records(pdef)
    rec = next((r for r in records if int(r["avatar_id"]) == int(avatar_id)), None)
    if rec is None:
        raise ValueError(f"このパーティに {avatar_id} はいません")
    uid = party_uid(pdef)
    inventory = inventory_for(uid)
    name = enka_party.build_character_from_record(rec).name
    delta = pdef.deltas.get(name)

    def stats_of(r: dict) -> dict:
        m = enka_party.build_character_from_record(r)
        for d, label in ((r.get("manual_delta") and StatDelta(**r["manual_delta"]), PROFILE_BUFF_NAME),
                         (delta, MANUAL_BUFF_NAME)):
            if d and not d.is_zero():
                m.buffs.append(Buff(name=label, duration=PERMANENT, stats=_delta_stats(d)))
        return member_stats(m)

    out = []
    for rid, entry in inventory.items():
        if entry["slot"] != slot:
            continue
        r = equipment.apply_loadout(rec, Loadout(relics={slot: rid}), inventory)
        out.append({"id": rid, "stats": stats_of(r),
                    "relic_sets": [{"set_id": x["set_id"], "pieces": x["pieces"]}
                                   for x in r.get("relic_sets") or []]})
    return {"current": stats_of(rec), "candidates": out}


def party_preview(pdef: PartyDef) -> dict:
    party = build_party(pdef)
    start_av = battle_start_av(pdef)
    # source="profile": キャラ名 -> 取り込みデータ（付け替え後）。装備欄と avatar_id に使う
    rec_by_name: dict = {}
    if pdef.source == "profile":
        from . import equipment
        for rec in resolve_records(pdef):
            rec_by_name[enka_party.build_character_from_record(rec).name] = rec
    members = []
    for i, m in enumerate(party.members):
        # 表示用の属性・運命は全員ゲームの参照データから取る（キット実装キャラは運命を持たないため）
        info = assets.character_info(m.name)
        members.append({
            "slot": i,
            "name": m.name,
            "element": info.get("element") or m.element,
            "path": info.get("path") or m.path,
            "eidolon": m.eidolon,
            "level": m.level,
            "max_energy": m.max_energy,
            "stats": member_stats(m),
            # 戦闘開始の処理（ウェンワーク・秘技など）を済ませた後の、最初の行動までの行動値
            "initial_av": start_av.get(m.name),
            "has_manual_delta": any(b.name == MANUAL_BUFF_NAME for b in m.buffs),
            "has_profile_delta": any(b.name == PROFILE_BUFF_NAME for b in m.buffs),
            # 秘技: キットが on_technique を持つか（代役は持たない）と、今使う設定か
            "technique_available": "on_technique" in (getattr(m, "kit", None) or {}),
            "use_technique": bool(m.use_technique),
            # 探索に開ける決定点の種類（ソルバー設定の切り替え欄に使う）
            "decision_kinds": list(decision_kinds(m.name)),
        })
        rec = rec_by_name.get(m.name)
        if rec is not None:
            from .profiles import kit_status
            members[-1]["avatar_id"] = int(rec["avatar_id"])
            members[-1]["equipment"] = eq = equipment.equipment_view(rec)
            factory, _missing = kit_status(rec)
            members[-1]["kit"] = factory
            ctx = {**members[-1]["stats"], "max_energy": m.max_energy, "slot": i}
            for st in eq["relic_sets"]:
                st["condition"] = equipment.set_condition(st["set_id"], st["pieces"], ctx)
    notes: list = []
    if pdef.source == "enka" and pdef.enka_file:
        for label, status, missing in enka_party.report(str(_enka_path(pdef.enka_file))):
            notes.append({"label": label, "status": status, "missing": list(missing)})
    if pdef.source == "profile":
        from .profiles import kit_status
        for i, rec in enumerate(resolve_records(pdef)):
            factory, missing = kit_status(rec)
            notes.append({"label": f"[{i + 1}] {assets.display_name(rec.get('character_name')) or rec['avatar_id']}"
                                   f"（E{rec['eidolon']}, Lv{rec['level']}）",
                          "status": f"キット {factory}" if factory else "代役（キット未実装）",
                          "missing": missing})
    duplicates = _duplicate_relics(members)
    for m in members:
        if "equipment" in m:
            m["equipment"]["duplicates"] = {
                slot: [n for n in duplicates.get(r["id"], []) if n != m["name"]]
                for slot, r in m["equipment"]["relics"].items()
                if len(duplicates.get(r["id"], [])) > 1}
    return {"members": members, "notes": notes,
            "duplicate_relics": sum(1 for v in duplicates.values() if len(v) > 1)}


def _duplicate_relics(members: list) -> dict:
    """遺物 ID -> 着けているキャラ名。同じ遺物を2人以上が着けていれば重複（ゲームではできない）。"""
    out: dict = {}
    for m in members:
        for r in (m.get("equipment") or {}).get("relics", {}).values():
            out.setdefault(r["id"], []).append(m["name"])
    return out


def turn_order_preview(pdef: PartyDef, lineup: EnemyLineup, horizon: float = 250.0) -> list[dict]:
    """最初の行動順の簡易版。味方の1回目は戦闘開始の処理（ウェンワーク・秘技など）を
    済ませた後の行動値、2回目以降は速度だけから求める（戦闘中のバフ・繰り上げは含まない）。"""
    party = build_party(pdef)
    start_av = battle_start_av(pdef, build_waves(lineup))
    units = [(m.name, "ally", final_spd(m), start_av.get(m.name)) for m in party.members]
    for wi, e in enumerate(build_waves(lineup)[0]):
        units.append((e.name, "enemy", e.spd, None))
    events = []
    for name, side, spd, first in units:
        if spd <= 0:
            continue
        t = first if first is not None else AP_THRESHOLD / spd
        while t <= horizon:
            events.append({"av": round(t, 2), "name": name, "side": side,
                           "round": round_index(t)})
            t += AP_THRESHOLD / spd
    events.sort(key=lambda e: (e["av"], e["side"] != "ally"))
    return events


# ============================================================
# 再生（台本1本 → タイムライン）
# ============================================================

def _unit_snapshot(ctx) -> dict:
    allies = []
    for m in ctx.allies:
        spd = current_spd(m)
        unit = {
            "name": m.name, "side": "ally",
            "spd": round(spd, 2),
            "av_remaining": (round((AP_THRESHOLD - m.action_point) / spd, 2)
                             if spd > 0 and m.takes_turns else None),
            "hp": round(m.hp, 1), "max_hp": round(current_max_hp(m), 1),
            "alive": bool(getattr(m, "alive", True)),
            "buffs": [_buff_view(b) for b in m.buffs if b.name not in
                      (MANUAL_BUFF_NAME, PROFILE_BUFF_NAME, ALWAYS_CRIT_BUFF_NAME)],
        }
        if hasattr(m, "energy"):
            unit.update(energy=round(m.energy, 1), max_energy=m.max_energy)
        allies.append(unit)
    enemies = []
    for e in ctx.enemies:
        spd = current_spd(e)
        enemies.append({
            "name": e.name, "side": "enemy",
            "spd": round(spd, 2),
            "av_remaining": round((AP_THRESHOLD - e.action_point) / spd, 2) if spd > 0 else None,
            "hp": round(e.hp, 1), "max_hp": round(e.max_hp, 1),
            "toughness": round(e.toughness, 1), "max_toughness": e.stats.max_toughness,
            "broken": bool(e.broken), "alive": bool(e.alive),
            "weaknesses": list(e.stats.weaknesses),
            "buffs": [_buff_view(b) for b in e.buffs],
        })
    return {"sp": ctx.party.shared_sp, "allies": allies, "enemies": enemies}


def _buff_effects(b) -> dict:
    """バフがエンジン上で実際に持つ数値（層数を掛けた合計）。0 の項目は省く。"""
    stats = buff_stats(b)
    if stats is None:
        return {}
    k = b.stacks or 1
    out = {}
    for field, v in vars(stats).items():
        if isinstance(v, (int, float)) and abs(v) > 1e-12:
            out[field] = round(v * k, 6)
    return out


def _unit_name(u):
    return getattr(u, "name", None) if u is not None else None


def _buff_view(b) -> dict:
    return {"name": b.name,
            "duration": None if b.duration >= 10 ** 8 else b.duration,
            "stacks": b.stacks,
            # 効果の確認用（表示専用）。effects は層数を掛けた合計
            "effects": _buff_effects(b),
            "tick_timing": getattr(b, "tick_timing", None),
            "owner": _unit_name(getattr(b, "owner", None)),
            "source": _unit_name(getattr(b, "source", None))}


@contextlib.contextmanager
def _capture_snapshots(store: list, ends: dict):
    """
    reserve_row を包み、行を確保した瞬間（行動前）の全ユニットの状態を store に積む。
    record_action も包み、行動の処理が終わった瞬間（行動後）の状態を ends[id(row)] に入れる。
    record_action は結果の書き込み・攻撃の通知（追撃の予約や味方の反応フック）・
    付加ダメージの書き戻しまでを含むので、その戻り時点が「その行動の結果」になる。

    行動後を「次の行の行動前」で代用すると、ターン終了・次のターン開始の効果
    （EP回復やバフの減少）がこの行動の結果に混ざるので、別に取る。
    """
    original_reserve = core_context.BattleContext.reserve_row
    original_record = core_context.BattleContext.record_action

    def wrapped_reserve(self, **fields):
        row = original_reserve(self, **fields)
        snapshot = _unit_snapshot(self)
        store.append((row, snapshot, self))
        if row["action"] == "extra_turn":
            ends[id(row)] = snapshot  # 表示行の前後で戦闘状態は変わらない
        return row

    def wrapped_record(self, *args, **kwargs):
        row = original_record(self, *args, **kwargs)
        if row is not None:
            ends[id(row)] = _unit_snapshot(self)
        return row

    core_context.BattleContext.reserve_row = wrapped_reserve
    core_context.BattleContext.record_action = wrapped_record
    try:
        yield
    finally:
        core_context.BattleContext.reserve_row = original_reserve
        core_context.BattleContext.record_action = original_record


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _damage_parts(row) -> list[dict]:
    """damage 列（対象ごとのカンマ区切り）と extra_damage 列（"対象:値(種別)"）を分解する。"""
    parts = []
    targets = [t for t in str(row.get("target") or "").split(",")]
    for i, v in enumerate(str(row.get("damage") or "").split(",")):
        if v.strip():
            parts.append({"target": targets[i] if i < len(targets) else "",
                          "value": round(_num(v), 1), "kind": "main"})
    for item in str(row.get("extra_damage") or "").split(","):
        item = item.strip()
        if not item:
            continue
        tgt, _, rest = item.partition(":")
        val, _, kind = rest.partition("(")
        parts.append({"target": tgt, "value": round(_num(val), 1), "kind": kind.rstrip(")") or "extra"})
    return parts


def _parse_kv(text: str) -> dict:
    out = {}
    for part in (text or "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                out[k.strip()] = float(v)
            except ValueError:
                out[k.strip()] = v
    return out


def replay(pdef: PartyDef, lineup: EnemyLineup, script: Iterable, max_time: float,
           crit_mode: str = "expected", decisions: dict | None = None) -> dict:
    """
    台本を再生してタイムラインを作る。戻り値はそのまま JSON にできる。

    decisions は探索したときと同じ決定点の範囲（DecisionConfig.to_engine() の形）。
    範囲が違うと台本の通し番号がずれて再生できないので、Run の条件をそのまま渡すこと。
    """
    script = tuple(script)
    party = build_party(pdef, crit_mode)
    waves = build_waves(lineup)
    plan = Plan(script, options_fn=action_options, scope=DecisionScope.from_dict(decisions))
    plan.attach(party)
    store: list = []
    ends: dict = {}
    with _capture_snapshots(store, ends):
        result = run_simulation(party, waves, max_time=max_time, settings=settings_for())

    final_ctx = store[-1][2] if store else None
    final_state = _unit_snapshot(final_ctx) if final_ctx is not None else None

    entries = []
    for i, (row, before, _ctx) in enumerate(store):
        # 行動後: 行動の処理が終わった時点。行動でない行（Wave 開始など）は次の行の直前
        after = ends.get(id(row))
        if after is None:
            after = store[i + 1][1] if i + 1 < len(store) else final_state
        av = float(row.get("elapsed_av") or 0.0)
        parts = _damage_parts(row)
        dmg = sum(p["value"] for p in parts)
        entries.append({
            "index": i,
            "av": av,
            "round": round_index(av),
            "depth": int(row.get("depth") or 0),
            "turn_id": row.get("turn_id", ""),
            "turn_owner": row.get("turn_owner", ""),
            "turn_kind": row.get("turn_kind", ""),
            "turn_phase": row.get("turn_phase", ""),
            "actor": row.get("actor", ""),
            "action": row.get("action", ""),
            "action_label": row.get("action_label", ""),
            "target": row.get("target", ""),
            "damage": round(dmg, 1),
            "damage_parts": parts,
            "sp_after": row.get("sp_after"),
            "sp_delta": row.get("sp_delta") if row.get("sp_delta") not in ("", None) else 0,
            "energy_after": row.get("energy_after"),
            "toughness_dealt": _num(row.get("toughness_dealt")),
            "broke": row.get("broke", ""),
            "healing": _num(row.get("healing")),
            "dmg_coeffs": _parse_kv(row.get("dmg_coeffs", "")),
            "actor_stats": {k[6:]: row.get(k) for k in row
                            if k.startswith("actor_") and row.get(k) not in ("", None)},
            "before": before,
            "after": after,
        })

    decisions = [{"index": d.index, "actor": d.actor, "kind": d.kind,
                  "options": [_jsonable(o) for o in d.options],
                  "chosen": _jsonable(d.chosen), "from_script": d.from_script,
                  "elapsed_av": round(d.elapsed_av, 2)} for d in plan.trace]

    actions = [e for e in entries if e["actor"]]
    memosprites = dict.fromkeys(unit["name"] for entry in entries
                              for snapshot in (entry["before"], entry["after"])
                              for unit in snapshot["allies"] if "max_energy" not in unit)
    return {
        "outcome": result.outcome,
        "clear_av": result.elapsed_av,
        "rounds": round_index(result.elapsed_av) + 1,
        "waves_cleared": result.waves_cleared,
        "total_waves": result.total_waves,
        "enemy_hp_total": result.enemy_hp_total,
        "enemy_hp_removed": result.enemy_hp_removed,
        "sp_used": sum(1 for e in actions if str(e["sp_delta"]) == "-1"),
        "ult_count": sum(1 for e in actions if e["action"] == "ultimate"),
        "script": [_jsonable(c) for c in script],
        "full_script": [d["chosen"] for d in decisions],
        "decisions": decisions,
        "timeline": entries,
        "round_boundaries": round_boundaries(max(result.elapsed_av, 150.0)),
        "units": {
            "allies": [m.name for m in party.members],
            "memosprites": list(memosprites),
            "enemies": [[e.name for e in w] for w in waves],
        },
    }


def _jsonable(v: Any):
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)
