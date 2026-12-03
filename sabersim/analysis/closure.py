"""
0行動値の閉包（burst closure）。

必殺技も即行動も行動値を消費しない。したがってある時点から、**経過行動値を1も
進めずに到達できる状態**の集合が存在する。ここではその中で敵の残HPが最小になる
手順を探す。

なぜ `analysis/` に置くか
-------------------------
これはエンジンの挙動ではなく**評価の道具**だから。戦闘の進み方を変えるものでは
なく、「いまの局面から一気に出せる最大」を測って探索の順序付けに使う。
`core/` には入れない。

なぜ主ループを写経しないか
--------------------------
1手の進め方を自前で書くと、行動値の加算・`current_time` の更新・カウントダウンの
扱いのどれかがずれ、**閉包の中でだけ違う結果が出る**。実際、写経で作った試作は
「閉包の中では倒し切ったのに、その手順を台本として再生すると倒せない」節点を
生んでいた。`core.simulation.pick_actor` / `perform_turn` をそのまま呼ぶ。

起点はループの外
----------------
`resolve_reactions()` は反応が無くなるまで内部でループするので、1回の
呼び出しで `ultimate_order` の決定点が複数出る。**その途中を起点にしてはいけない。**
複製した状態から反応窓を呼び直しても、ループの残りではなく最初から
始まるので、決定点を取りこぼす。

起点は「必殺技の解決が全て終わり、次に行動値が動く直前」に取る。したがって
閉包は反応解決を自分で呼ばない。エンジンが各ターン内で呼ぶぶんだけで
足りる。詳細は docs/BURST_CLOSURE.md §2。
"""
import copy
import hashlib
import time
from types import ModuleType

from core.entities import AP_THRESHOLD
from core.decisions import ACTION, ULTIMATE_ORDER, scope_of
from core.policies import (Plan, default_action_policy,
                           default_ultimate_order_policy)
from core.simulation import _start_wave, perform_turn, pick_actor

INF = float("inf")

# 同じ瞬間に何手まで進めるか。閉包は深くならないので小さくてよいが、
# 上限に当たった葉は「尽くせていない」ので、判定に使うときは区別すること。
DEFAULT_STEP_LIMIT = 12
DEFAULT_LEAF_LIMIT = 400
DEFAULT_TIME_LIMIT = 3.0

# 局面の指紋から外すもの。**ここに足すときは根拠を書くこと。**
# 外すと「違う状態を同じと見なす」側に倒れ、最適解を落としうる。
EXCLUDED_FIELDS = {
    # 行動ログ。履歴であって状態ではない。同じ状態に別経路で着いても行が違うので、
    # 含めると合流が一切成立しない
    "rows",
    # 1行動ぶんのログ集計。core/context.py に「ログの観測専用。挙動には一切
    # 影響しない」と明記されている
    "_action_detail",
    # 検査ハーネスが Party に付ける器。戦闘状態ではない
    "_snap_plan",
}


class NeedChoice(Exception):
    """選択列を使い切った。呼び出し側がここで分岐する。"""

    def __init__(self, options):
        self.options = tuple(options)
        super().__init__(str(self.options))


class ClosureDriver:
    """
    閉包の中の判断に、与えられた選択列で答える。

    **選択肢の作り方を `Plan` と完全に揃えること。** 揃っていないと、閉包が選んだ
    手が `Plan` の選択肢に無く、台本として再生できない。
    """

    def __init__(self, choices, options_fn, base_action=None, log=None):
        self.choices = list(choices)
        self.options_fn = options_fn
        self.base_action = base_action or {}
        self.used = 0
        # log が list なら、答えた決定点を (kind, actor, options, chosen) で残す。
        # 既定は None（記録しない）。探索は毎手この器を作り直すので、
        # 記録を常時有効にすると葉の数だけ無駄が出る。
        self.log = log

    def _take(self, options):
        if self.used < len(self.choices):
            chosen = self.choices[self.used]
            self.used += 1
            if chosen not in options:
                raise RuntimeError(f"再生できない選択: {chosen!r} not in {options!r}")
            return chosen
        raise NeedChoice(options)

    def _decide(self, kind, actor, options):
        """選択肢を求めてから答えるまでの唯一の経路。記録もここで行う。

        選択肢の組み立てと記録を別々に書くと、`Plan` と突き合わせたときに
        「閉包が何を見ていたか」がずれる。"""
        chosen = self._take(options)
        if self.log is not None:
            self.log.append((kind, actor, options, chosen))
        return chosen

    def action_policy(self, actor, party, ctx=None):
        base = self.base_action.get(actor.name) or default_action_policy
        if not scope_of(party).searchable(ACTION, actor.name):
            return base(actor, party, ctx)     # Plan と同じく決定点にしない
        options = tuple(self.options_fn(actor, party, ctx, base))
        return self._decide("action", actor.name, options)

    def choice_policy(self, kind, actor_name, options, default, ctx):
        """対象選択。範囲の判定は BattleContext.choose_unit が済ませてある。"""
        return self._decide(kind, actor_name, tuple(options))

    def ultimate_order_policy(self, candidates, ctx):
        if not scope_of(ctx.party).searchable(ULTIMATE_ORDER, "party"):
            return default_ultimate_order_policy(candidates, ctx)
        order = {id(c): i for i, c in enumerate(ctx.party.members)}
        ranked = sorted(candidates,
                        key=lambda c: (-getattr(c, "ultimate_priority", 0),
                                       order.get(id(c), 0)))
        options = tuple([c.name for c in ranked] + [None])
        chosen = self._decide("ultimate_order", "party", options)
        if chosen is None:
            return None
        return next(c for c in candidates if c.name == chosen)


class KitDefaultDriver:
    """
    閉包の中の判断に、**そのキャラ本来の方針（キット既定）**で答え、
    選んだ手を選択列として記録する。

    `Plan` の fallback 区間（`KIT_DEFAULT`）と**同じ答え方をすること**が要件。
    ここがずれると、記録した選択列を台本として再生したときに別の戦闘になる。
    `core/policies.Plan.action_policy` / `ultimate_order_policy` の
    fallback 側の分岐をそのまま写している。

    用途は `BurstSearch` の「キット既定の葉」だけ（`docs/BURST_CLOSURE.md` §10）。
    選択肢は答えに使わないが、**キットの選んだ手が合法手の表に入っていること**を
    確かめるために求める。入っていなければ表と方針が食い違っているので、
    黙って通さず落とす。
    """

    def __init__(self, options_fn, base_action=None):
        self.options_fn = options_fn
        self.base_action = base_action or {}
        self.choices: list = []

    def action_policy(self, actor, party, ctx=None):
        base = self.base_action.get(actor.name) or default_action_policy
        if not scope_of(party).searchable(ACTION, actor.name):
            return base(actor, party, ctx)     # 決定点ではないので記録しない
        options = tuple(self.options_fn(actor, party, ctx, base))
        chosen = base(actor, party, ctx)
        if chosen not in options:
            raise RuntimeError(
                f"キット既定の手が合法手の表に無い: {actor.name} "
                f"{chosen!r} not in {options!r}")
        self.choices.append(chosen)
        return chosen

    def ultimate_order_policy(self, candidates, ctx):
        picked = default_ultimate_order_policy(candidates, ctx)
        if scope_of(ctx.party).searchable(ULTIMATE_ORDER, "party"):
            self.choices.append(picked.name if picked is not None else None)
        return picked

    def choice_policy(self, kind, actor_name, options, default, ctx):
        self.choices.append(default)
        return default


def remaining_hp(ctx) -> float:
    """全ウェーブの残HP合計。現ウェーブだけだと、ウェーブを1つ倒した状態と
    倒していない状態が比較できない（docs/BURST_CLOSURE.md §5）。"""
    return ctx.remaining_hp_all_waves()


def leaf_rank(ctx, victory=False, av=INF) -> tuple:
    """
    閉包の葉を比べるキー。**小さいほど良い**（docs/BURST_CLOSURE.md §5）。

        1. 撃破したか      VICTORY なら撃破AV = 起点AV。これ以上良い択は無い
        2. 撃破AV          残りをキット既定で走らせた結果
        3. (ウェーブ数, 残HP)   2 が同点のとき

    **残HPを主キーにしてはならない。** B の値は撃破AVなのに葉の選択が残HPだと
    逆転する。深さ9の実測で、残HP最小の葉は最終AV 205.7、残HP最悪の葉が 157.9
    だった。残HPが要るのは、継続が打ち切られて撃破AVが並ぶときの同点処理だけ。

    `av` を渡さない（= INF）と 2 が全て同点になり、3 だけで決まる。これは
    「撃破AVを測る手立てが無い」ときの退避で、上の逆転が起きうる。
    """
    if victory:
        return (0, ctx.current_time, 0, 0.0)
    return (1, av, -ctx.wave_index, remaining_hp(ctx))


def progress(ctx) -> tuple:
    """後方互換。`leaf_rank` の第3段だけ。大きいほど良い。"""
    return (ctx.wave_index, -remaining_hp(ctx))


def party_alive(ctx) -> bool:
    return any(c.alive for c in ctx.party.members)


def _run_step(ctx, forced, options_fn, base_action, driver=None) -> str:
    """
    閉包を1手だけ進める。判断は forced で答え、足りなければ NeedChoice を投げる。

    **ctx は書き換わる。** 呼び出し側は複製を渡すこと。
    戻り値: VICTORY（最終ウェーブまで倒し切った）/ DEFEAT（味方全滅）
            / OPEN（閉包の外へ出た）/ CONT（まだ続く）

    `driver` を渡すと、その器を使い回す（`forced` は無視される）。手をまたいで
    選択列を消費し続けたい `replay_burst` だけが使う。探索側は手ごとに
    やり直すので毎回作り直す。
    """
    if driver is None:
        driver = ClosureDriver(forced, options_fn, base_action)
    ctx.party.ultimate_order_policy = driver.ultimate_order_policy
    ctx.party.choice_policy = driver.choice_policy
    for m in ctx.party.members:
        m.action_policy = driver.action_policy

    now = float(ctx.current_time)
    if not party_alive(ctx):
        return "DEFEAT"
    if ctx.current_wave_cleared():
        # ウェーブ切り替えは行動値を進めないので、閉包の中で次ウェーブが始まる。
        # **現ウェーブの全滅を勝利と扱ってはならない**（§4）。
        if not ctx.has_next_wave():
            return "VICTORY"
        ctx.wave_index += 1
        _start_wave(ctx, ctx.waves[ctx.wave_index], ctx.wave_index, now)
        return "CONT"

    # max_time を現在時刻に揃えることで、行動値が進む手は選ばれなくなる。
    # これが「閉包の外へ出た」の判定そのもの。
    actor, _elapsed = pick_actor(ctx, ctx.party, now, now)
    if actor is None:
        return "OPEN"
    perform_turn(actor, ctx.party, ctx, now)
    if not party_alive(ctx):
        return "DEFEAT"
    if ctx.all_waves_cleared():
        return "VICTORY"
    return "CONT"


class BurstSearch:
    """
    閉包を深さ優先で総当たりし、残HPが最小になる選択列を探す。

    分岐時は**その1手ぶんだけ**やり直す。根から再生する実装は O(葉数 × 深さ) で、
    序盤の閉包（葉1,822本）に47秒かかっていた。

    選択肢は優先度の降順（`None` は末尾）に並んでいるので、深さ優先は良い葉に
    早く当たる。上限で打ち切られても掴んでいる解は悪くない。

    閉包は木ではなく **DAG**。行動値が進まないので同じ状態に何通りもの経路で
    着く（深さ19で葉797本のうち相異なる状態は86個）。`dedup` を立てると既訪の
    状態で打ち切る。詳細は docs/BURST_CLOSURE.md §9。

    **`dedup=False` にできるのは検査のためだけ。** 検査6が「同じ指紋の葉」を
    2本ずつ集めるには、合流を潰さずに走らせる必要がある。
    """

    def __init__(self, options_fn, base_action=None,
                 step_limit=DEFAULT_STEP_LIMIT,
                 leaf_limit=DEFAULT_LEAF_LIMIT,
                 time_limit=DEFAULT_TIME_LIMIT,
                 on_leaf=None, dedup=True, evaluate=None):
        self.options_fn = options_fn
        self.base_action = base_action or {}
        self.step_limit = step_limit
        self.leaf_limit = leaf_limit
        self.time_limit = time_limit
        # 葉に着くたびに (ctx, choices, victory, limited) で呼ばれる観測用の口。
        # 検査が葉を集めるために使う。**探索の判断には一切関与しない。**
        self.on_leaf = on_leaf
        self.dedup = dedup
        # evaluate(ctx, choices) -> 撃破AV。渡さないと第2段が全て同点になり、
        # 残HPだけで選ぶ（逆転が起きうる。leaf_rank の説明を読むこと）
        self.evaluate = evaluate
        self.evaluated = 0
        # 指紋 -> その状態に最初に着いたときの手数。
        # **手数も持つ理由**: 同じ状態でも、浅く着いたほうが step_limit まで
        # 余裕がある。深く着いた記録で浅い訪問を潰すと、探索できたはずの
        # 部分木を落とす。
        self.seen = {}
        self.merged = 0
        self.step_limited = 0     # 手数の上限に当たった葉。**尽くせていない**
        self.best_rank = (9, INF, 0, INF)
        self.best_left = INF
        self.best_av = INF
        self.best_choices = ()
        self.leaves = 0
        self.branches = 0
        self.truncated = False
        self.killed = False
        self.t0 = 0.0
        self.done = False

    def _over_budget(self):
        if self.leaves >= self.leaf_limit or \
                time.perf_counter() - self.t0 > self.time_limit:
            self.truncated = True
            return True
        return False

    def _record(self, ctx, choices, victory=False, limited=False):
        self.leaves += 1
        if limited:
            self.truncated = True
        if self.on_leaf is not None:
            self.on_leaf(ctx, tuple(choices), victory, limited)
        av = INF
        if not victory and self.evaluate is not None:
            # **撃破AVで葉を選ぶ。** 1葉につき1戦闘を完走させるので高い。
            # 呼び出し側が用意する（前置を知っているのは呼び出し側だけ）。
            self.evaluated += 1
            av = self.evaluate(ctx, tuple(choices))
        r = leaf_rank(ctx, victory=victory, av=av)
        if r < self.best_rank:
            self.best_rank = r
            self.best_left = remaining_hp(ctx)
            self.best_av = ctx.current_time if victory else av
            self.best_choices = tuple(choices)
            if victory:
                self.killed = True
                self.done = True     # 撃破は下界に到達している。これ以上は無い

    def _step(self, base, choices, steps, forced):
        """base は書き換えない。forced を足しながら1手ぶんをやり直す。"""
        if self.done or self._over_budget():
            return
        work = copy.deepcopy(base)
        try:
            status = _run_step(work, forced, self.options_fn, self.base_action)
        except NeedChoice as need:
            self.branches += 1
            for opt in need.options:
                self._step(base, choices, steps, forced + (opt,))
                if self.done:
                    return
            return
        here = tuple(choices) + forced
        if status in ("VICTORY", "OPEN", "DEFEAT"):
            self._record(work, here, victory=(status == "VICTORY"))
            return
        if steps + 1 >= self.step_limit:
            # 手数の上限。葉・時間の上限とは原因が違うので別に数える
            self.step_limited += 1
            self._record(work, here, limited=True)
            return
        if self.dedup:
            # **既訪なら部分木を丸ごと打ち切る。** 行動値が進まないので、同じ
            # 状態からの続きはどの経路で着いたかに依らず同じ。
            #
            # **終端では判定しないこと。** `OPEN` は「同じ時刻に動ける者が居ない」
            # という意味で、`_run_step` は状態を変えずに返る。つまり OPEN の葉は
            # **自分の親と同じ状態**になる。終端でも判定すると、葉が全部その親に
            # 合流して1つも記録されない（実際にそうなった）。
            key = state_key(work)
            prev = self.seen.get(key)
            if prev is not None and prev <= steps + 1:
                self.merged += 1
                return
            self.seen[key] = steps + 1
        self._step(work, here, steps + 1, ())

    def _default_leaf(self, root):
        """
        **キット既定の手順を最初の葉として記録する**（`docs/BURST_CLOSURE.md` §10）。

        キット既定も閉包の中の一手順なので、閉包の定義に整合する。これを最初に
        掴むことで **`B <= A` が構成的に保証される**。

        無いとどうなるか: `None`（保留）が選択肢の末尾に並ぶので、深さ優先は
        「溜める」枝を必ず**最後**に訪れる。上限で打ち切られるとその枝に届かず、
        B が A より悪くなる。実測（4.5M×3、深さ19）では最良の葉
        `[None,None,None,None]` が263本中263番目で、既定の上限では届かなかった。

        分岐しないので `_step` の総当たりは通らない。1本なぞるだけ。
        """
        driver = KitDefaultDriver(self.options_fn, self.base_action)
        ctx = copy.deepcopy(root)
        status, steps = "CONT", 0
        while steps < self.step_limit:
            status = _run_step(ctx, (), self.options_fn, self.base_action,
                               driver=driver)
            steps += 1
            if status in ("VICTORY", "OPEN", "DEFEAT"):
                break
        else:
            self.step_limited += 1
        self._record(ctx, tuple(driver.choices),
                     victory=(status == "VICTORY"),
                     limited=(status not in ("VICTORY", "OPEN", "DEFEAT")))

    def run(self, root):
        self.t0 = time.perf_counter()
        self._default_leaf(root)
        self._step(root, (), 0, ())
        return BurstResult(
            choices=self.best_choices, remaining=self.best_left,
            killed=self.killed, truncated=self.truncated,
            leaves=self.leaves, branches=self.branches,
            merged=self.merged, states=len(self.seen),
            step_limited=self.step_limited,
            av=self.best_av, evaluated=self.evaluated,
            ms=(time.perf_counter() - self.t0) * 1000)


class BurstResult:
    __slots__ = ("choices", "remaining", "killed", "truncated",
                 "leaves", "branches", "merged", "states", "av",
                 "evaluated", "step_limited", "ms")

    def __init__(self, choices, remaining, killed, truncated,
                 leaves, branches, ms, merged=0, states=0,
                 av=INF, evaluated=0, step_limited=0):
        self.choices = choices
        self.remaining = remaining
        self.killed = killed
        self.truncated = truncated
        self.leaves = leaves
        self.branches = branches
        self.merged = merged      # 既訪で打ち切った回数
        self.states = states      # 相異なる状態の数
        self.av = av              # 選んだ葉の撃破AV（evaluate 無しなら INF）
        self.evaluated = evaluated
        self.step_limited = step_limited
        self.ms = ms

    def __repr__(self):
        return (f"<Burst {len(self.choices)}手 残{self.remaining:,.0f} "
                f"{'KILL ' if self.killed else ''}"
                f"{'打切 ' if self.truncated else ''}"
                f"葉{self.leaves} {self.ms:.0f}ms>")


class BurstObservation:
    """
    閉包を1本だけなぞったときの観測（`replay_burst` の戻り値）。**観測専用。**

    `decisions` は閉包が実際に答えた決定点の列で、`Plan.trace` の
    `(kind, actor, options, chosen)` と同じ形をしている。**これを突き合わせるために
    存在する。** 「どこかでずれている」ではなく「何番目の何がどうずれたか」を
    出せないと、原因の切り分けができない。
    """
    __slots__ = ("decisions", "status", "remaining", "wave_index",
                 "steps", "consumed")

    def __init__(self, decisions, status, remaining, wave_index, steps, consumed):
        self.decisions = decisions
        self.status = status
        self.remaining = remaining
        self.wave_index = wave_index
        self.steps = steps
        self.consumed = consumed

    @property
    def killed(self) -> bool:
        return self.status == "VICTORY"

    def __repr__(self):
        return (f"<BurstObs {self.status} {len(self.decisions)}決定点 "
                f"残{self.remaining:,.0f}>")


def replay_burst(root, choices, options_fn, base_action=None,
                 step_limit=DEFAULT_STEP_LIMIT) -> BurstObservation:
    """
    与えられた選択列で閉包を1本だけなぞり、**閉包が何を見て何を選んだか**を返す。

    `best_burst` が返した `choices` を渡すと、その葉に至る決定点の列が採れる。
    探索の結果を再現するだけなので状態は複製の中で閉じており、呼び出し側の
    `root` は書き換わらない。

    手をまたいで1つの `ClosureDriver` を使い回す点が `BurstSearch` と違う。
    あちらは分岐のたびにその手の頭からやり直すので手ごとに器を作り直すが、
    こちらは分岐しないので通しで消費してよい。消費の順序は同じになる。
    """
    ctx = copy.deepcopy(root)
    log: list = []
    driver = ClosureDriver(choices, options_fn, base_action or {}, log=log)
    status = "CONT"
    steps = 0
    while steps < step_limit:
        try:
            status = _run_step(ctx, (), options_fn, base_action or {}, driver=driver)
        except NeedChoice as need:
            # 選択列が足りない。best_burst の葉なら起きないが、手で作った列を
            # 渡したときは起きうるので、状態として返して呼び出し側に判断させる。
            status = f"NEED{list(need.options)!r}"
            break
        steps += 1
        if status in ("VICTORY", "OPEN", "DEFEAT"):
            break
    else:
        status = "TRUNCATED"
    return BurstObservation(decisions=list(log), status=status,
                            remaining=remaining_hp(ctx),
                            wave_index=ctx.wave_index, steps=steps,
                            consumed=driver.used)


def state_key(ctx, exclude=EXCLUDED_FIELDS):
    """
    局面の指紋。**手で列挙しない。** `ctx` から辿れるものを全部畳み込む。

    列挙する側を「含めるもの」にすると、キットが内部カウンタを増やしたときに
    黙って漏れる。漏れた指紋は**違う状態を同じと見なす**ので、合流を誤判定して
    最適解を落とす。逆に含めすぎても、同じ状態を別物と見なして**遅くなるだけ**。
    非対称なので、迷ったら含める側に倒す。丸めも同じ理由でしない。

    除外するのは `EXCLUDED_FIELDS` の3つと、呼び出し可能なもの・型・モジュール
    （状態を持たない）だけ。それぞれ根拠を書いてある。

    この関数が漏れていないことは `exp20_closure_spec.py` の検査6が確かめる。
    同値と判定した葉を実際に最後まで走らせ、撃破AVと決定点列が一致するかを見る。
    食い違ったら、そこで指紋が足りていないと分かる。
    """
    h = hashlib.blake2b(digest_size=16)
    feed = h.update
    seen = {}              # id -> 何番目に訪れたか。共有されたものを二度歩かない

    def emit(tag):
        feed(tag.encode("utf-8") if isinstance(tag, str) else repr(tag).encode("utf-8"))
        feed(b"\x00")

    def walk(o):
        if o is None or o is True or o is False:
            emit(repr(o))
            return
        t = type(o)
        if t in (int, float, str, bytes, complex):
            emit(repr(o))          # 丸めない
            return
        if isinstance(o, (type, ModuleType)) or callable(o):
            # キット・方針・フックは手続きであって状態ではない。
            # id を含めると複製のたびに変わるので名前だけ残す。
            emit("fn:" + getattr(o, "__name__", t.__name__))
            return
        oid = id(o)
        hit = seen.get(oid)
        if hit is not None:
            emit(f"ref:{hit}")     # 循環と共有の両方をここで畳む
            return
        seen[oid] = len(seen)
        if isinstance(o, dict):
            emit("dict")
            for k in sorted(o.keys(), key=repr):
                if isinstance(k, str) and k in exclude:
                    continue
                emit(repr(k))
                walk(o[k])
            emit("/dict")
            return
        if isinstance(o, (list, tuple)):
            emit("seq")
            for v in o:
                walk(v)
            emit("/seq")
            return
        if isinstance(o, (set, frozenset)):
            emit("set")
            for r in sorted(repr(v) for v in o):
                emit(r)
            emit("/set")
            return
        get = getattr(o, "getstate", None)
        if callable(get):
            emit("rng:" + repr(get()))   # 乱数の消費位置も状態
            return
        fields = _fields_of(o)
        if fields is None:
            emit("opaque:" + repr(o))
            return
        emit(t.__name__)
        for name in sorted(fields):
            if name in exclude:
                continue
            emit(name)
            walk(fields[name])
        emit("/" + t.__name__)

    walk(ctx)
    return h.hexdigest()


def state_diff(a, b, exclude=EXCLUDED_FIELDS, limit=40):
    """
    2つの状態を並行して歩き、**食い違ったフィールドを名指しで返す。**

    指紋が一致しないとき「どこかが違う」では直せない。検査6が同値と判定した葉の
    再生結果が食い違ったときも、この関数が「何を指紋に足せばよいか」を答える。
    """
    out = []
    seen = set()

    def walk(x, y, path):
        if len(out) >= limit:
            return
        if type(x) is not type(y):
            out.append(f"{path}: 型 {type(x).__name__} != {type(y).__name__}")
            return
        t = type(x)
        if x is None or t in (bool, int, float, str, bytes, complex):
            if x != y:
                out.append(f"{path}: {x!r} != {y!r}")
            return
        if isinstance(x, (type, ModuleType)) or callable(x):
            return
        key = (id(x), id(y))
        if key in seen:
            return
        seen.add(key)
        if isinstance(x, dict):
            for k in sorted(set(x) | set(y), key=repr):
                if isinstance(k, str) and k in exclude:
                    continue
                if k not in x or k not in y:
                    out.append(f"{path}[{k!r}]: 片方にしかない")
                    continue
                walk(x[k], y[k], f"{path}[{k!r}]")
            return
        if isinstance(x, (list, tuple)):
            if len(x) != len(y):
                out.append(f"{path}: 長さ {len(x)} != {len(y)}")
            for i, (u, v) in enumerate(zip(x, y)):
                walk(u, v, f"{path}[{i}]")
            return
        if isinstance(x, (set, frozenset)):
            if sorted(map(repr, x)) != sorted(map(repr, y)):
                out.append(f"{path}: 集合の中身が違う")
            return
        get = getattr(x, "getstate", None)
        if callable(get):
            if repr(get()) != repr(y.getstate()):
                out.append(f"{path}: 乱数の位置が違う")
            return
        fx, fy = _fields_of(x), _fields_of(y)
        if fx is None or fy is None:
            if repr(x) != repr(y):
                out.append(f"{path}: {x!r} != {y!r}")
            return
        for name in sorted(set(fx) | set(fy)):
            if name in exclude:
                continue
            if name not in fx or name not in fy:
                out.append(f"{path}.{name}: 片方にしかない")
                continue
            walk(fx[name], fy[name], f"{path}.{name}")

    walk(a, b, "ctx")
    return out


def _fields_of(o):
    """`__dict__` と `__slots__` の両方から集める。どちらも無ければ None。"""
    fields = {}
    d = getattr(o, "__dict__", None)
    if isinstance(d, dict):
        fields.update(d)
    for klass in type(o).__mro__:
        for name in getattr(klass, "__slots__", ()) or ():
            if name not in fields and hasattr(o, name):
                fields[name] = getattr(o, name)
    return fields or None


class BurstCache:
    """
    起点の指紋で閉包の結果を覚える。

    同じ瞬間に主ループが複数回まわるので、**別の節点が同じ起点に着く**。
    実測（4.5M×3体、深さ1〜26）では26節点に対し相異なる起点は13個で、
    半分が完全な重複計算だった。重い起点ほど重複の損が大きい
    （前置21 は2節点が共有し、1回25.3秒 → 25.3秒の無駄）。

    **正しさの根拠は検査6。** 「同じ指紋なら、そこから先は同じ」が成り立つから
    結果を使い回してよい。検査6が反証されたらこの表も一緒に無効になる。

    **場面をまたいで使い回さないこと。** 敵の構成が違えば別の表を作る。
    指紋は `ctx` から作るので敵HPは含まれるが、`evaluate` が何を測っているかは
    指紋に現れない。

    `on_leaf` を渡した呼び出しは覚えない。葉を1本ずつ見たい側にとって、
    表から返すのは「呼ばれない」ことを意味してしまうため。
    """

    def __init__(self, max_size=4096):
        self.max_size = max_size
        self.data = {}
        self.hits = 0
        self.misses = 0
        self.key_ms = 0.0

    def lookup(self, root, params):
        t0 = time.perf_counter()
        key = (state_key(root), params)
        self.key_ms += (time.perf_counter() - t0) * 1000
        got = self.data.get(key)
        if got is None:
            self.misses += 1
        else:
            self.hits += 1
        return key, got

    def store(self, key, value):
        if len(self.data) >= self.max_size:
            # 単純に古いものから捨てる。閉包は探索の進行につれて別の局面に
            # 移るので、直近ほど当たりやすい
            for k in list(self.data)[:max(1, self.max_size // 8)]:
                del self.data[k]
        self.data[key] = value
        return value

    def __repr__(self):
        n = self.hits + self.misses
        rate = (100.0 * self.hits / n) if n else 0.0
        return (f"<BurstCache {len(self.data)}件 命中{self.hits}/{n} "
                f"({rate:.0f}%) 指紋{self.key_ms:.0f}ms>")


def best_burst(root, options_fn, base_action=None, cache=None,
               **kw) -> BurstResult:
    """閉包を総当たりして、最良の選択列を返す（葉の順序は `leaf_rank`）。"""
    if cache is None or kw.get("on_leaf") is not None:
        return BurstSearch(options_fn, base_action, **kw).run(root)
    params = (kw.get("step_limit", DEFAULT_STEP_LIMIT),
              kw.get("leaf_limit", DEFAULT_LEAF_LIMIT),
              kw.get("time_limit", DEFAULT_TIME_LIMIT),
              kw.get("dedup", True),
              kw.get("evaluate") is not None)
    key, got = cache.lookup(root, params)
    if got is not None:
        return got
    return cache.store(key, BurstSearch(options_fn, base_action, **kw).run(root))


def priority_burst(root, options_fn, base_action=None,
                   step_limit=DEFAULT_STEP_LIMIT) -> BurstResult:
    """安い版: 分岐点で常に先頭（優先度が最大 / キット既定）を取る1本だけ。"""
    t0 = time.perf_counter()
    ctx = copy.deepcopy(root)
    choices, steps = [], 0
    status = "OUT"
    while steps < step_limit:
        forced = ()
        while True:
            work = copy.deepcopy(ctx)
            try:
                status = _run_step(work, forced, options_fn, base_action or {})
            except NeedChoice as need:
                forced = forced + (need.options[0],)
                continue
            break
        ctx = work
        choices.extend(forced)
        steps += 1
        if status in ("VICTORY", "OPEN", "DEFEAT"):
            break
    return BurstResult(choices=tuple(choices), remaining=remaining_hp(ctx),
                       killed=(status == "VICTORY"), truncated=False,
                       leaves=1, branches=0,
                       ms=(time.perf_counter() - t0) * 1000)


# ============================================================
# 起点の採取（SnapPlan）
# ============================================================
# **v25 で `exp20_closure_spec.py` からここへ移した。** 実験に置いたままだと、
# `plan_search`（本体）が実験を import することになり、層が逆流する。
#
# **`install_snap_hook` は暫定。** `core/simulation.pick_actor` を差し替えるので、
# 分析層がエンジンの関数を書き換えている。行儀は悪いが、
#   - `core/` のファイルには一切触らない
#   - 差し替えた関数は元の `pick_actor` をそのまま呼ぶだけで、挙動を変えない
# の2点で v25 の範囲では許容する。**v26 で `core/simulation.py` に正式なフックを
# 1つ設けて置き換えること。**
#
# なお、このモジュール自身は `from core.simulation import pick_actor` で
# **元の関数を束縛済み**なので、フックを入れても閉包の中では発火しない。
# 閉包が自分の内側で起点を採り直すのは意味が無いので、これが正しい。


class SnapPlan(Plan):
    """
    台本を使い切ったあと、**必殺技の解決が全て閉じ、次に行動値が動く直前**の
    状態を控える（仕様 §2）。

    反応解決ループの途中で複製すると、閉包がそのループを再開できず
    決定点を取りこぼす。そこで `pick_actor` を相乗りして、そこが呼ばれた瞬間＝
    ループの外に出た瞬間を捉える。

    **`snap_script` が節点の前置。** 台本を使い切ってから起点に着くまでの間に
    fallback が答えた決定点を含むので、`script` より長い。再生はこれを使う。

    `end_at` を渡すと、代わりに「決定点が end_at 個に達した後の最初の `pick_actor`」で
    控える。閉包が OPEN で終わった瞬間と**同じ時点**を実戦闘側で捕まえるための口で、
    検査2が残HPを突き合わせるのに使う。
    """

    def __init__(self, *a, end_at=None, **kw):
        super().__init__(*a, **kw)
        self.snapshot = None
        self.snap_index = None
        self.snap_kind = None
        self.snap_script = None   # 起点時点の決定点列（= 節点の前置）
        self.snap_last = None     # 起点の直前の決定点（検査1が見る）
        self.armed = False        # 台本を使い切ったか
        self.end_at = end_at

    def action_policy(self, actor, party, ctx=None):
        if len(self.trace) >= len(self.script):
            self.armed = True
        return super().action_policy(actor, party, ctx)

    def ultimate_order_policy(self, candidates, ctx):
        if len(self.trace) >= len(self.script):
            self.armed = True
        return super().ultimate_order_policy(candidates, ctx)

    def choice_policy(self, kind, actor_name, options, default, ctx):
        if len(self.trace) >= len(self.script):
            self.armed = True
        return super().choice_policy(kind, actor_name, options, default, ctx)

    def maybe_snapshot(self, ctx):
        """
        `pick_actor` の直前に呼ばれる。ここが必殺技ループの外。

        **`armed` を見てはいけない。** `armed` は方針が呼ばれたときに立つが、
        `pick_actor` はその**前**に来る。台本がちょうど局面の境目で終わる節点は、
        その境目で `armed` がまだ False なので**次の境目まで飛ばされる**。
        飛ばされたぶんの決定点は fallback が答えて起点に焼き付くので、
        節点が本来持てるはずの自由度を失う。台本の長さから直接判定する。
        """
        if self.snapshot is not None or ctx is None:
            return
        ready = (len(self.trace) >= self.end_at if self.end_at is not None
                 else len(self.trace) >= len(self.script))
        if ready:
            self.snapshot = copy.deepcopy(ctx)
            self.snap_index = len(self.trace)
            self.snap_kind = "frame"
            self.snap_script = tuple(d.chosen for d in self.trace)
            self.snap_last = self.trace[-1] if self.trace else None


def install_snap_hook():
    """
    `pick_actor` に相乗りして、必殺技ループの外の瞬間を捕まえる。

    `core/` のファイルには手を入れない。**暫定の措置**（この節の冒頭を読むこと）。
    二重に掛からないよう `_snap_hooked` で守る。
    """
    import core.simulation as SIM
    if getattr(SIM, "_snap_hooked", False):
        return
    orig = SIM.pick_actor

    def pick_actor(ctx, party, elapsed, max_time):
        plan = getattr(party, "_snap_plan", None)
        if plan is not None:
            plan.maybe_snapshot(ctx)
        return orig(ctx, party, elapsed, max_time)

    SIM.pick_actor = pick_actor
    SIM._snap_hooked = True
