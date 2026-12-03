"""
遺物のメイン/サブステータスの厳選値。

実データは gear/data/relic_stats.json に置き、ここはその読み込みと組み立てを行う。
セット効果とは独立に差し替えるものなので、別ファイルに分けてある。
組み立てた Stats は StatSources の substats レイヤーに入り、6部位
（トンネル4 + オーナメント2）のメインステータスとサブステータスの合計を表す。

JSONのキーは Honkai: Star Rail の内部プロパティ名（Enka.Network の API が返すものと
同じ）。外部からビルドを取り込むときに名前を変換せずに済ませるため。

使い方:
    from gear import ATK_CRIT              # 名前付きビルド（従来通り）
    from gear.substats import build_stats  # 部位とロール数から組み立てる
    from gear.substats import distribute_rolls, iter_main_combinations  # 総当たり用
"""

import json
from itertools import product
from pathlib import Path

from core.stats import Stats

DATA_PATH = Path(__file__).with_name("data") / "relic_stats.json"

with DATA_PATH.open(encoding="utf-8") as _f:
    DATA = json.load(_f)

STAT_MAP = DATA["stat_map"]            # 内部プロパティ名 -> Stats のフィールド名
SLOTS = DATA["slots"]                  # 部位ごとのメインステータス候補
SUBSTAT_ROLLS = DATA["substat_rolls"]  # サブ1回分の最大ロール値
ROLL_QUALITY = DATA["roll_quality"]    # high / mid / low の倍率

SLOT_ORDER = ("head", "hands", "body", "feet", "sphere", "rope")


def _to_field(prop: str) -> str:
    """内部プロパティ名を Stats のフィールド名に変換する。"""
    field = STAT_MAP.get(prop)
    if field is None:
        raise KeyError(f"未知のプロパティ名です: {prop!r}（stat_map に追加してください）")
    return field


def main_stat(slot: str, prop: str) -> Stats:
    """
    指定した部位のメインステータス1つ分を Stats にする。

    slot: head / hands / body / feet / sphere / rope
    prop: 内部プロパティ名（例: "CriticalDamageBase"）
    """
    if slot not in SLOTS:
        raise KeyError(f"未知の部位です: {slot!r}（{', '.join(SLOT_ORDER)} のいずれか）")
    options = SLOTS[slot]["main_options"]
    if prop not in options:
        raise KeyError(
            f"{slot} に {prop!r} は付きません。候補: {', '.join(sorted(options))}"
        )
    return Stats(**{_to_field(prop): options[prop]})


def substat(prop: str, rolls: float = 1.0, quality: str = "high") -> Stats:
    """
    サブステータスを指定回数ロールした分を Stats にする。

    rolls: ロール回数。6部位ぶんの合計を1つの数で表す
    quality: high（最大）/ mid（×0.9）/ low（×0.8）
    """
    if prop not in SUBSTAT_ROLLS:
        raise KeyError(
            f"{prop!r} はサブステータスになりません。"
            f"候補: {', '.join(sorted(SUBSTAT_ROLLS))}"
        )
    if quality not in ROLL_QUALITY:
        raise KeyError(f"未知のロール品質です: {quality!r}（high / mid / low）")
    value = SUBSTAT_ROLLS[prop] * ROLL_QUALITY[quality] * rolls
    return Stats(**{_to_field(prop): value})


def build_stats(mains: dict | None = None,
                substats: dict | None = None,
                quality: str = "high") -> Stats:
    """
    部位のメインとサブのロール数から、厳選値の合計を組み立てる。

        build_stats(
            mains={"body": "CriticalDamageBase", "feet": "SpeedDelta"},
            substats={"CriticalChanceBase": 8, "AttackAddedRatio": 6},
        )

    mains は部位名からプロパティ名への辞書。省略した部位は何も付かない扱い。
    substats はプロパティ名からロール回数への辞書（6部位ぶんの合計）。
    """
    total = Stats()
    for slot, prop in (mains or {}).items():
        total = total + main_stat(slot, prop)
    for prop, rolls in (substats or {}).items():
        total = total + substat(prop, rolls, quality)
    return total


def from_spec(spec: dict) -> Stats:
    """
    JSONのビルド定義1つ分を Stats にする。

    stats を持つものはそのまま採用し（手置きの値）、
    mains / substats を持つものは build_stats で組み立てる。
    """
    if "stats" in spec:
        return Stats(**spec["stats"])
    return build_stats(spec.get("mains"), spec.get("substats"),
                       spec.get("quality", "high"))


def load_build(name: str) -> Stats:
    """名前付きビルドを Stats にする。"""
    if name not in DATA["builds"]:
        raise KeyError(
            f"未知のビルド名です: {name!r}。候補: {', '.join(sorted(DATA['builds']))}"
        )
    return from_spec(DATA["builds"][name])


def build_names() -> list:
    """定義済みのビルド名。"""
    return list(DATA["builds"])


def describe(name: str) -> str:
    """ビルドの説明（JSONの label）。"""
    return DATA["builds"][name].get("label", "")


# ------------------------------------------------------------
# 総当たり用の列挙
# ------------------------------------------------------------

def iter_main_combinations(slots=("body", "feet", "sphere", "rope"),
                           allowed: dict | None = None):
    """
    メインステータスの組み合わせを列挙する。

    head と hands は固定なので既定では対象外。
    allowed に {部位: [プロパティ名, ...]} を渡すと候補を絞れる
    （例: 脚は速度だけ見たい、球は風属性だけ見たい）。

        for mains in iter_main_combinations(allowed={"feet": ["SpeedDelta"]}):
            stats = build_stats(mains, {"CriticalDamageBase": 10})
    """
    allowed = allowed or {}
    options = [allowed.get(s, list(SLOTS[s]["main_options"])) for s in slots]
    for combo in product(*options):
        yield dict(zip(slots, combo))


def distribute_rolls(props, total_rolls: int):
    """
    サブステータスへのロール配分を列挙する。

    props に挙げたプロパティへ、合計 total_rolls 回のロールを割り振る全パターンを返す。
    厳選値の振り方を総当たりするときの起点になる。

        for subs in distribute_rolls(["CriticalChanceBase", "CriticalDamageBase"], 20):
            stats = build_stats(mains, subs)
    """
    props = list(props)
    if not props:
        yield {}
        return
    if len(props) == 1:
        yield {props[0]: total_rolls}
        return
    head, *rest = props
    for n in range(total_rolls + 1):
        for tail in distribute_rolls(rest, total_rolls - n):
            yield {head: n, **tail}


# ------------------------------------------------------------
# 名前付きビルド（従来通り import できるようにしておく）
# ------------------------------------------------------------

ATK_CRIT = load_build("ATK_CRIT")
HP_CRIT = load_build("HP_CRIT")
HP_SPEED = load_build("HP_SPEED")

ATK_CRIT_FULL = load_build("ATK_CRIT_FULL")
HP_CRIT_FULL = load_build("HP_CRIT_FULL")
