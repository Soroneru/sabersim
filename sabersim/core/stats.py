"""
ステータスの容器。

設計方針:
  「基礎ステータス」も「バフ」も同じ Stats 型で表し、単純な加算で合成する。
  実効ステータス = 基礎ステータス + Σ(バフ)

  こうしておくと、
    - 遺物・光円錐のビルド差分を Stats として渡すだけで反映できる
    - バフ効果も Stats の一部フィールドだけ埋めたものとして書ける
    - 後からフィールドを増やしても、加算のロジックは変えなくてよい

ダメージ計算式そのものはまだ実装しない（この段階では「入れ物」だけ用意する）。
最終値の求め方（攻撃力 = 基礎攻撃力 ×(1+攻撃力%) + 攻撃力実数）だけは、
HSRの仕様として確定しているのでヘルパー関数として置いてある。
"""

from dataclasses import dataclass, field, fields


# 属性の識別子（キャラ・敵の属性、属性ダメージ、属性耐性で使う）
ELEMENTS = ("wind", "fire", "ice", "lightning", "quantum", "imaginary", "physical")

# 弱点でない属性の既定の耐性。弱点属性は0%
DEFAULT_NON_WEAKNESS_RES = 0.20


@dataclass
class Stats:
    """
    加算合成できるステータス集合。

    重要: 全フィールドのデフォルトは 0.0 にしてある。
    「会心率の基礎値5%」「会心ダメージの基礎値50%」のような初期値は
    このクラスのデフォルトではなく、キャラの基礎ステータス側に明示的に書く。
    そうしないとバフ用の Stats を作るたびに基礎値が混入してしまうため。
    """

    # ---- 乗算のベースになる基礎値（キャラ基礎値 + 光円錐の値。ここも加算で合成する）----
    base_hp: float = 0.0
    base_atk: float = 0.0
    base_def: float = 0.0
    base_spd: float = 0.0

    # ---- 割合加算（遺物メイン/サブ、バフ）----
    hp_pct: float = 0.0
    atk_pct: float = 0.0
    def_pct: float = 0.0
    spd_pct: float = 0.0

    # ---- 実数加算（遺物メイン/サブ、バフ）----
    hp_flat: float = 0.0
    atk_flat: float = 0.0
    def_flat: float = 0.0
    spd_flat: float = 0.0

    # ---- 独立ステータス（パネルに表示されるもの）----
    crit_rate: float = 0.0        # 会心率
    crit_dmg: float = 0.0         # 会心ダメージ
    break_effect: float = 0.0     # 撃破特効（撃破ダメージの大きさ。削靭値には影響しない）
    break_efficiency: float = 0.0  # 弱点撃破効率（削靭値に乗算される。+50%なら0.5）
    energy_regen: float = 0.0     # EP回復効率（ボーナス分。+15%なら0.15）
    effect_hit: float = 0.0       # 効果命中
    effect_res: float = 0.0       # 効果抵抗
    healing_boost: float = 0.0    # 与える治癒量
    healing_taken: float = 0.0    # 受ける治癒量

    # ---- ダメージ計算用（パネルに出ないものを含む）----
    dmg_pct: float = 0.0          # 与ダメージ（属性・種別を問わない）
    def_ignore: float = 0.0       # 防御無視
    res_pen: float = 0.0          # 耐性貫通
    dmg_reduction: float = 0.0    # 被ダメージ軽減
    # ---- 狙われやすさ（ヘイト）----
    # 敵は味方のヘイト値の比で対象を選ぶ。実効値は base_aggro × (1 + aggro_pct)。
    # base_aggro が 0 のキャラは未指定と見なし DEFAULT_AGGRO を使う。
    base_aggro: float = 0.0
    aggro_pct: float = 0.0

    # ---- 属性ごとの与ダメージ ----
    # 風属性ダメージ+10%は風のダメージにしか乗らない。属性ごとに枠を分けることで、
    # 風のセット効果を量子キャラに装備しても乗らない、という当然の挙動になる。
    dmg_wind: float = 0.0
    dmg_fire: float = 0.0
    dmg_ice: float = 0.0
    dmg_lightning: float = 0.0
    dmg_quantum: float = 0.0
    dmg_imaginary: float = 0.0
    dmg_physical: float = 0.0

    # ---- 種別ごとの与ダメージ ----
    # 「必殺技ダメージ+60%」のように、特定の種別にしか乗らないバフの枠。
    dmg_basic: float = 0.0        # 通常攻撃
    dmg_skill: float = 0.0        # 戦闘スキル
    dmg_ultimate: float = 0.0     # 必殺技
    dmg_follow_up: float = 0.0    # 追加攻撃
    dmg_additional: float = 0.0   # 付加ダメージ
    dmg_dot: float = 0.0          # 持続ダメージ
    dmg_break: float = 0.0        # 撃破ダメージ

    # ---- 種別ごとの耐性貫通 ----
    # 「必殺技ダメージの耐性貫通+20%」のように、特定の種別にしか乗らない貫通の枠。
    # 必要な種別だけ足せばよい（damage.py は getattr で参照するので欠けていても動く）。
    res_pen_ultimate: float = 0.0

    # ---- 受け手側の修正（敵にも味方にも付く）----
    # 被ダメージ増加（脆弱）は敵が味方にかけることもあるので、味方側と同じ器に置く。
    dmg_taken_pct: float = 0.0
    res_all: float = 0.0              # 全属性耐性の増減。デバフはマイナスで入る
    toughness_taken_pct: float = 0.0  # 受ける削靭値への乗算修正。-1.0 で完全ブロック

    def __add__(self, other: "Stats") -> "Stats":
        """
        全フィールドを加算した新しい Stats を返す（元のインスタンスは変更しない）。

        **位置引数で組んでいるのは速度のため。** `fields()` は毎回タプルを
        組み直すうえ、`Stats(**kwargs)` は45個のキーワード引数を通す。
        この関数は1戦闘で1万回近く呼ばれるので、そこが実行時間の大半を占めていた。
        `_FIELD_NAMES` は宣言順なので、位置引数の順序と一致する。
        **`Stats` に `init=False` のフィールドを足すとこの前提が崩れる。**
        そのフィールドはクラス属性になりインスタンスの `__dict__` に入らないため、
        最初の加算で `KeyError` になる（`check_architecture.py` の
        「Stats の構築前提」が、原因から遠い場所で落ちる前に名指しする）。
        """
        d = self.__dict__
        if other is None:
            return Stats(*[d[n] for n in _FIELD_NAMES])
        o = other.__dict__
        return Stats(*[d[n] + o[n] for n in _FIELD_NAMES])

    __radd__ = __add__  # sum() で使えるようにする（初期値0の扱いは__add__側でNone許容）

    def __mul__(self, factor: float) -> "Stats":
        """全フィールドを定数倍する。バフの層数を掛けるのに使う。"""
        d = self.__dict__
        return Stats(*[d[n] * factor for n in _FIELD_NAMES])

    __rmul__ = __mul__

    def with_(self, **kwargs) -> "Stats":
        """一部フィールドだけ差し替えたコピーを作る（ビルド差分の記述用）"""
        base = {f.name: getattr(self, f.name) for f in fields(self)}
        unknown = set(kwargs) - set(base)
        if unknown:
            raise ValueError(f"未知のステータス名: {sorted(unknown)}")
        base.update(kwargs)
        return Stats(**base)

    def nonzero(self) -> dict:
        """0でないフィールドだけを辞書で返す（ログ・デバッグ表示用）"""
        return {f.name: getattr(self, f.name) for f in fields(self) if getattr(self, f.name) != 0}


# バフの stat 名として使える文字列の集合（タイポ検出に使う）
# 宣言順のフィールド名。__add__ / __mul__ が位置引数で組むために使う。
_FIELD_NAMES = tuple(f.name for f in fields(Stats))

STAT_NAMES = frozenset(_FIELD_NAMES)


# ============================================================
# ステータスの供給源（レイヤー）
# ============================================================

@dataclass(frozen=True)
class StatSources:
    """
    ステータスの供給源をレイヤーごとに分けて保持する。

    最適化では光円錐や遺物だけを差し替えて回すことになるので、
    「キャラ素の値」と「装備由来の値」を混ぜずに別々に持っておく。
    合計（total）が、バフを乗せる前の基礎ステータスになる。

      character  : キャラ素の値（基礎HP/攻撃/防御/速度、会心率5%・会心ダメ50%）
      traces     : 軌跡ボーナス（キャラごとに固定）
      light_cone : 光円錐（基礎ステータス + 効果によるステータス）
      relics     : トンネル遺物のセット効果（常時分）
      ornament   : 次元界オーナメントのセット効果（常時分）
      substats   : 実際に厳選した6部位のメイン/サブステータス

    セット効果（relics / ornament）と厳選値（substats）を分けているのは、
    この2つが独立に差し替わるため。「同じ鷹4を攻撃力型とHP型で比べる」といった
    比較が、セット効果の定義を触らずにできる。
    """

    character: Stats = field(default_factory=Stats)
    traces: Stats = field(default_factory=Stats)
    light_cone: Stats = field(default_factory=Stats)
    relics: Stats = field(default_factory=Stats)
    ornament: Stats = field(default_factory=Stats)
    substats: Stats = field(default_factory=Stats)

    # レイヤー名の一覧（dataclassのフィールドではない）
    LAYERS = ("character", "traces", "light_cone", "relics", "ornament", "substats")

    def total(self) -> Stats:
        """
        全レイヤーを合計した Stats（＝バフを乗せる前の基礎ステータス）。

        **結果をインスタンスに覚える。** 装備の6層は戦闘中に一度も変わらないのに、
        `effective_stats` が呼ばれるたび（1戦闘で1,200回超）に6回の加算を
        やり直していた。キャッシュが正しいのは `StatSources` が凍結されていて
        層を差し替えられないため（差し替えは `swap()` が新しい実体を返す）。
        `frozen=True` を外すとキャッシュが黙って陳腐化する。
        """
        cached = self.__dict__.get("_total")
        if cached is not None:
            return cached
        result = Stats()
        for name in self.LAYERS:
            result = result + getattr(self, name)
        # frozen なので通常の代入は弾かれる。キャッシュだけは __dict__ に直接置く
        self.__dict__["_total"] = result
        return result

    def swap(self, **kwargs) -> "StatSources":
        """
        一部のレイヤーだけ差し替えたコピーを返す（元は変更しない）。
        最適化ループで「遺物だけ交換」「光円錐だけ交換」する用途を想定。

        使用例:
            build_b = build_a.swap(relics=scholar_4pc, ornament=salsotto)
        """
        unknown = set(kwargs) - set(self.LAYERS)
        if unknown:
            raise ValueError(f"未知のレイヤー名: {sorted(unknown)}")
        layers = {name: getattr(self, name) for name in self.LAYERS}
        layers.update(kwargs)
        return StatSources(**layers)

    def breakdown(self) -> dict:
        """レイヤーごとの内訳を返す（デバッグ・確認用）"""
        return {name: getattr(self, name).nonzero() for name in self.LAYERS}


# ============================================================
# 基礎ステータスの雛形
# ============================================================

def character_layer(**kwargs) -> Stats:
    """
    キャラ素の値のレイヤーを作る。
    会心率5% / 会心ダメージ50% という全キャラ共通の初期値をここで入れる。
    """
    return Stats(crit_rate=0.05, crit_dmg=0.50).with_(**kwargs)


# ============================================================
# 実効ステータスの解決（レイヤー合計 + バフの合成）
# ============================================================

def buff_stats(buff) -> Stats | None:
    """バフの層あたりの数値を返す。参照型の効果は現在の値から計算する。"""
    return buff.stats if buff.stat_formula is None else buff.stat_formula(buff)


def sum_buffs(unit, *, shared_only: bool = False, exclude_buff: str | None = None) -> Stats:
    """
    unit（Character/Enemy）が持つバフを合計した Stats を返す。

    敵味方で分岐しない。防御力ダウンも脆弱も耐性ダウンも Stats のフィールドに
    なったので、同じ経路で合成できる。
    層数を持つバフは stats に層数を掛けてから足す。

    **層数1のバフは掛け算せず、先頭のバフは足さずにそのまま使う。**
    `Stats` は誰も書き換えないので、参照を共有しても安全
    （書き換えないことは `check_architecture.py` が検査する）。
    バフが1つも無ければ `Stats()` の確保すら省く。
    """
    total = None
    for buff in getattr(unit, "buffs", ()):
        if (shared_only and not buff.share_with_memosprites) or buff.name == exclude_buff:
            continue
        stats = buff_stats(buff)
        if stats is None:
            continue  # 層数だけを持つカウンタや、状態を示すだけの印
        s = stats if buff.stacks == 1 else stats * buff.stacks
        total = s if total is None else total + s
    return total if total is not None else Stats()


def enemy_modifiers(enemy) -> Stats:
    """
    敵に付いているバフ・デバフを合計した Stats を返す。

    敵の固有値（レベル・靭性・弱点・属性耐性）は enemy.stats 側にあり、
    増減する修正はすべてこちらに入る。
    """
    return sum_buffs(enemy)


def base_stats_of(unit) -> Stats:
    """バフを乗せる前の基礎ステータス（全レイヤーの合計）"""
    sources = getattr(unit, "stat_sources", None)
    return sources.total() if sources is not None else Stats()


def effective_stats(unit, *, exclude_buff: str | None = None) -> Stats:
    """基礎ステータス（レイヤー合計） + バフ合計 = 実効ステータス"""
    own = base_stats_of(unit) + sum_buffs(unit, exclude_buff=exclude_buff)
    summoner = getattr(unit, "summoner", None)
    if summoner is None:
        return own
    shared = base_stats_of(summoner) + sum_buffs(summoner, shared_only=True, exclude_buff=exclude_buff)
    return (shared + own).with_(
        base_hp=own.base_hp, hp_pct=own.hp_pct, hp_flat=own.hp_flat,
        base_spd=own.base_spd, spd_pct=own.spd_pct, spd_flat=own.spd_flat,
        energy_regen=0.0,
    )


# バフも装備も持たないユニット用の空の Stats（_partial が使う）
_ZERO = Stats()

DEFAULT_AGGRO = 100.0


def current_aggro(unit) -> float:
    """
    狙われやすさ（ヘイト値）。敵はこの値の比で攻撃対象を選ぶ。

    基礎値を指定していないキャラは DEFAULT_AGGRO として扱う。
    Stats の既定値0をそのまま使うと「絶対に狙われないキャラ」になってしまい、
    新しいキットで指定を忘れたときに例外も出ずに挙動だけ壊れるため。
    """
    stats = effective_stats(unit)
    base = stats.base_aggro or DEFAULT_AGGRO
    return max(0.0, base * (1.0 + stats.aggro_pct))


def damage_taken_multiplier(unit) -> float:
    """
    被ダメージ軽減を合成した倍率を返す。

    HSRでは軽減は発生源ごとに乗算で重なる（50%軽減と90%軽減の同時掛けは
    残り5%であって、足して140%軽減にはならない）。Stats は全フィールドを
    加算で合成するので、ここだけは発生源ごとに (1 - 軽減率) を掛け合わせる。
    """
    base = base_stats_of(unit).dmg_reduction
    buffs = getattr(unit, "buffs", ())
    summoner = getattr(unit, "summoner", None)
    if summoner is not None:
        base += base_stats_of(summoner).dmg_reduction
        buffs = list(buffs) + [b for b in summoner.buffs if b.share_with_memosprites]
    mult = 1.0 - base
    for buff in buffs:
        stats = buff_stats(buff)
        if stats is not None and stats.dmg_reduction:
            mult *= 1.0 - stats.dmg_reduction * buff.stacks
    return max(0.0, mult)


# ---- 最終値の算出（HSRの仕様: 基礎値×(1+割合) + 実数）----

def _partial(unit, base_name: str, pct_name: str, flat_name: str):
    """
    実効ステータスのうち3フィールドだけを合成して返す。

    `final_*` が要るのは45個のうち3個だけなのに、`effective_stats` を通すと
    全フィールドを合成した `Stats` を1つ確保することになる。
    `final_hp` は1戦闘で621回（`effective_stats` 呼び出しの51%）呼ばれるので、
    ここが素通しだと確保だけで効いてくる。

    装備6層の合計は `StatSources.total()` のキャッシュから取るので実質ただ。
    バフはその場で3つぶんだけ足し込み、`Stats` を一度も作らない。
    **戻り値は `effective_stats(unit)` から同じ3つを読んだ場合と必ず一致する**
    （どちらも「層合計 + Σ バフ×層数」で、加算の順序だけが違う）。
    """
    if base_name not in ("base_hp", "base_spd") and getattr(unit, "summoner", None) is not None:
        stats = effective_stats(unit)
        return getattr(stats, base_name) * (1.0 + getattr(stats, pct_name)) + getattr(stats, flat_name)
    sources = getattr(unit, "stat_sources", None)
    base_stats = sources.total() if sources is not None else _ZERO
    d = base_stats.__dict__
    base = d[base_name]
    pct = d[pct_name]
    flat = d[flat_name]
    for buff in getattr(unit, "buffs", ()):
        bs = buff_stats(buff)
        if bs is None:
            continue
        b = bs.__dict__
        k = buff.stacks
        base += b[base_name] * k
        pct += b[pct_name] * k
        flat += b[flat_name] * k
    return base * (1.0 + pct) + flat


def final_hp(unit) -> float:
    return _partial(unit, "base_hp", "hp_pct", "hp_flat")


def final_atk(unit) -> float:
    return _partial(unit, "base_atk", "atk_pct", "atk_flat")


def final_def(unit) -> float:
    return _partial(unit, "base_def", "def_pct", "def_flat")


def final_spd(unit) -> float:
    return _partial(unit, "base_spd", "spd_pct", "spd_flat")


# ============================================================
# 敵側のステータス
# ============================================================

@dataclass
class EnemyStats:
    """
    敵の固有値。バフ・デバフで動かない値だけを持つ。

    防御力ダウン・脆弱・耐性ダウン・削靭ブロックといった増減する修正は
    すべて味方側と同じ Stats に入り、バフ機構で一元管理される
    （被ダメージ増加は敵が味方にかけることもあるため、器を分ける理由が無い）。
    ここに残るのは、レベル・靭性の上限・弱点属性・属性ごとの耐性という
    「その敵が何者か」を決める値のみ。
    """
    level: int = 80
    base_def: float = 0.0

    # ---- 靭性・弱点 ----
    max_toughness: float = 0.0    # 最大靭性。0なら靭性を持たない（削靭の対象外）
    weaknesses: tuple = ()        # 弱点属性。攻撃側の属性がここに含まれる時だけ削靭できる

    # 属性耐性（属性ごと）。デフォルトは0扱いで、必要な属性だけ設定する
    res: dict = None

    def __post_init__(self):
        if self.res is None:
            self.res = {}

    def res_of(self, element: str) -> float:
        """
        属性耐性。res に明示されていればその値を使う。
        明示が無ければ「弱点属性は0%、それ以外は20%」という既定に従う
        （ボスなど例外的な耐性を持つ敵は res で個別に指定する）。
        """
        base = (self.res[element] if element in self.res
                else (0.0 if element in self.weaknesses else DEFAULT_NON_WEAKNESS_RES))
        return base
