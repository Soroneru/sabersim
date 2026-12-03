"""
ARCHITECTURE.md の記載が実装と食い違っていないかを検査する。

資料が実装から乖離すると、読んだ人（および AI）を誤らせるので、
機械的に確かめられる項目だけでも継続して検査する。

    python3 check_architecture.py

不変条件（ARCHITECTURE.md §6）のうち静的に確かめられるものも、ここで検査する。
"""

import dataclasses
import inspect
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parent
DOC = ROOT / "docs" / "ARCHITECTURE.md"
CONTENT_ROOT = ROOT / "docs" / "content"
CONTENT_INDEX = CONTENT_ROOT / "README.md"


def _iter_sources(*dirs):
    for d in dirs:
        for f in sorted(pathlib.Path(d).rglob("*.py")):
            if "_legacy" in f.parts or "__pycache__" in f.parts:
                continue
            yield f, f.read_text(encoding="utf-8")


def check_layering(_doc):
    """§6-1: core/ はコンテンツ層と分析層を import しない。"""
    return [f"core が上位層を import している: {f}"
            for f, src in _iter_sources("core")
            if re.search(r"^from (characters|gear|analysis)", src, re.M)]


def check_analysis_layering(_doc):
    """
    §6-10: analysis/ は core/ しか import しない。

    指標がキャラや装備の中身を知り始めると、編成を変えるたびに指標層を
    直すことになり、「1構成=1行」の台帳が編成ごとに違う形になる。
    matplotlib も持たない（器から呼ぶため。描画は log_analyzer.py の領分）。
    """
    banned = ("characters", "gear", "matplotlib", "matplotlib_fontja", "tkinter")
    problems = []
    for f, src in _iter_sources("analysis"):
        # import 文だけを見る。docstring や註釈に名前が出るのは構わない
        for line in re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M):
            if line.split(".")[0] in banned:
                problems.append(f"analysis が {line} を import している: {f}")
    return problems


def check_hooks(doc):
    """§4 のフック表が、実際に発火される名前と一致するか。"""
    impl = set()
    for _f, src in _iter_sources("core"):
        impl |= set(re.findall(r'fire_hooks\([a-z_]+,\s*"([a-z_]+)"', src))
    documented = set(re.findall(r"^\| `(on_[a-z_]+)` \|", doc, re.M))
    problems = []
    for name in sorted(impl - documented):
        problems.append(f"実装にあるが ARCHITECTURE.md に無いフック: {name}")
    for name in sorted(documented - impl):
        problems.append(f"ARCHITECTURE.md にあるが発火されていないフック: {name}")
    return problems


def check_stat_layers(doc):
    """§4 のレイヤー順が StatSources.LAYERS と一致するか。"""
    from core.stats import StatSources
    expected = " → ".join(StatSources.LAYERS)
    if expected not in doc:
        return [f"レイヤー順の記載が不一致。実装は: {expected}"]
    return []


def check_rng_streams(doc):
    """§4 の乱数ストリーム表に漏れが無いか。"""
    import core.rng as rng
    return [f"ARCHITECTURE.md に無い乱数ストリーム: {name}"
            for name in sorted(dir(rng)) if name.startswith("STREAM_")
            and f"`{name}`" not in doc]


def check_buff_fields(doc):
    """§4 のバフ規約が Buff の全フィールドに触れているか。"""
    from core.engine import Buff
    return [f"ARCHITECTURE.md に無い Buff のフィールド: {f.name}"
            for f in dataclasses.fields(Buff) if f.name not in doc]


def check_factory_signatures(_doc):
    """§4: キャラのファクトリは引数順を揃える。"""
    import characters
    head = ["relics", "ornament", "light_cone", "substats"]
    # キャラのファクトリではないもの（共通の組み立て関数、仮の味方）は対象外
    skip = {"build_character", "placeholder_ally"}
    problems = []
    for name in getattr(characters, "__all__", []):
        factory = getattr(characters, name, None)
        if not callable(factory) or name in skip:
            continue
        params = list(inspect.signature(factory).parameters)
        if params[:len(head)] != head:
            problems.append(f"{name}() の引数順が規約と違う: {params[:len(head)]}")
    return problems


def check_deal_damage_attacker(_doc):
    """§6-3: deal_damage には必ず attacker= を渡す。"""
    problems = []
    for f, src in _iter_sources("core", "characters", "gear"):
        for m in re.finditer(r"(?:ctx|self)\.deal_damage\(", src):
            i, depth = m.end(), 1
            while i < len(src) and depth:
                depth += (src[i] == "(") - (src[i] == ")")
                i += 1
            if "attacker=" not in src[m.start():i]:
                line = src[:m.start()].count("\n") + 1
                problems.append(f"attacker= の無い deal_damage: {f}:{line}")
    return problems


def check_log_fields(_doc):
    """
    §4: LOG_FIELDS の列と、reserve_row が用意する席のキーが一致するか。

    列を書き出す側（simulation.LOG_FIELDS）と席を用意する側（context.reserve_row）は
    別ファイルにあるので、片方だけに列を足せる。ずれると csv.DictWriter が
    書き出しの瞬間に例外を出す（既定の extrasaction は "raise"）。
    """
    from core.engine import BattleContext, Party
    from core.simulation import LOG_FIELDS

    row = BattleContext(Party(members=[], shared_sp=0), [], []).reserve_row()
    problems = [f"LOG_FIELDS にあるが reserve_row が用意しない列: {k}"
                for k in LOG_FIELDS if k not in row]
    problems += [f"reserve_row が用意するが LOG_FIELDS に無い列: {k}"
                 for k in row if k not in LOG_FIELDS]
    return problems


def check_direct_row_append(_doc):
    """§6-5: ログ行は reserve_row / record_action を通す。"""
    problems = []
    for f, src in _iter_sources("core", "characters", "gear"):
        for m in re.finditer(r"rows\.append\(", src):
            line = src[:m.start()].count("\n") + 1
            # reserve_row の内部実装だけは例外
            if f.name == "context.py" and "def reserve_row" in src[:m.start()][-800:]:
                continue
            problems.append(f"rows への直接 append: {f}:{line}")
    return problems


# §4「EP変化と必殺技の判定」で認めている呼び出し口。ここ以外から呼ばない。
SANCTIONED_REACTION_CALLS = {
    ("simulation.py", "resolve_reactions"): 1,
    ("simulation.py", "resolve_ultimates"): 1,
    ("context.py", "resolve_reactions"): 1,
}


def check_ultimate_call_sites(_doc):
    """
    §4: 反応窓はターンランナーだけが開く。

    EP通知・行動記録・キットから直接開くと、行動途中への割り込みと
    台本の決定点水増しが起きる。入口を変えるときは ARCHITECTURE.md §4 も直す。
    """
    from collections import Counter

    found = []
    for f, src in _iter_sources("core"):
        for m in re.finditer(r"(?<!def )(resolve_reactions|resolve_ultimates)\(", src):
            found.append((f.name, m.group(1)))
    counts = Counter(found)
    if counts != SANCTIONED_REACTION_CALLS:
        return ["反応窓の呼び出し口が規定と異なる: "
                f"実際={dict(counts)}, 規定={SANCTIONED_REACTION_CALLS}"]
    return []


def check_stats_assumptions(_doc):
    """
    §3: 高速化が置いている前提を守る。

    1. `Stats` に `init=False` のフィールドが無い
       `__add__` / `__mul__` は `Stats(*values)` と位置引数で組み、
       値は `self.__dict__` から引く。`init=False` のフィールドは
       クラス属性になってインスタンスの `__dict__` に入らないので、
       最初の加算で `KeyError` になる。落ちること自体は安全だが、
       例外が出るのは `gear/substats.py` の読み込み中など原因から遠い場所なので、
       ここで名指しして原因を指し示す。
    2. `StatSources` が凍結されている
       `total()` のキャッシュは層が変わらないことに依存する。
       凍結を外すとキャッシュが黙って陳腐化する。
    3. `Stats` のフィールドに代入していない
       `sum_buffs` は層数1のバフの `Stats` をそのまま返す（確保を省くため）。
       誰かが書き換えるとバフの定義そのものが書き換わる。
    """
    import dataclasses
    from core.stats import STAT_NAMES, Stats, StatSources

    problems = []
    for f in dataclasses.fields(Stats):
        if not f.init:
            problems.append(f"Stats に init=False のフィールドがある: {f.name}")
    if not getattr(StatSources, "__dataclass_params__").frozen:
        problems.append("StatSources が凍結されていない（total() のキャッシュが陳腐化する）")

    pattern = re.compile(r"\.(" + "|".join(sorted(STAT_NAMES)) + r")\s*=(?!=)")
    for f, src in _iter_sources("core", "characters", "gear", "analysis"):
        if f.name == "stats.py":
            continue  # 定義そのもの
        for line in src.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if pattern.search(line):
                problems.append(f"Stats のフィールドに代入している: {f} -> {stripped}")
    return problems


def check_content_specs(_doc):
    """§4: 公開コンテンツが索引と個別仕様書を持つか。"""
    problems = []
    template = CONTENT_ROOT / "SPEC_TEMPLATE.md"
    for required in (CONTENT_INDEX, template):
        if not required.is_file():
            problems.append(f"コンテンツ文書が無い: {required.relative_to(ROOT)}")
    if problems:
        return problems

    index = CONTENT_INDEX.read_text(encoding="utf-8")
    rel_paths = set(re.findall(
        r"`((?:characters|light_cones|relics|ornaments)/[a-z0-9_]+\.md)`",
        index,
    ))
    for rel in sorted(rel_paths):
        path = CONTENT_ROOT / rel
        if not path.is_file():
            problems.append(f"索引にあるコンテンツ仕様が無い: docs/content/{rel}")
            continue
        spec = path.read_text(encoding="utf-8")
        if not re.search(r"^## \d+\. 状態仕様$", spec, re.M):
            problems.append(f"状態仕様の節が無い: docs/content/{rel}")
        if not re.search(r"^## \d+\. (?:実装との差異|実装差分|未実装・既知の限界)$", spec, re.M):
            problems.append(f"実装差異の節が無い: docs/content/{rel}")

    # characters/ のキット追加時に仕様書の追加を忘れない。
    for kit in sorted((ROOT / "characters").glob("*_kit.py")):
        content_id = kit.stem.removesuffix("_kit")
        rel = f"characters/{content_id}.md"
        if rel not in rel_paths:
            problems.append(f"キャラクター仕様が索引に無い: {rel}")

    # gear.__all__ のうち、装備実体と光円錐ファクトリを公開コンテンツとみなす。
    import gear
    from gear.light_cones import LightCone
    from gear.relic_sets import RelicSet

    for name in getattr(gear, "__all__", []):
        obj = getattr(gear, name)
        is_gear = isinstance(obj, (LightCone, RelicSet))
        is_light_cone_factory = (
            inspect.isfunction(obj) and obj.__module__ == "gear.light_cones"
        )
        if name == "NO_LIGHT_CONE" or not (is_gear or is_light_cone_factory):
            continue
        if f"`{name}`" not in index:
            problems.append(f"公開装備がコンテンツ索引に無い: {name}")

    return problems


CHECKS = [
    ("依存の向き（core → 上位層なし）", check_layering),
    ("依存の向き（analysis → core のみ）", check_analysis_layering),
    ("フック名の一覧", check_hooks),
    ("ステータスのレイヤー順", check_stat_layers),
    ("乱数ストリームの一覧", check_rng_streams),
    ("Buff のフィールド", check_buff_fields),
    ("ファクトリの引数順", check_factory_signatures),
    ("deal_damage の attacker", check_deal_damage_attacker),
    ("ログ列の定義", check_log_fields),
    ("ログ行の追加経路", check_direct_row_append),
    ("必殺技判定の呼び出し口", check_ultimate_call_sites),
    ("Stats の構築前提", check_stats_assumptions),
    ("コンテンツ仕様の索引", check_content_specs),
]


def main() -> int:
    doc = DOC.read_text(encoding="utf-8")
    failed = 0
    for label, check in CHECKS:
        problems = check(doc)
        if problems:
            failed += 1
            print(f"  ✗ {label}")
            for p in problems:
                print(f"      {p}")
        else:
            print(f"  ✓ {label}")
    print()
    if failed:
        print(f"{failed} 件の不一致があります。実装か ARCHITECTURE.md のどちらかを直してください。")
        return 1
    print("ARCHITECTURE.md の記載は実装と一致しています。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
