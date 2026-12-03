"""装備の付け替え: 光円錐の一覧（カタログ）と、UID ごとの遺物の所持品。

  光円錐  ユーザーごとに保存しない。種類・レベル・重畳だけで値が決まるので、
          StarRailRes の一覧から選び、基礎値は昇格データから計算する
  遺物    サブステがランダムなので UID ごとに1個ずつ保存する

    user_data/inventory/{uid}.json
      {"uid": ..., "synced_profiles": [...], "relics": [遺物, ...]}

遺物の ID は中身（セット・部位・レベル・メイン・サブの値と強化回数）から作る。
中身が完全に同じ遺物は同じ ID になるので、取り込み直しても2個に増えない。

取り込み直しの規則
  1. 取り込んだ遺物を所持品に入れる（同じ ID があればそれを使う。手入力の物は取り込み扱いになる）
  2. 今回取り込んだキャラの部位に、前回の取り込みで別の遺物が入っていたら、その遺物を消す
     （強化した・外した遺物が古いまま残らないように）。手入力の遺物は消さない

編成の装備（PartyDef.loadouts）は「キャラ（avatar_id）-> 光円錐と部位ごとの遺物 ID」。
載っていない項目は取り込んだときの装備のまま。
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
from pathlib import Path
from typing import Iterable, Optional

from . import paths  # noqa: F401  sabersim を sys.path に入れる
from . import static_data

import enka_import  # sabersim
import enka_party  # sabersim
from gear.substats import DATA as RELIC_DATA, SLOT_ORDER, STAT_MAP

UID_RE = re.compile(r"\d{6,12}")

# 光円錐の昇格ごとのレベル上限。Lv20 などちょうど上限のレベルは「昇格前」とみなす
# （Enka の取り込みと同じ。Lv80 はどちらでも昇格6）
LC_PROMOTION_CAPS = (20, 30, 40, 50, 60, 70, 80)
LC_MAX_LEVEL = 80


class EquipmentError(ValueError):
    pass


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


# ============================================================
# 光円錐（カタログ）
# ============================================================

def lc_promotion_for(level: int) -> int:
    return sum(1 for cap in LC_PROMOTION_CAPS[:-1] if cap < level)


def light_cone_base(promotions: dict, tid, level: int) -> Optional[dict]:
    """基礎HP・攻撃力・防御力。「基礎 + 成長 ×(レベル - 1)」（キャラと同じ式）。"""
    promo = promotions.get(str(tid))
    if promo is None:
        return None
    p = lc_promotion_for(level)
    if p >= len(promo["values"]):
        return None
    v = promo["values"][p]
    r = enka_import._r
    return {"base_hp": r(v["hp"]["base"] + v["hp"]["step"] * (level - 1)),
            "base_atk": r(v["atk"]["base"] + v["atk"]["step"] * (level - 1)),
            "base_def": r(v["def"]["base"] + v["def"]["step"] * (level - 1))}


def implemented_light_cones() -> dict:
    return enka_party._load_ids()["light_cones"]


def implemented_relic_sets() -> dict:
    return enka_party._load_ids()["relic_sets"]


def light_cone_catalog(res: Optional[dict] = None) -> list[dict]:
    """全光円錐。実装済み（条件付き効果あり）を先に、レア度の高い順。"""
    res = res or static_data.load_equipment()
    impl = implemented_light_cones()
    promos = res.get("light_cone_promotions", {})
    out = []
    for tid, lc in res.get("light_cones", {}).items():
        out.append({
            "tid": int(tid), "name": lc.get("name"), "rarity": lc.get("rarity"),
            "path": lc.get("path"), "implemented": tid in impl,
            "has_stats": tid in promos,
        })
    out.sort(key=lambda x: (not x["implemented"], -(x["rarity"] or 0), x["tid"]))
    return out


def light_cone_record(tid: int, level: int, superimpose: int, res: Optional[dict] = None) -> dict:
    """取り込みデータ（schema v2）の light_cone と同じ形を作る。"""
    if not 1 <= level <= LC_MAX_LEVEL:
        raise EquipmentError(f"光円錐のレベルは 1〜{LC_MAX_LEVEL} です")
    if not 1 <= superimpose <= 5:
        raise EquipmentError("重畳は 1〜5 です")
    res = res or static_data.load_equipment()
    base = light_cone_base(res.get("light_cone_promotions", {}), tid, level)
    if base is None:
        raise EquipmentError(f"光円錐 {tid} の基礎値が参照データにありません")
    name = res.get("light_cones", {}).get(str(tid), {}).get("name")
    return {"tid": int(tid), "name": name, "level": level,
            "promotion": lc_promotion_for(level), "superimpose": superimpose,
            "base_stats": base}


# ============================================================
# 遺物
# ============================================================

def relic_key(relic: dict) -> str:
    """中身から作る ID。値は表示の誤差を避けるため6桁に丸めて比べる。"""
    parts = [str(relic["set_id"]), relic["slot"], str(relic.get("level", 0)),
             relic["main_stat"]["property"], f"{float(relic['main_stat']['value']):.6f}"]
    for s in relic["substats"]:
        parts.append(f"{s['property']}:{float(s['value']):.6f}:{s.get('count', 0)}:{s.get('step', 0)}")
    return "r-" + hashlib.sha1("|".join(parts).encode()).hexdigest()[:12]


def is_upgrade_of(old: dict, new: dict) -> bool:
    """
    new が old を強化した遺物だと確実に言えるか。
    セット・部位・メインが同じで、強化レベルが上がっていて、old のサブステが全部 new にあり
    回数も値も減っていない。回数が分かるときは、増えた回数が強化の段数（3レベルごと）と合うことも見る。
    """
    if (old.get("set_id") != new.get("set_id") or old.get("slot") != new.get("slot")
            or old["main_stat"]["property"] != new["main_stat"]["property"]):
        return False
    lo, ln = int(old.get("level") or 0), int(new.get("level") or 0)
    if ln <= lo:
        return False
    subs_new = {x["property"]: x for x in new.get("substats") or []}
    for x in old.get("substats") or []:
        y = subs_new.get(x["property"])
        if y is None or float(y["value"]) + 1e-6 < float(x["value"]):
            return False
        if int(y.get("count") or 0) < int(x.get("count") or 0):
            return False
    counts_known = all(x.get("count") for x in (old.get("substats") or []) + (new.get("substats") or []))
    if counts_known:
        grew = sum(int(x["count"]) for x in new["substats"]) - sum(int(x["count"]) for x in old["substats"])
        if grew != ln // 3 - lo // 3:
            return False
    return True


def loadout_from_record(record: dict):
    """取り込みデータの装備（最後に見た装備）を、編成に書き込む形にする。"""
    from .models import LightConeChoice, Loadout
    lc = record.get("light_cone")
    ids = equipped_relic_ids(record)
    return Loadout(
        light_cone=LightConeChoice(tid=int(lc["tid"]), level=int(lc.get("level") or 80),
                                   superimpose=int(lc.get("superimpose") or 1)) if lc else None,
        relics={slot: ids.get(slot) for slot in SLOT_ORDER})


def _relic_core(relic: dict) -> dict:
    """所持品に入れる部分（取り込みデータの遺物の項目だけ）。"""
    keep = ("relic_id", "relic_name", "slot", "slot_id", "level", "set_id", "set_name",
            "main_stat", "substats")
    return {k: copy.deepcopy(relic.get(k)) for k in keep}


def relic_sets_catalog(res: Optional[dict] = None) -> list[dict]:
    res = res or static_data.load_equipment()
    impl = implemented_relic_sets()
    out = []
    for sid, s in res.get("relic_sets", {}).items():
        kind = "ornament" if int(sid) >= 300 else "tunnel"
        entry = impl.get(sid)
        out.append({"set_id": int(sid), "name": s.get("name"), "kind": kind,
                    "desc": s.get("desc") or [],
                    "implemented_pieces": entry["pieces"] if entry else None})
    out.sort(key=lambda x: (x["kind"], x["implemented_pieces"] is None, x["set_id"]))
    return out


def relic_form_options() -> dict:
    """手入力フォーム用: 部位ごとのメイン候補（+15 の値）と、サブの候補（1回分の最大値）。"""
    slots = RELIC_DATA["slots"]
    return {
        "slots": [{"slot": s, "label": slots[s]["label"],
                   "main_options": [{"property": p, "value": v}
                                    for p, v in slots[s]["main_options"].items()]}
                  for s in SLOT_ORDER],
        "substats": [{"property": p, "roll": v} for p, v in RELIC_DATA["substat_rolls"].items()],
        "stat_fields": dict(STAT_MAP),
    }


def make_manual_relic(set_id: int, slot: str, main_property: str, substats: list[dict],
                      res: Optional[dict] = None) -> dict:
    """手入力の遺物（+15）。メインの値は部位の表から、サブは入力した値をそのまま使う。"""
    if slot not in SLOT_ORDER:
        raise EquipmentError(f"未知の部位です: {slot}")
    is_ornament_slot = slot in ("sphere", "rope")
    if (int(set_id) >= 300) != is_ornament_slot:
        raise EquipmentError("セットと部位の組み合わせが合いません（オーナメントは次元球・連結縄だけ）")
    mains = RELIC_DATA["slots"][slot]["main_options"]
    if main_property not in mains:
        raise EquipmentError(f"{slot} のメインに {main_property} は選べません")
    if len(substats) > 4:
        raise EquipmentError("サブステータスは4つまでです")
    seen = set()
    subs = []
    for s in substats:
        p = s.get("property")
        if p not in RELIC_DATA["substat_rolls"]:
            raise EquipmentError(f"サブステータスに {p} は選べません")
        if p == main_property or p in seen:
            raise EquipmentError("メインと同じ、または重複したサブステータスがあります")
        seen.add(p)
        value = float(s.get("value") or 0)
        if value <= 0:
            raise EquipmentError("サブステータスの値は正の数にしてください")
        subs.append({"property": p, "enka_property": p, "value": enka_import._r(value),
                     "affix_id": None, "count": int(s.get("count") or 0), "step": 0})
    res = res or static_data.load_equipment()
    set_name = res.get("relic_sets", {}).get(str(set_id), {}).get("name")
    return {"relic_id": None, "relic_name": None, "slot": slot,
            "slot_id": SLOT_ORDER.index(slot) + 1, "level": 15, "set_id": int(set_id),
            "set_name": set_name,
            "main_stat": {"property": main_property, "enka_property": main_property,
                          "value": mains[main_property], "affix_id": None},
            "substats": subs}


# ============================================================
# 所持品（UID ごと）
# ============================================================

class InventoryStore:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or paths.USER_DATA_DIR)
        self.dir = self.root / "inventory"
        self._lock = threading.RLock()

    def path(self, uid: str) -> Path:
        if not UID_RE.fullmatch(str(uid or "")):
            raise EquipmentError("UID の形式が正しくありません")
        return self.dir / f"{uid}.json"

    def load(self, uid: str) -> dict:
        p = self.path(uid)
        if not p.exists():
            return {"uid": str(uid), "synced_profiles": [], "relics": []}
        return json.loads(p.read_text(encoding="utf-8"))

    def save(self, inv: dict) -> None:
        _write_json(self.path(inv["uid"]), inv)

    # ---- 取り込みから ----
    def merge_import(self, uid: str, profile_id: str, characters: Iterable[dict]) -> dict:
        """
        取り込んだキャラの装備を所持品へ足す。戻り値は件数の報告。

        展示は遺物を集めるために何度も入れ替えるので、「そのキャラ・部位に今は別の遺物がある」
        ことを理由に消さない。消す（置き換える）のは、取り込んだ遺物が所持品の遺物を強化した物だと
        確実に言えるときだけ（is_upgrade_of）。置き換えた古い ID は aliases に残し、
        編成がその ID を指していても新しい遺物を引けるようにする。
        """
        characters = list(characters)
        with self._lock:
            inv = self.load(uid)
            inv.setdefault("aliases", {})
            by_id = {r["id"]: r for r in inv["relics"]}
            added = updated = replaced = 0
            seen_slots: dict[tuple, str] = {}
            for rec in characters:
                aid = int(rec["avatar_id"])
                for relic in rec.get("relics") or []:
                    rid = relic_key(relic)
                    if rid in inv["aliases"]:          # 強化前の姿をあとから取り込んだ
                        rid = self._resolve(inv, rid)
                    entry = by_id.get(rid)
                    if entry is None:
                        newer = next((r for r in inv["relics"] if is_upgrade_of(relic, r)), None)
                        if newer is not None:          # 所持品にあるのはこれを強化した物
                            inv["aliases"][rid] = newer["id"]
                            entry, rid = newer, newer["id"]
                    if entry is None:
                        entry = {"id": rid, **_relic_core(relic), "origin": "import"}
                        olds = [r for r in inv["relics"] if is_upgrade_of(r, relic)]
                        for old in olds:
                            inv["aliases"][old["id"]] = rid
                        if olds:
                            gone = {o["id"] for o in olds}
                            inv["relics"] = [r for r in inv["relics"] if r["id"] not in gone]
                            for g in gone:
                                by_id.pop(g, None)
                            replaced += len(olds)
                        else:
                            added += 1
                        inv["relics"].append(entry)
                        by_id[rid] = entry
                    elif entry.get("worn_by") != [aid, relic["slot"]]:
                        updated += 1
                    entry["origin"] = "import"   # ゲームで見えた（手入力していても取り込み扱い）
                    entry["worn_by"] = [aid, relic["slot"]]
                    entry["seen_at"] = profile_id
                    seen_slots[(aid, relic["slot"])] = rid
            # 同じキャラ・部位で別の遺物を見たら、古い方の「最後に見た装備者」だけ外す（消さない）
            for r in inv["relics"]:
                wb = r.get("worn_by")
                if wb and seen_slots.get((int(wb[0]), wb[1]), r["id"]) != r["id"]:
                    r["worn_by"] = None
            if profile_id not in inv["synced_profiles"]:
                inv["synced_profiles"].append(profile_id)
            self.save(inv)
            return {"added": added, "updated": updated, "replaced": replaced,
                    "total": len(inv["relics"])}

    @staticmethod
    def _resolve(inv: dict, rid: str) -> str:
        """置き換え済みの ID を、今の所持品の ID までたどる。"""
        aliases = inv.get("aliases") or {}
        for _ in range(32):
            if rid not in aliases:
                break
            rid = aliases[rid]
        return rid

    def sync_profiles(self, uid: str, profiles: list[dict]) -> None:
        """まだ所持品に入れていないプロフィールを古い順に入れる（初回や手で置いた分）。"""
        inv = self.load(uid)
        done = set(inv["synced_profiles"])
        for prof in sorted(profiles, key=lambda p: p["fetched_at"]):
            if prof["id"] not in done and prof.get("uid") == str(uid):
                self.merge_import(uid, prof["id"], prof["data"]["characters"])

    # ---- 手入力・削除 ----
    def add_manual(self, uid: str, relic: dict) -> dict:
        with self._lock:
            inv = self.load(uid)
            rid = relic_key(relic)
            if any(r["id"] == rid for r in inv["relics"]):
                raise EquipmentError("同じ遺物がすでに所持品にあります")
            entry = {"id": rid, **_relic_core(relic), "origin": "manual", "worn_by": None}
            inv["relics"].append(entry)
            self.save(inv)
            return entry

    def delete(self, uid: str, relic_id: str) -> None:
        with self._lock:
            inv = self.load(uid)
            n = len(inv["relics"])
            inv["relics"] = [r for r in inv["relics"] if r["id"] != relic_id]
            if len(inv["relics"]) == n:
                raise EquipmentError(f"遺物が見つかりません: {relic_id}")
            self.save(inv)

    def relics_by_id(self, uid: str) -> dict:
        """遺物 ID -> 遺物。強化で置き換えた古い ID からも今の遺物を引ける。"""
        inv = self.load(uid)
        out = {r["id"]: r for r in inv["relics"]}
        for old in inv.get("aliases") or {}:
            cur = out.get(self._resolve(inv, old))
            if cur is not None:
                out.setdefault(old, cur)
        return out


# ============================================================
# 装備の適用（取り込みデータ -> 付け替え後の取り込みデータ）
# ============================================================

def apply_loadout(record: dict, loadout, inventory: dict, res: Optional[dict] = None) -> dict:
    """
    loadout（models.Loadout）を当てた取り込みデータを返す。元の record は変えない。
    遺物を差し替えたら relic_sets と substats_total を計算し直す
    （enka_party はこの2つと relics から組み立てる）。
    """
    if loadout is None:
        return record
    rec = copy.deepcopy(record)
    notes = list(rec.get("equipment_notes") or [])
    if loadout.light_cone is not None:
        lc = loadout.light_cone
        cur = rec.get("light_cone") or {}
        same = (int(cur.get("tid") or 0) == lc.tid and int(cur.get("level") or 0) == lc.level
                and int(cur.get("superimpose") or 0) == lc.superimpose)
        if not same:   # 取り込んだ物と同じならその値のまま（参照データが無くても使える）
            rec["light_cone"] = light_cone_record(lc.tid, lc.level, lc.superimpose, res)
    if loadout.relics:
        by_slot = {r["slot"]: r for r in rec.get("relics") or []}
        for slot, rid in loadout.relics.items():
            if slot not in SLOT_ORDER:
                raise EquipmentError(f"未知の部位です: {slot}")
            if rid is None:
                by_slot.pop(slot, None)
                continue
            entry = inventory.get(rid)
            if entry is None:
                notes.append(f"{slot}: 選んだ遺物が所持品にありません（外した扱い）")
                by_slot.pop(slot, None)
                continue
            if entry["slot"] != slot:
                raise EquipmentError(f"遺物 {rid} は {entry['slot']} の遺物です（{slot} には着けられません）")
            by_slot[slot] = {k: copy.deepcopy(v) for k, v in entry.items()
                             if k not in ("origin", "worn_by", "profile_id", "seen_at")}
        rec["relics"] = [by_slot[s] for s in SLOT_ORDER if s in by_slot]
        rec["relic_sets"] = enka_import.relic_set_counts(rec["relics"])
        rec["substats_total"] = enka_import.substats_total(rec["relics"])
    if notes:
        rec["equipment_notes"] = notes
    return rec


def equipped_relic_ids(record: dict) -> dict:
    """部位 -> 遺物 ID（中身から作るので、取り込んだままの遺物も所持品と突き合わせられる）。"""
    return {r["slot"]: r.get("id") or relic_key(r) for r in record.get("relics") or []}


def equipment_view(record: dict) -> dict:
    """編成画面に出す装備の情報。"""
    impl_lc = implemented_light_cones()
    impl_sets = implemented_relic_sets()
    lc = record.get("light_cone")
    relics = {}
    for r in record.get("relics") or []:
        relics[r["slot"]] = {"id": r.get("id") or relic_key(r), **_relic_core(r)}
    sets = []
    for s in record.get("relic_sets") or []:
        entry = impl_sets.get(str(s["set_id"]))
        sets.append({**s, "kind": "ornament" if int(s["set_id"]) >= 300 else "tunnel",
                     "active": bool(entry and s["pieces"] >= entry["pieces"]),
                     "implemented_pieces": entry["pieces"] if entry else None})
    return {
        "light_cone": None if not lc else {
            "tid": lc["tid"], "name": lc.get("name"), "level": lc.get("level"),
            "superimpose": lc.get("superimpose"), "base_stats": lc.get("base_stats"),
            "implemented": str(lc["tid"]) in impl_lc},
        "relics": relics,
        "relic_sets": sets,
        "notes": list(record.get("equipment_notes") or []),
    }


_stores: dict = {}


def inventory_store() -> InventoryStore:
    root = str(paths.USER_DATA_DIR)
    if root not in _stores:
        _stores[root] = InventoryStore(paths.USER_DATA_DIR)
    return _stores[root]


# ---- セット効果の発動条件（概要の ✓ 表示用） ----
# 戦闘前のステータスだけで決まる条件に限る。戦闘中の状態（召喚・デバフ数など）で決まるものは
# 判定しない（None）。値は装備キャラの最終ステータス（遺物・光円錐・補正込み、戦闘中バフなし）。
_SET_CONDITIONS: dict = {
    # set_id: (必要セット数, 表示, 判定)
    124: (4, "速度110未満", lambda c: c["spd"] < 110),
    130: (4, "速度120以上", lambda c: c["spd"] >= 120),
    301: (2, "速度120以上", lambda c: c["spd"] >= 120),
    302: (2, "速度120以上", lambda c: c["spd"] >= 120),
    304: (2, "効果命中50%以上", lambda c: c["effect_hit"] >= 0.5),
    305: (2, "会心ダメ120%以上", lambda c: c["crit_dmg"] >= 1.2),
    306: (2, "会心率50%以上", lambda c: c["crit_rate"] >= 0.5),
    307: (2, "速度145以上", lambda c: c["spd"] >= 145),
    308: (2, "速度120以上", lambda c: c["spd"] >= 120),
    309: (2, "会心率70%以上", lambda c: c["crit_rate"] >= 0.7),
    311: (2, "速度135以上", lambda c: c["spd"] >= 135),
    317: (2, "1枠目以外", lambda c: c["slot"] != 0),
    319: (2, "最大HP5000以上", lambda c: c["hp"] >= 5000),
    320: (2, "速度135以上", lambda c: c["spd"] >= 135),
    322: (2, "攻撃力2400以上", lambda c: c["atk"] >= 2400),
    328: (2, "最大EP200以上", lambda c: c["max_energy"] >= 200),
    330: (2, "速度145以上", lambda c: c["spd"] >= 145),
}


def set_condition(set_id, pieces: int, ctx: dict) -> Optional[dict]:
    """{"label": 条件, "met": bool}。条件の無いセット・セット数が足りないときは None。

    ctx: spd / hp / atk / crit_rate / crit_dmg / effect_hit / max_energy / slot（0始まりの並び順）
    """
    entry = _SET_CONDITIONS.get(int(set_id))
    if entry is None or pieces < entry[0]:
        return None
    need, label, check = entry
    return {"label": label, "met": bool(check(ctx))}
