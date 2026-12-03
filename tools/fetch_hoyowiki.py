r"""
HoYoWiki（公式）から崩壊スターレイルの全キャラの原文を取得して保存する。

使い方（sabersimGUI フォルダで）:
    .venv\Scripts\python tools\fetch_hoyowiki.py            全キャラを取得
    .venv\Scripts\python tools\fetch_hoyowiki.py --list     一覧だけ表示（保存しない）
    .venv\Scripts\python tools\fetch_hoyowiki.py --only 5217 3767   指定IDだけ取得

保存先:
    sabersim/docs/content/characters/<英語名>/official/<取得日>/
        ja-jp.json / en-us.json / zh-cn.json   取得したデータそのまま
        ja-jp.md   / en-us.md   / zh-cn.md     軌跡・星魂の説明文と成長表を抜き出したもの
    sabersim/docs/content/characters/official_index.json   ID・各言語名・フォルダ名の対応表

追加の仕方:
    前回の日付フォルダと内容（3言語とも）が同じなら、新しい日付フォルダは作らない。
    どれかの言語が変わっていれば、今日の日付で新しいフォルダを作る。
    同じ日に再実行した場合は、その日のフォルダを上書きする。
    フォルダ名は一度決まったら official_index.json に記録し、以後変えない。

ログイン情報（Cookie）は使わない。標準ライブラリだけで動く。エンジンのコードには触れない。
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHAR_DIR = ROOT / "sabersim" / "docs" / "content" / "characters"
INDEX_PATH = CHAR_DIR / "official_index.json"

LANGS = ["ja-jp", "en-us", "zh-cn"]
MENU_ID_CHARACTERS = "104"
LIST_URL = "https://sg-act-public-api.hoyolab.com/hoyowiki/hsr/wapi/get_entry_page_list"
ENTRY_URLS = [
    "https://sg-act-public-api.hoyolab.com/hoyowiki/hsr/wapi/entry_page?entry_page_id={id}",
    "https://sg-wiki-api-static.hoyolab.com/hoyowiki/hsr/wapi/entry_page?entry_page_id={id}",
    "https://sg-wiki-api.hoyolab.com/hoyowiki/hsr/wapi/entry_page?entry_page_id={id}",
]
WAIT_SEC = 0.5  # 1リクエストごとの待ち時間（相手に負荷をかけない）


def headers(lang: str) -> dict:
    return {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json;charset=UTF-8",
        "origin": "https://wiki.hoyolab.com",
        "referer": "https://wiki.hoyolab.com/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "x-rpc-language": lang,
        "x-rpc-wiki_app": "hsr",
    }


def request_json(url: str, lang: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers(lang),
                                 method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=30) as res:
        result = json.loads(res.read().decode("utf-8"))
    time.sleep(WAIT_SEC)
    if result.get("retcode") != 0:
        raise RuntimeError(f"retcode={result.get('retcode')} message={result.get('message')} url={url}")
    return result


# ------------------------------------------------------------
# 一覧
# ------------------------------------------------------------

def fetch_character_list(lang: str) -> list[dict]:
    items, page = [], 1
    while True:
        body = {"filters": [], "menu_id": MENU_ID_CHARACTERS, "page_num": page,
                "page_size": 30, "use_es": True}
        data = request_json(LIST_URL, lang, body)["data"]
        batch = data.get("list") or []
        items += batch
        total = int(data.get("total") or 0)
        if not batch or len(items) >= total:
            return items
        page += 1


def slugify(name: str) -> str:
    s = name.lower().replace("•", " ").replace("·", " ")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "unnamed"


def build_index(only: set[str] | None) -> dict:
    """ID → {各言語名, folder} の対応表を作る。既存のフォルダ名は変えない。"""
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8")) if INDEX_PATH.exists() else {}
    names = {lang: {it["entry_page_id"]: it["name"] for it in fetch_character_list(lang)}
             for lang in LANGS}
    used = {v["folder"] for v in index.values()}
    for entry_id, en_name in names["en-us"].items():
        rec = index.setdefault(entry_id, {})
        for lang in LANGS:
            rec[f"name_{lang}"] = names[lang].get(entry_id, rec.get(f"name_{lang}", ""))
        if "folder" not in rec:
            folder = slugify(en_name)
            if folder in used:  # 同名が既にあればIDを付けて区別する
                folder = f"{folder}_{entry_id}"
            rec["folder"] = folder
            used.add(folder)
    if only:
        return {k: v for k, v in index.items() if k in only}
    return index


# ------------------------------------------------------------
# 本文
# ------------------------------------------------------------

def fetch_entry(entry_id: str, lang: str) -> dict:
    last = None
    for url in ENTRY_URLS:
        try:
            result = request_json(url.format(id=entry_id), lang)
            if result.get("data", {}).get("page", {}).get("modules"):
                return result
            last = RuntimeError("modules が空")
        except Exception as e:  # 次の取得先を試す
            last = e
    raise RuntimeError(f"entry {entry_id} ({lang}) の取得に失敗: {last}")


def clean(s: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"</(p|h3)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def form_to_md(form: str) -> str:
    rows = []
    for r in re.findall(r"<tr>(.*?)</tr>", form, flags=re.S):
        cells = [clean(c).replace("\n", " ") for c in re.findall(r"<td[^>]*>(.*?)</td>", r, flags=re.S)]
        if cells and any(cells[1:]):  # 素材行など中身の無い行は省く
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


TARGET_MODULES = {"軌跡", "星魂", "Traces", "Eidolons", "行迹", "星魂"}


def to_markdown(result: dict, entry_id: str, lang: str) -> str:
    page = result["data"]["page"]
    out = [f"# {page['name']}（HoYoWiki entry {entry_id}、{lang}）", ""]
    for module in page["modules"]:
        if module.get("name") not in TARGET_MODULES:
            continue
        out += [f"## {module['name']}", ""]
        for comp in module.get("components", []):
            try:
                body = json.loads(comp["data"])
            except Exception:
                continue

            def walk(o):
                if isinstance(o, dict):
                    title = o.get("title") or o.get("name")
                    desc = o.get("desc")
                    if isinstance(desc, str) and desc.strip() and isinstance(title, str):
                        out.extend([f"### {clean(title)}", "", clean(desc), ""])
                        if isinstance(o.get("form"), str) and o["form"]:
                            table = form_to_md(o["form"])
                            if table:
                                out.extend([table, ""])
                    for k, v in o.items():
                        if k not in ("desc", "form"):
                            walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)

            walk(body)
    return "\n".join(out)


def canonical(result: dict) -> str:
    """変化の判定に使う本文。毎回変わりうる付帯情報を避けるため page だけを比べる。"""
    return json.dumps(result["data"]["page"], ensure_ascii=False, sort_keys=True)


def latest_snapshot(official: Path) -> Path | None:
    dated = sorted(p for p in official.glob("????-??-??") if p.is_dir())
    return dated[-1] if dated else None


def save_character(entry_id: str, rec: dict, today: str) -> str:
    official = CHAR_DIR / rec["folder"] / "official"
    results = {lang: fetch_entry(entry_id, lang) for lang in LANGS}

    prev = latest_snapshot(official)
    if prev is not None and prev.name != today:
        same = all(
            (prev / f"{lang}.json").exists()
            and canonical(json.loads((prev / f"{lang}.json").read_text(encoding="utf-8"))) == canonical(results[lang])
            for lang in LANGS
        )
        if same:
            return f"変更なし（{prev.name} のまま）"

    snap = official / today
    snap.mkdir(parents=True, exist_ok=True)
    for lang, result in results.items():
        (snap / f"{lang}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        (snap / f"{lang}.md").write_text(to_markdown(result, entry_id, lang), encoding="utf-8")
    return f"保存 {snap.relative_to(ROOT)}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="HoYoWikiから全キャラの原文を取得する")
    ap.add_argument("--list", action="store_true", help="一覧だけ表示して終わる")
    ap.add_argument("--only", nargs="*", help="取得するentry_page_id（省略で全キャラ）")
    args = ap.parse_args(argv)

    only = set(args.only) if args.only else None
    index = build_index(only)
    if args.list:
        for entry_id, rec in sorted(index.items(), key=lambda kv: int(kv[0])):
            print(f"{entry_id:>6}  {rec['folder']:<28} {rec.get('name_ja-jp', '')}")
        print(f"{len(index)} 件")
        return 0

    # 対応表は全件を保存する（--only でも他キャラの記録を消さない）
    full = json.loads(INDEX_PATH.read_text(encoding="utf-8")) if INDEX_PATH.exists() else {}
    full.update(index)
    CHAR_DIR.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(full, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    today = dt.date.today().isoformat()
    failures = []
    for i, (entry_id, rec) in enumerate(sorted(index.items(), key=lambda kv: int(kv[0])), 1):
        try:
            msg = save_character(entry_id, rec, today)
        except Exception as e:
            msg = f"失敗: {e}"
            failures.append(entry_id)
        print(f"[{i}/{len(index)}] {entry_id} {rec.get('name_ja-jp', '')}: {msg}")
    if failures:
        print("失敗したID:", " ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
