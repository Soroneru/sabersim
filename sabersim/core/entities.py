"""
戦闘に登場するものの定義。

キャラ・敵・パーティといったデータ構造と、それらに直接ぶら下がる操作
（バフの継続管理、ステータスからの導出値、フックの収集）を置く。

ここは「状態を持つもの」の定義であり、戦闘の進め方は知らない。
"""

from dataclasses import dataclass, field
from enum import Enum

from core import damage as dmg
from core.stats import (StatSources, EnemyStats, effective_stats,
                        final_hp, final_spd, sum_buffs)


# ============================================================
# 行動値（アクションポイント）システム
# ============================================================
# HSR内部仕様: 各ユニットはアクションポイント(AP)を蓄積し、
# APが AP_THRESHOLD(=10000) に達すると行動する。
# 単位時間あたり速度の分だけAPが増える。基礎行動値 = AP_THRESHOLD / 速度。
AP_THRESHOLD = 10000.0

# 弱点撃破時の行動遅延率（基礎行動値に対する割合）
BREAK_DELAY_PCT = 0.25


class TurnKind(str, Enum):
    """現在演算中のターンを所有するものの種類。"""

    SYSTEM = "system"
    ALLY = "ally"
    ENEMY = "enemy"
    COUNTDOWN = "countdown"


class TurnPhase(str, Enum):
    """1ターン内の処理位置。"""

    START = "start"
    START_BUFF_TICK = "start_buff_tick"
    PRE_ACTION_ULTIMATE = "pre_action_ultimate"
    MAIN_ACTION = "main_action"
    REACTION = "reaction"
    END_BUFF_TICK = "end_buff_tick"
    END = "end"


@dataclass
class TurnState:
    """戦闘コンテキストが保持する、現在のターンと位相。"""

    turn_id: int
    kind: TurnKind
    owner: object = None
    phase: TurnPhase = TurnPhase.START


# ============================================================
# バフ / デバフ
# ============================================================

# 戦闘中ずっと続くバフの継続ターン。実際には解除処理か戦闘終了まで残る。
# tick_buffs で減算はされるが、現実の戦闘長では尽きない。
PERMANENT = 10 ** 9
# これを超える残りターンは「恒久」としてログに表示する
PERMANENT_DISPLAY_THRESHOLD = 10 ** 8

@dataclass
class Buff:
    """
    ゲーム上の1つの効果を1つの Buff で表す。原作の画面でアイコン1つに見えるものは
    ここでも1つになる。

    name は表示名であると同時に同一性でもある。refresh_buff と has_buff はこの名前の
    完全一致で判定するので、効果ごとに固有の名前を付けること。

    stats は数値効果。複数のステータスを配る効果でも1つの Buff に収まる。
    炉心共鳴やチャージのように、それ自体は数値を持たず層数だけを数えるものは
    stats=None にする（そこから派生する数値効果は別の Buff として貼り直す）。

    stacks は「1つの残りターンを共有する層」。層ごとに独立した持続時間を持つ効果は
    stacks に畳まず、別の Buff として複数持たせること（apply_buff がその用途）。

    owner は「誰のターンで残りターン数が減るか」を指す。
      None（既定）: バフを持っているユニット自身のターンで減る
      別のユニット : そのユニットのターンで減る

    後者は、味方全体や敵に配ったバフを配布者のターンで管理する効果に必要になる。
    例: トリビーの「神の啓示」は味方全体が持つが、トリビーのターンが回るたびに減る。

    source は「誰が付けたか」。減る主体（owner）とは別の情報で、敵へのデバフ付与の
    通知（on_debuff_inflicted）の宛先に使う。None なら owner を付与者とみなす。
    例: 千冶・刃の「修羅の炎」は付いた敵のターンで減る（owner=None）が、付けたのは刃（source=刃）。

    **付いたターンは数えない（原則、実機確認）。** 効果が付いた（または残りターンを
    付け直した）ターンの終了時には減らさない。例: セイバーのスキルの2ターンバフは、
    スキルを撃ったターンの終了後も2ターンのまま。fresh は「今のターンに付いた」印で、
    付与（BattleContext.apply_buff / refresh_buff、Buff.renew）で立ち、ターンの終わり
    （BattleContext.end_turn）に下りる。
    counts_applied_turn=True の効果だけは例外で、付いたターンの終了時にも減る
    （例: ブローニャ・停雲・白露・ジェパード・彦卿の必殺技。実機の検証による）。
    """
    name: str                       # 表示名かつ同一性。例: "Saber_skill"、"無量忿怒"
    duration: int                   # 残りターン数
    stacks: int = 1                 # 層数。1つの残りターンを共有する層の数
    stats: object = None            # Stats。数値効果を持たないなら None
    tick_timing: str = "turn_end"   # "turn_start"（ターン開始時に減る）/ "turn_end"（行動後に減る）
    owner: object = None            # 残りターンを減らす主体。Noneなら保持者自身
    source: object = None           # 付与者（付与通知の宛先）。Noneなら owner を使う
    counts_applied_turn: bool = False  # True なら付いたターンの終了時にも減る（例外の効果）
    fresh: bool = False             # 今のターンに付いた（付け直された）。ターンの終わりに下りる
    share_with_memosprites: bool = True  # False は各ユニットが独立した残りターンを持つ効果用
    blocks_ally_advance: bool = False   # 保持者とその精霊が他の味方を前倒しできない
    action_restriction: bool = False   # 行動制限系デバフとして解除の対象になる
    shield: float = 0.0                 # このバリアの吸収残量
    stat_formula: object = None        # (buff) -> Stats。指定時は stats に代えて評価する
    damage_trigger: object = None      # 保持者が敵にダメージを与えた後、ヒットごとに呼ぶ

    def renew(self, turns: int):
        """残りターンを付け直す。付け直したターンは数えない（fresh を立てる）。"""
        self.duration = turns
        self.fresh = True


def tick_buffs(actor, timing: str, units=None, skip_fresh: bool = False):
    """
    actor のターンに合わせてバフの残りターンを1減らし、0以下になったものを取り除く。

    units を渡すと、その全ユニットのバフを走査し、
      - owner が None のバフは、保持者が actor のときだけ減る（従来の挙動）
      - owner が actor のバフは、誰が持っていても減る
    units を省略した場合は actor 自身のバフだけを対象にする。

    skip_fresh=True（戦闘ループからの呼び出し）なら、今のターンに付いた効果
    （fresh）は減らさない。ただし counts_applied_turn=True の効果は減らす。

    必殺技や追加攻撃は行動値を消費しない追加行動なので、この関数は呼ばれない。
    """
    targets = [actor] if units is None else units
    for unit in targets:
        remaining = []
        for buff in unit.buffs:
            owner = buff.owner if buff.owner is not None else unit
            if buff.tick_timing == timing and owner is actor:
                if skip_fresh and buff.fresh and not buff.counts_applied_turn:
                    remaining.append(buff)   # 付いたターンは数えない
                    continue
                buff.duration -= 1
                if buff.duration > 0:
                    remaining.append(buff)
            else:
                remaining.append(buff)
        unit.buffs = remaining


def has_buff(unit, name: str) -> bool:
    """
    指定した名前のバフを持っているか。
    「結界が展開中か」「厄払いを持っているか」のような状態の判定に使う。
    状態そのものをバフとして表すことで、継続ターンの管理を一箇所に寄せられる。
    """
    return any(b.name == name for b in unit.buffs)


def buff_stacks(unit, name: str) -> int:
    """指定した名前のバフの層数。持っていなければ0。"""
    return sum(b.stacks for b in unit.buffs if b.name == name)


def format_buffs(unit) -> str:
    """
    保持中のバフを "名前(残りターン)" のカンマ区切りにする（ログ用）。
    層数が2以上のものは "名前x層数(残りターン)" と表記する。
    """
    def one(b):
        label = f"{b.name}x{b.stacks}" if b.stacks > 1 else b.name
        # 恒久バフは解除されるまで残るので、残りターン数に意味が無い
        turns = "∞" if b.duration > PERMANENT_DISPLAY_THRESHOLD else str(b.duration)
        return f"{label}({turns})"

    return ",".join(one(b) for b in unit.buffs)


def format_all_buffs(units) -> str:
    """
    複数ユニットのバフを "名前[バフ,バフ]" を "|" で連結した形にする（ログ用）。

    味方のバフと敵のデバフは同じ Buff・同じ表記なので、束ね方も共通で済む。
    ブロックの中身は format_buffs と完全に同じ書式にしてあるので、
    解析側は "|" と "[]" を剥がしてから既存のパーサをそのまま使える。

    バフを1つも持たないユニットも空の [] で残す。バフが無いことと
    そのユニットが場に居ないことを区別できないと、維持率が数えられないため。
    """
    return "|".join(f"{u.name}[{format_buffs(u)}]" for u in units)


def format_ally_hp(members) -> str:
    """
    味方のHPを "名前[残り/最大]" の形で並べる（ログ用）。倒れていれば ",ko" を付ける。

    耐久の最適化では「誰がどれだけ削られたか」「回復が間に合っていたか」が要る。
    行動者のHP（actor_hp_cur）だけでは、殴られた側が行動していない間の推移が追えない。
    """
    return "|".join(
        f"{c.name}[{round(c.hp, 1)}/{round(current_max_hp(c), 1)}"
        f"{'' if c.alive else ',ko'}]"
        for c in members
    )


def format_enemy_state(enemies) -> str:
    """
    敵の残HP・靭性・撃破状態を "名前[hp=,tough=現在/最大,broken=]" の形で並べる（ログ用）。

    倒した敵も含める。いつ落ちたかが分からないと、撃破の順序と
    大技を撃った時点の敵数が対応づけられないため。
    """
    return "|".join(
        f"{e.name}[hp={round(e.hp, 1)},"
        f"tough={round(e.toughness, 1)}/{round(e.stats.max_toughness, 1)},"
        f"broken={1 if e.broken else 0}{'' if e.alive else ',dead'}]"
        for e in enemies
    )


# ============================================================
# ログの詳細列
# ============================================================
# 列の並び（LOG_FIELDS）は simulation.py が組み立てるが、名前の一覧はここに置く。
# 席を用意する側（context.reserve_row）と列を書き出す側（simulation）で
# 名前がずれると csv.DictWriter が例外を出すので、定義を1箇所に集める。

# 場に居る全員のバフ
BUFF_SNAPSHOT_FIELDS = ("ally_buffs", "enemy_buffs")

# 場に居る全員の残量（HP・靭性・撃破）
STATE_SNAPSHOT_FIELDS = ("ally_hp", "enemy_state")

# その行動の中で起きたことの集計。行動が閉じた時点で書き戻す
ACTION_DETAIL_FIELDS = ("dmg_coeffs", "toughness_dealt", "broke",
                        "debuff_rolls", "healing", "sp_delta")

# 行動者の実効ステータス。最後の1つは、上の列に入らない0でない値をまとめたもの
ACTOR_STAT_FIELDS = (
    "actor_hp_cur", "actor_hp_max", "actor_atk", "actor_def", "actor_spd",
    "actor_crit_rate", "actor_crit_dmg", "actor_dmg_pct", "actor_energy_regen",
    "actor_break_effect", "actor_effect_hit", "actor_effect_res",
    "actor_stats_extra",
)

LOG_DETAIL_FIELDS = (BUFF_SNAPSHOT_FIELDS + STATE_SNAPSHOT_FIELDS
                     + ACTION_DETAIL_FIELDS + ACTOR_STAT_FIELDS)

# 行動者ステータスを持たない行（ウェーブ開始・敵の攻撃など）用の空欄一式
EMPTY_ACTOR_STATS = {name: "" for name in ACTOR_STAT_FIELDS}

# 行動の集計を持たない行（ウェーブ開始・弱点撃破など）用の空欄一式
EMPTY_ACTION_DETAIL = {name: "" for name in ACTION_DETAIL_FIELDS}

# 専用の列を持つステータス。actor_stats_extra からはこれらを除く。
# base_* / *_pct / *_flat は最終値（actor_atk など）に畳み込み済みなので同じく除く。
STATS_IN_OWN_COLUMN = frozenset({
    "base_hp", "hp_pct", "hp_flat",
    "base_atk", "atk_pct", "atk_flat",
    "base_def", "def_pct", "def_flat",
    "base_spd", "spd_pct", "spd_flat",
    "crit_rate", "crit_dmg", "dmg_pct", "energy_regen",
    "break_effect", "effect_hit", "effect_res",
})


# ============================================================
# データ構造
# ============================================================

@dataclass
class Character:
    """
    キャラの状態。数値のステータスは stat_sources（stats.py）に持たせ、
    ここには戦闘中に変化する状態と、エンジンから参照する設定だけを置く。

    パーティ内の配置は持たない。配置は Party.members のリスト順で表す。
    """
    name: str
    element: str = "wind"
    path: str = ""    # 運命（"nihility" など）。編成条件を見る効果が参照する
    stat_sources: StatSources = field(default_factory=StatSources)

    # EP（必殺技エネルギー）
    energy: float = 0.0
    max_energy: float = 100.0

    # 現在HP。最大HPはステータスから求めるのでフィールドには持たない
    # （バフで最大HPが変わるため、フィールドに持つと実効値と乖離する）
    hp: float = 0.0

    level: int = 80   # キャラレベル。防御係数の計算に使う
    eidolon: int = 0  # 星魂（凸）の段階。0=無凸、6=完凸。キット側が分岐や係数に使う
    # 行動ごとのEP回復量の上書き。{"enhanced_basic": (30, 0)} のように指定する。
    # 指定が無い行動は BASE_EP_GAIN の値を使う。
    energy_gain: dict = field(default_factory=dict)
    use_technique: bool = False  # 戦闘前に秘技を使うか。キャラごとに切り替えられる

    buffs: list = field(default_factory=list)
    kit: dict = field(default_factory=dict)          # 行動名 -> 関数、およびフック
    # キット以外のフック提供元（光円錐・遺物セット効果など）。
    # 各要素は {"on_after_ultimate": func, ...} の辞書。キットと同じフック名を使える。
    effect_sources: list = field(default_factory=list)
    custom_state: dict = field(default_factory=dict)  # キャラ固有リソース（例: セイバーの炉心共鳴）

    action_policy: object = None            # (actor, party, ctx) -> 行動名。Noneならデフォルト
    ultimate_trigger_policy: object = None  # (character, ctx) -> bool。Noneならデフォルト（即発動）
    # 複数が同時にEP満タンになったときの既定の順番。**大きいほど先に撃つ。**
    # これは硬いルールではなく既定値を決めるだけのヒューリスティックで、
    # 台本（Plan）は優先度も ultimate_trigger_policy も無視して誰でも指名できる。
    ultimate_priority: int = 0

    action_point: float = 0.0  # 遅延で負になりうる。AP_THRESHOLD到達で行動
    ready_mark: object = None  # 行動可能になった瞬間の記録（BattleContext.mark_ready）
    alive: bool = True
    takes_turns: bool = True  # False の間は行動順から外れ、行動値を凍結する


@dataclass(eq=False)
class Memosprite:
    """召喚者のステータスを共有する、編成枠を使わない味方ユニット。"""

    name: str
    summoner: Character
    stat_sources: StatSources
    hp: float
    kit: dict = field(default_factory=dict)
    buffs: list = field(default_factory=list)
    custom_state: dict = field(default_factory=dict)
    action_point: float = 0.0
    ready_mark: object = None
    alive: bool = True
    takes_turns: bool = True

    @property
    def level(self):
        return self.summoner.level

    @property
    def element(self):
        return self.summoner.element


@dataclass
class Enemy:
    name: str
    spd: float = 0.0
    hp: float = 0.0
    max_hp: float = 0.0
    element: str = "physical"
    flat_damage: float = 0.0  # 敵のダメージ計算が未実装の間の暫定値。0なら味方は倒れない
    stats: EnemyStats = field(default_factory=EnemyStats)
    buffs: list = field(default_factory=list)
    custom_state: dict = field(default_factory=dict)  # 挑発などの一時的な状態
    action_point: float = 0.0
    ready_mark: object = None  # 行動可能になった瞬間の記録（BattleContext.mark_ready）

    # ---- 靭性の実行時状態 ----
    # toughness は「現在の靭性」。初期化時に stats.max_toughness から充填される。
    # キットからは直接触らず、必ず BattleContext.reduce_toughness を経由すること
    # （弱点判定・撃破効率・敵側のブロックをそこで一括して処理するため）。
    toughness: float = 0.0
    broken: bool = False  # 弱点撃破状態か

    # 削靭値をブロック・軽減する敵のためのフック。
    # (enemy, amount, attacker, ctx) -> 実際に適用する削靭値 を返す。
    on_toughness_damage: object = None

    alive: bool = True

    def __post_init__(self):
        if self.toughness == 0.0:
            self.toughness = self.stats.max_toughness


# 行動名からダメージ種別を導く表。
# 強化通常のように行動名と種別が一致しないものがあるので、対応表として持つ。
ACTION_DAMAGE_TYPES = {
    "basic":          frozenset({dmg.BASIC}),
    "enhanced_basic": frozenset({dmg.BASIC}),
    "skill":          frozenset({dmg.SKILL}),
    "ultimate":       frozenset({dmg.ULTIMATE}),
    "follow_up":      frozenset({dmg.FOLLOW_UP}),
    "memosprite_skill": frozenset({dmg.MEMOSPRITE_SKILL}),
    "joint_follow_up": frozenset({dmg.FOLLOW_UP}),
}


@dataclass
class AttackResult:
    """
    1回の「行動」で行われた攻撃の結果。
    付加ダメージや確定ダメージは行動ではないので、ここには含めない
    （含めると付加ダメージが再び攻撃扱いになり、無限に連鎖してしまう）。
    """
    attacker: object
    action: str
    targets: list          # 命中した対象
    damages: list          # targets と同じ並びのダメージ
    types: frozenset = frozenset()  # ダメージ種別。追加攻撃に反応する効果はこれを見る

    @property
    def hit_count(self) -> int:
        return len(self.targets)

    @property
    def total_damage(self) -> float:
        return sum(float(d) for d in self.damages if isinstance(d, (int, float)))


@dataclass
class Countdown:
    """
    行動バーに乗るが、ユニットではないもの。

    Mortenax Bladeの「無量忿怒」のカウントダウンのように、決まった速度で行動値を進め、
    順番が回ってきた時に一度だけ効果を起こして消えるものを表す。
    キャラや敵と同じく行動値を持つので、行動順の前倒し・遅延の対象にもなる。
    """
    name: str
    spd: float
    on_expire: object          # (countdown, ctx) -> None
    owner: object = None       # 発生源のキャラ
    action_point: float = 0.0
    ready_mark: object = None  # 行動可能になった瞬間の記録（BattleContext.mark_ready）
    alive: bool = True


@dataclass
class Party:
    members: list           # list[Character]。インデックス = 配置（0始まり）
    shared_sp: int = 3      # パーティ共有スキルポイント
    sp_min: int = 0
    sp_max: int = 5
    # (candidates, ctx) -> Character | None。同じ瞬間に複数がEP満タンのとき
    # 誰が撃つかを決める。None ならエンジンの既定（キット方針 + 優先度）。
    # Plan がここを差し替えることで、順序そのものを台本で指定できる。
    ultimate_order_policy: object = None
    # (kind, actor_name, options, default_name, ctx) -> 選んだ名前。
    # 対象選択（ally_target / attack_target / enemy_target）を探索に開く窓口。
    # None なら常にキット既定（従来どおり）。Plan と閉包の器が差し替える。
    choice_policy: object = None
    # どの決定点を探索するか（core/decisions.DecisionScope）。None なら既定。
    decision_scope: object = None

    def can_use_skill(self) -> bool:
        return self.shared_sp > self.sp_min

    def use_skill(self):
        self.shared_sp = max(self.sp_min, self.shared_sp - 1)

    def use_basic(self):
        self.shared_sp = min(self.sp_max, self.shared_sp + 1)

    def gain_sp(self, amount: int = 1):
        """通常攻撃以外の要因でSPを得る（セイバーの即行動時のSP+1など）。"""
        self.shared_sp = min(self.sp_max, self.shared_sp + amount)


# ============================================================
# ステータスからの導出値
# ============================================================

def current_spd(unit) -> float:
    """
    実効速度。行動値システムはこの値を使うので、速度バフがそのまま行動順に反映される。
    stat_sources に base_spd が入っていなければ unit.spd を基礎値として使う（簡易テスト用）。
    """
    sources = getattr(unit, "stat_sources", None)
    if sources is not None and sources.total().base_spd > 0:
        return final_spd(unit)
    s = sum_buffs(unit)
    return getattr(unit, "spd", 0.0) * (1 + s.spd_pct) + s.spd_flat


def current_max_hp(unit) -> float:
    """
    実効最大HP。バフで最大HPが変わってもここを見れば常に正しい値になる。
    ステータスを持たないユニット（敵）は max_hp フィールドをそのまま使う。
    """
    sources = getattr(unit, "stat_sources", None)
    if sources is not None and sources.total().base_hp > 0:
        return final_hp(unit)
    return getattr(unit, "max_hp", 0.0)


def hp_ratio(unit) -> float:
    """残りHPの割合。最大HPが0なら0を返す。"""
    maximum = current_max_hp(unit)
    return unit.hp / maximum if maximum > 0 else 0.0


def current_energy_regen(unit) -> float:
    """
    EP回復効率の倍率。ステータス上の energy_regen が +15% なら 1.15 を返す。
    行動によるEP回復にはこれが掛かるが、固定量の回復には掛からない。
    """
    return 1.0 + effective_stats(unit).energy_regen


# ============================================================
# フック
# ============================================================

def collect_hooks(unit, name: str) -> list:
    """
    指定した名前のフックを、キットと装備（光円錐・遺物セット効果）から集めて返す。
    同じフック名を複数の提供元が持っていてもよく、登録順に全て呼ばれる。
    """
    hooks = []
    kit_hook = getattr(unit, "kit", {}).get(name)
    if kit_hook is not None:
        hooks.append(kit_hook)
    for source in getattr(unit, "effect_sources", ()):
        hook = source.get(name)
        if hook is not None:
            hooks.append(hook)
    return hooks


def fire_hooks(unit, name: str, ctx, **kwargs):
    """集めたフックを順に呼ぶ。"""
    for hook in collect_hooks(unit, name):
        hook(unit, ctx, **kwargs)
