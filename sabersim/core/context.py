"""
戦闘コンテキスト。

キットや装備の効果が戦況を操作するための唯一の窓口。
ダメージ、回復、撃破、靭性、行動順、バフ、ログのすべてをここ経由で行う。

キットが状態を直接書き換えないようにしているのは、
「削靭をブロックする敵」のような割り込みを後から挟めるようにするため。
"""

import hashlib
import random
from dataclasses import dataclass

from core import damage as dmg
from core.energy import add_energy_flat, gain_energy
from core.entities import (AP_THRESHOLD, ACTION_DAMAGE_TYPES, AttackResult,
                           BREAK_DELAY_PCT, Buff, Character, EMPTY_ACTION_DETAIL,
                           EMPTY_ACTOR_STATS, Enemy, Memosprite, Party, PERMANENT,
                           STATS_IN_OWN_COLUMN,
                           TurnKind, TurnPhase, TurnState,
                           collect_hooks, current_max_hp, fire_hooks, format_all_buffs,
                           format_ally_hp, format_buffs, format_enemy_state, has_buff)
from core.policies import (ULTIMATE_ROUND_LIMIT, UltimateLoopError,
                           default_ultimate_order_policy)
from core.decisions import scope_of
from core.rng import DEFAULT_SETTINGS, SimSettings, STREAM_DEBUFF
from core.stats import (Stats, StatSources, current_aggro, effective_stats, final_atk, final_def,
                        final_hp, final_spd, sum_buffs)


# ============================================================
# ターゲット選択（暫定）
# ============================================================

def choose_enemy_target(enemies):
    """味方が狙う敵。今は先頭固定。"""
    alive_enemies = [e for e in enemies if e.alive]
    return alive_enemies[0] if alive_enemies else None


TAUNT_KEY = "taunted_by"
TAUNT_SOURCE = "Taunt"        # 挑発の継続ターンを預けるバフ。数値効果は持たない


# ============================================================
# 行動ごとの集計（ログの観測専用。挙動には一切影響しない）
# ============================================================

def new_action_detail() -> dict:
    """
    1つの行動の中で起きたことを溜める器。

    行動が閉じた時点でログ行へ書き戻し、入れ子の行動に備えて退避・復元する。
    dmg_coeffs は「その行動で最もダメージが大きかったヒット」の係数だけを残す。
    全ヒットを残すと、全体攻撃で列が壊れるほど長くなるため。
    """
    return {
        "best_amount": 0.0,   # 係数を採用したヒットのダメージ
        "coeffs": None,       # そのヒットの係数の内訳
        "toughness": 0.0,     # 削った靭性の合計
        "broke": [],          # 弱点撃破した敵の名前
        "debuffs": [],        # 付着判定の記録 (バフ名, 成否)
        "healing": {},        # 回復量。対象名 -> 合計
    }


def format_action_detail(detail: dict, sp_delta: int) -> dict:
    """行動の集計をログの列に整形する。"""
    coeffs = detail["coeffs"]
    return {
        "dmg_coeffs": ",".join(f"{k}={round(v, 4)}" for k, v in coeffs.items()) if coeffs else "",
        "toughness_dealt": round(detail["toughness"], 1) if detail["toughness"] else "",
        "broke": ",".join(detail["broke"]),
        "debuff_rolls": ",".join(f"{name}:{result}" for name, result in detail["debuffs"]),
        "healing": ",".join(f"{name}:{round(total, 1)}"
                            for name, total in detail["healing"].items()),
        "sp_delta": sp_delta,
    }


def choose_player_target(characters, rng=None, attacker=None):
    """
    敵が狙う味方。挑発されていればその相手を必ず狙い、
    そうでなければヘイト値の比で抽選する。

    挑発は「継続ターンを持つバフ（TAUNT_SOURCE）」と
    「誰に挑発されたか（custom_state[TAUNT_KEY]）」の2つで表す。
    Buff は相手を指す欄を持たないので、期限だけをバフに預けている。
    バフが切れていれば custom_state は見ない。
    """
    alive_chars = [c for c in characters if c.alive]
    if not alive_chars:
        return None
    taunter = forced_player_target(attacker)
    if taunter is not None:
        return taunter
    picker = rng or random
    weights = [current_aggro(c) for c in alive_chars]
    if sum(weights) <= 0:
        return picker.choice(alive_chars)
    return picker.choices(alive_chars, weights=weights, k=1)[0]


def forced_player_target(attacker):
    """挑発されていれば、その相手（狙いが強制される）。されていなければ None。"""
    if attacker is not None and has_buff(attacker, TAUNT_SOURCE):
        taunter = getattr(attacker, "custom_state", {}).get(TAUNT_KEY)
        if taunter is not None and taunter.alive:
            return taunter
    return None


def adjacent_targets(primary, candidates) -> list:
    """
    拡散の対象。主対象を先頭に、生存者の並びで隣り合う者を後ろへ足す。
    主対象が先頭なら [主対象, 2番目] になり、従来の「先頭から2体」と一致する。
    """
    if primary not in candidates:
        return [primary]
    i = candidates.index(primary)
    out = [primary]
    for j in (i - 1, i + 1):
        if 0 <= j < len(candidates):
            out.append(candidates[j])
    return out


def default_resolve(actor, action, ctx: "BattleContext"):
    """
    キットが未実装のキャラ用のフォールバック。SPだけ増減させ、ダメージは0にする。
    戻り値: (targets, damages)
    """
    if action == "skill":
        ctx.party.use_skill()
    elif action in ("basic", "enhanced_basic"):
        ctx.party.use_basic()
    target = choose_enemy_target(ctx.enemies)
    return ([target] if target else []), ([0] if target else [])


# ============================================================
# 戦闘コンテキスト（キットから戦況を操作するためのAPI）
# ============================================================

@dataclass
class _ActionState:
    actor: object
    action: str
    attack_started: bool = False
    label: str = ""


class BattleContext:
    def __init__(self, party: Party, enemies: list, rows: list,
                 settings: SimSettings | None = None):
        self.party = party
        self.enemies = enemies
        self.settings = settings or DEFAULT_SETTINGS
        self.battle_started = False  # run_simulation が呼ばれるまで False。戦闘開始の必殺割り込みを防ぐ
        self._streams = self.settings.make_streams()
        self.rows = rows         # 行動ログ。撃破時のEP付与を遡るのにも使う
        self.current_time = 0.0  # 経過行動値。エンジンが各ターン開始時にセットする
        # 行動ではないダメージ（付加・確定・持続）の蓄積。行動の終わりにログ行へ書き戻す。
        self._extra_damage = []
        # 現在開いている行動の入れ子の深さ。0 = どの行動の中でもない。
        # ログの depth 列に出し、追撃がどの行動から生えたかを追えるようにする。
        self._depth = 0
        # 行動バーに乗るカウントダウン（Mortenax Bladeの結界など）
        self.countdowns = []
        self.memosprites = []
        self._active_action = None
        # ウェーブの一覧と現在位置。**ctx が持つのが要点。**
        # 以前は run_simulation のローカル変数だったので、ctx を複製しても
        # 「次のウェーブがあるか」「全ウェーブの残HP合計」が分からなかった。
        # 0行動値の閉包（analysis/closure.py）は複製した ctx の上で進むので、
        # ここに無いと途中のウェーブの全滅を勝利と誤判定する。
        # 詳細は docs/BURST_CLOSURE.md §7。
        self.waves = [list(enemies)]
        self.wave_index = 0
        # 戦闘中の演算は必ず、明示的なターンと位相の中で行う。
        self._turn_serial = 0
        self.turn_state = None
        # 「同じタイミング」を表す通し番号。行動（必殺技・攻撃・追加攻撃）1つ、
        # ターンの開始、時間経過による到達のたびに進む（mark_ready）
        self._timing_serial = 0
        # 追加攻撃は発生元の処理中には実行せず、反応位相で先入れ先出しに解決する。
        self._pending_follow_ups = []
        self._resolving_reactions = False
        # 現在開いている行動の中で起きたことの集計。行の終わりにログへ書き戻す。
        # 入れ子（必殺技の中の追撃）では begin_action が退避し、record_action で戻す。
        self._action_detail = new_action_detail()

    def begin_turn(self, kind: TurnKind, owner=None):
        """新しいターンを開始し、現在の所有者と位相を固定する。"""
        if self.turn_state is not None:
            raise RuntimeError("別のターンの途中で新しいターンを開始しました")
        self._turn_serial += 1
        self._timing_serial += 1
        self.turn_state = TurnState(self._turn_serial, TurnKind(kind), owner)

    def set_turn_phase(self, phase: TurnPhase):
        """現在のターンを次の位相へ進める。"""
        if self.turn_state is None:
            raise RuntimeError("ターン外で位相を変更しました")
        self.turn_state.phase = TurnPhase(phase)

    def end_turn(self):
        """現在のターンを閉じる。"""
        if self.turn_state is None:
            raise RuntimeError("開始されていないターンを終了しました")
        self.turn_state.phase = TurnPhase.END
        self.turn_state = None
        # 「今のターンに付いた」印を下ろす。次のターンからは通常どおり数える
        for unit in self.all_units():
            for buff in unit.buffs:
                buff.fresh = False

    def turn_log_fields(self) -> dict:
        """ログ行へ付与する現在ターンの識別情報。"""
        state = self.turn_state
        if state is None:
            return {"turn_id": "", "turn_kind": "", "turn_owner": "", "turn_phase": ""}
        owner = state.owner
        owner_name = getattr(owner, "name", owner) if owner is not None else ""
        return {
            "turn_id": state.turn_id,
            "turn_kind": state.kind.value,
            "turn_owner": str(owner_name),
            "turn_phase": state.phase.value,
        }

    def set_waves(self, waves: list, wave_index: int = 0):
        """ウェーブの一覧を教える。run_simulation が開始時に一度だけ呼ぶ。"""
        self.waves = [list(w) for w in waves] if waves else [[]]
        self.wave_index = wave_index

    def current_wave_cleared(self) -> bool:
        return not any(e.alive for e in self.enemies)

    def has_next_wave(self) -> bool:
        return self.wave_index + 1 < len(self.waves)

    def all_waves_cleared(self) -> bool:
        """**最終ウェーブまで倒し切ったか。** 現ウェーブの全滅と混同しないこと。"""
        return self.current_wave_cleared() and not self.has_next_wave()

    def remaining_hp_all_waves(self) -> float:
        """全ウェーブの残HP合計。ウェーブをまたいで進捗を比べるのに使う。"""
        return sum(max(e.hp, 0.0) for wave in self.waves for e in wave)

    @property
    def depth(self) -> int:
        """現在開いている行動の入れ子の深さ。エンジン側がログ行に書くのに使う。"""
        return self._depth

    def reserve_row(self, **fields) -> dict:
        """
        ログ上の席を先に確保して返す。中身は呼び出し側が後から書き込む。

        行を「行動が終わってから append」すると、その行動中に出た行
        （追撃・弱点撃破）が全て親より前に並び、結果が原因より先に載る。
        先に席を取っておけば、子は自然に親の後ろへ入る。
        """
        row = {
            "elapsed_av": round(self.current_time, 1),
            "depth": self._depth,
            "actor": "", "action": "", "action_label": "", "target": "",
            "buffs_received": "", "damage": "", "extra_damage": "",
            "sp_after": self.party.shared_sp, "energy_after": "",
        }
        row.update(self.turn_log_fields())
        row.update(self.snapshot_buffs())
        row.update(self.snapshot_state())
        row.update(EMPTY_ACTION_DETAIL)
        row.update(EMPTY_ACTOR_STATS)
        row.update(fields)
        self.rows.append(row)
        return row

    def snapshot_state(self) -> dict:
        """
        場に居る全員の残量を写し取る（ログの ally_hp / enemy_state 列）。

        味方は残HPと最大HP、敵は残HP・靭性・撃破状態。
        耐久の最適化では「誰がいつどれだけ削られ、回復が間に合ったか」が要り、
        火力側では「大技を撃った時点で敵が何体残っていたか」が要る。
        どちらも行動者1人の情報からは復元できない。読むだけで何も変えない。
        """
        return {
            "ally_hp": format_ally_hp(self.allies),
            "enemy_state": format_enemy_state(self.enemies),
        }

    def snapshot_buffs(self) -> dict:
        """
        場に居る全員のバフを写し取る（ログの ally_buffs / enemy_buffs 列）。

        buffs_received が行動者1人ぶんしか持たないので、
        「誰のバフがいつ重なっていたか」「敵のデバフが何ターン維持されたか」を
        後から数えられるようにするための観測用。読むだけで何も変えない。

        味方は倒れた者も含めて全員を出す。ブロック数が行ごとに変わると
        解析側で並べ替えが要るため。敵は生存中のものだけを出す
        （倒した敵に残っているデバフを維持率に数えないため）。
        """
        return {
            "ally_buffs": format_all_buffs(self.allies),
            "enemy_buffs": format_all_buffs([e for e in self.enemies if e.alive]),
        }

    def snapshot_actor_stats(self, unit) -> dict:
        """
        行動者の実効ステータス（バフ込み）を写し取る（ログの actor_* 列）。

        装備・編成の比較で「実際にどこまでバフが乗った状態で殴ったのか」を
        見るための観測用。effective_stats はレイヤー合計とバフ合計を足すだけで、
        乱数も状態も触らない。

        Enemy は stat_sources を持たず、effective_stats がデバフ分しか返さない。
        そのまま数値を書くと「防御力0」に見えてしまうので、味方以外は空欄にする。
        """
        if not isinstance(unit, (Character, Memosprite)):
            return dict(EMPTY_ACTOR_STATS)

        s = effective_stats(unit)
        extra = {k: v for k, v in s.nonzero().items() if k not in STATS_IN_OWN_COLUMN}
        return {
            "actor_hp_cur": round(unit.hp, 1),
            "actor_hp_max": round(final_hp(unit), 1),
            "actor_atk": round(final_atk(unit), 1),
            "actor_def": round(final_def(unit), 1),
            "actor_spd": round(final_spd(unit), 1),
            "actor_crit_rate": round(s.crit_rate, 4),
            "actor_crit_dmg": round(s.crit_dmg, 4),
            "actor_dmg_pct": round(s.dmg_pct, 4),
            "actor_energy_regen": round(s.energy_regen, 4),
            "actor_break_effect": round(s.break_effect, 4),
            "actor_effect_hit": round(s.effect_hit, 4),
            "actor_effect_res": round(s.effect_res, 4),
            "actor_stats_extra": ",".join(f"{k}={round(v, 4)}" for k, v in extra.items()),
        }

    def choose_unit(self, kind: str, actor, candidates, default, action: str | None = None):
        """
        対象選択の唯一の窓口。キットとエンジンは対象を決める場所でここを呼ぶ。

        kind      core/decisions の種類（ally_target / attack_target / enemy_target）
        actor     判断するユニット（キャラか敵）
        candidates その時点で選べる対象（ユニットの列）
        default   キット既定の答え（固定のとき・台本を使い切った後はこれになる）
        action    どの行動の対象か（"basic" / "skill" ...）。範囲を行動ごとに切り替えるのに使う

        次のどれかなら default をそのまま返し、決定点にしない。
          - パーティに choice_policy が無い（台本なしの素の戦闘）
          - DecisionScope がこの種類・この行動者を探索しない設定
          - 選択肢が1つ以下
        これで既定の範囲では、この仕組みを入れる前と1バイトも変わらない。

        選択肢は名前で表し、先頭を default に揃える（ビームの同点の並びを安定させる）。
        """
        if default is None:
            return None
        ordered = [default] + [c for c in candidates if c is not default]
        if len(ordered) <= 1:
            return default
        policy = getattr(self.party, "choice_policy", None)
        if policy is None or not scope_of(self.party).searchable(kind, actor.name, action):
            return default
        names = tuple(c.name for c in ordered)
        chosen = policy(kind, actor.name, names, default.name, self)
        return next(c for c in ordered if c.name == chosen)

    def rng(self, name: str):
        """
        用途ごとに独立した乱数ストリームを返す（"crit" / "enemy" / "target"）。
        未知の名前を渡した場合はその場で新しいストリームを作る。
        """
        stream = self._streams.get(name)
        if stream is None:
            # 未知の用途は、名前から決定的にシードを作る（実行ごとに変わらないように）
            stream = random.Random(int.from_bytes(hashlib.md5(name.encode()).digest()[:4], "big"))
            self._streams[name] = stream
        return stream

    def resolve_damage_types(self, attacker, types) -> frozenset:
        """
        ダメージ種別の集合を確定させる。

        「味方の必殺技が追加攻撃を行うと見なされる」のように、
        種別を後から足す効果はここで割り込む。フックは集合を直接書き換える。
        """
        resolved = set(types or ())
        for member in self.allies:
            if not member.alive:
                continue
            for hook in collect_hooks(member, "modify_damage_types"):
                hook(member, self, attacker=attacker, types=resolved)
        return frozenset(resolved)

    def crit_dmg_bonus_vs(self, attacker, target, types) -> float:
        """
        相手によって変わる会心ダメージの合計。攻撃者の crit_dmg_vs_target フックが返す値を足す。
        例: 「防御力ダウン状態の敵に与える会心ダメージ+28%」。
        """
        return sum(hook(attacker, self, target=target, types=types)
                   for hook in collect_hooks(attacker, "crit_dmg_vs_target"))

    def compute_damage(self, attacker, target, base: float,
                       types=None, element: str | None = None,
                       *, crit_rate: float | None = None) -> float:
        """ダメージ基礎値から最終ダメージを求める。キットはこれを通す。"""
        if base > 0 and target is not None and target.alive:
            self._notify_attack_from_hit(attacker, types)
        return dmg.compute_damage(attacker, target, base, self,
                                  types=self.resolve_damage_types(attacker, types),
                                  element=element, crit_rate=crit_rate)

    def record_damage_coeffs(self, amount: float, coeffs: dict):
        """
        damage.compute_damage から呼ばれる、係数の内訳の報告口（観測専用）。

        1回の行動が複数ヒットに分かれるので、最もダメージの大きかったヒットの
        係数だけを残す。どの係数が頭を押さえているか（防御係数か、脆弱が
        乗っていないのか）を後から読むためのもので、挙動には影響しない。
        """
        if amount > self._action_detail["best_amount"]:
            self._action_detail["best_amount"] = amount
            self._action_detail["coeffs"] = coeffs

    def action_damage_types(self, attacker, action: str) -> frozenset:
        """行動名に対応するダメージ種別を返す（種別を足す効果も反映する）。"""
        return self.resolve_damage_types(attacker, ACTION_DAMAGE_TYPES.get(action, ()))

    # ---- ダメージ・バフ ----

    def deal_damage(self, target, amount: float, types=None, attacker=None):
        """
        HPを減らし、0以下になったら撃破処理を行う。

        types は表示のためだけに使う。行動そのもののダメージは damage 列に、
        付加・確定・持続・撃破ダメージは extra_damage 列に分けて記録する。

        attacker は撃破ボーナスEPの帰属に使う。ログから逆算すると、とどめを
        刺した行動の行はその時点でまだ書かれていないため本人を取り逃がす。
        ダメージを与えた時点でここに記録しておく。

        付加ダメージ・確定ダメージは、その効果の持ち主ではなく、引き金になった
        攻撃の攻撃者に帰属する（トリビーの結界の付加ダメージがセイバーの攻撃で
        発生したなら、撃破EPはセイバーが受け取る）。ダメージの計算自体は効果の
        持ち主のステータス基準なので、compute_damage に渡す相手とは別物。
        """
        if target is None or not target.alive:
            return
        if amount > 0:
            self._notify_attack_from_hit(attacker, types)
        extra = set(types or ()) - dmg.MAIN_TYPES
        if extra:
            label = "/".join(sorted(extra))
            self._extra_damage.append((target.name, label, float(amount)))
        if attacker is not None:
            target.custom_state["last_attacker"] = attacker
        if isinstance(target, (Character, Memosprite)):
            # バリアの継続は通常のバフと同じ。吸収しきれなかった分だけHPに入る。
            for buff in list(target.buffs):
                if amount <= 0:
                    break
                if buff.shield > 0:
                    absorbed = min(buff.shield, amount)
                    buff.shield -= absorbed
                    amount -= absorbed
                    if buff.shield == 0:
                        target.buffs.remove(buff)
        target.hp = max(0, target.hp - amount)
        ally_hit = amount > 0 and isinstance(target, Enemy) and isinstance(attacker, (Character, Memosprite))
        if ally_hit:
            hit_types = frozenset(types or ())
            for buff in attacker.buffs:
                if buff.damage_trigger is not None:
                    buff.damage_trigger(buff, self, attacker, target, amount, hit_types)
        if target.hp <= 0:
            self.knock_out(target)
        if ally_hit:
            for ally in self.allies:
                if ally.alive:
                    fire_hooks(ally, "on_ally_damage", self, attacker=attacker, target=target,
                               amount=amount, types=hit_types)

    def heal(self, target, amount: float, *, source=None):
        """
        HPを回復する。戦闘不能のユニットは対象にならない（復活は revive を使う）。
        受け手の「受ける治癒量」がここで乗る（与え手の治癒量は回復量の計算側で乗せる）。
        """
        if target is None or not target.alive or amount <= 0:
            return
        source = self._effect_source(source)
        fire_hooks(target, "on_before_heal_received", self, source=source)
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_before_heal", self, source=source, target=target)
        amount *= 1.0 + effective_stats(target).healing_taken
        before = target.hp
        target.hp = min(current_max_hp(target), target.hp + amount)
        # 実際に増えた分だけを記録する。満タン付近で溢れた分を回復量に数えると、
        # 治癒量ステータスの価値を過大に見積もることになる（観測専用）。
        healed = target.hp - before
        if healed > 0:
            healing = self._action_detail["healing"]
            healing[target.name] = healing.get(target.name, 0.0) + healed

    def grant_shield(self, target, amount: float, *, source=None,
                     name: str = "Shield", duration: int = PERMANENT):
        """バリアを付与する。同名のバリアは残量・継続ターンを更新する。"""
        if target is None or not target.alive or amount <= 0 or duration <= 0:
            return
        source = self._effect_source(source)
        fire_hooks(target, "on_before_shield_received", self, source=source)
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_before_shield", self, source=source, target=target)
        self.refresh_buff(target, Buff(name, duration, source=source, shield=amount))

    def consume_hp(self, character, amount: float) -> float:
        """
        自らHPを消費する。ダメージではないので戦闘不能にはならず、HP1で下げ止まる。
        戻り値: 実際に減った量。
        """
        if character is None or not character.alive:
            return 0.0
        before = character.hp
        character.hp = max(1.0, character.hp - amount)
        return before - character.hp

    # ---- 挑発 ----

    def taunt(self, enemy, character, turns: int = 1):
        """
        敵を挑発する。挑発されている間、その敵は挑発したキャラを必ず狙う。

        継続ターンは挑発された敵自身のターン終了時に減る（owner=None）。
        かけ直すと期限が更新される。
        """
        if enemy is None or not hasattr(enemy, "custom_state"):
            return
        enemy.custom_state[TAUNT_KEY] = character
        self.refresh_buff(enemy, Buff(name=TAUNT_SOURCE, duration=turns,
                                      stats=None, tick_timing="turn_end"))

    def clear_taunt(self, enemy):
        if enemy is not None and hasattr(enemy, "custom_state"):
            enemy.custom_state.pop(TAUNT_KEY, None)
            enemy.buffs = [b for b in enemy.buffs if b.name != TAUNT_SOURCE]

    # ---- カウントダウン ----

    def add_countdown(self, countdown):
        """行動バーにカウントダウンを乗せる。同名のものがあれば置き換える。"""
        self.countdowns = [c for c in self.countdowns if c.name != countdown.name]
        countdown.action_point = 0.0
        self.countdowns.append(countdown)
        return countdown

    def find_countdown(self, name: str):
        return next((c for c in self.countdowns if c.name == name and c.alive), None)

    def remove_countdown(self, countdown):
        if countdown is not None:
            countdown.alive = False
            self.countdowns = [c for c in self.countdowns if c is not countdown]

    # ---- 記憶の精霊 ----

    @property
    def allies(self) -> list:
        """場にいる味方。編成枠を参照する効果には party.members を使う。"""
        return [*self.party.members, *self.memosprites]

    def summon_memosprite(self, summoner: Character, name: str, *, max_hp: float,
                          spd: float, kit=None, takes_turns: bool = True) -> Memosprite:
        """最大HP・速度を指定して精霊を召喚し、登場の通知を送る。"""
        sprite = Memosprite(name, summoner, StatSources(character=Stats(base_hp=max_hp, base_spd=spd)),
                            hp=max_hp, kit=dict(kit or {}), takes_turns=takes_turns)
        self.memosprites.append(sprite)
        fire_hooks(sprite, "on_before_memosprite_summoned", self)
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_memosprite_summoned", self, sprite=sprite)
        return sprite

    def dismiss_memosprite(self, sprite: Memosprite):
        """退場させる。退場した精霊自身にも、持っていた状態を消す前に通知する。"""
        if sprite not in self.memosprites:
            return
        fire_hooks(sprite, "on_before_memosprite_dismissed", self)
        sprite.alive = False
        sprite.action_point = 0.0
        sprite.ready_mark = None
        self.memosprites.remove(sprite)
        fire_hooks(sprite, "on_memosprite_dismissed", self, sprite=sprite)
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_memosprite_dismissed", self, sprite=sprite)
        sprite.buffs.clear()

    # ---- 撃破・戦闘不能 ----

    def knock_out(self, unit):
        """
        HPが0になったユニットを行動不能にする。
        敵なら撃破ボーナスEPを味方に与え、味方なら戦闘不能として扱う。
        ウェーブの進行や勝敗の判定は、ターンの切れ目で戦闘ループ側が行う。

        味方の場合、倒れる前に on_before_knocked_out を呼ぶ。
        このフックの中でHPが1以上に戻れば戦闘不能にせず中断する
        （Mortenax Bladeの「致命打を受けても倒れない」がこれを使う）。
        バフを消すのは中断判定の後なので、フックからは結界などをまだ見られる。
        """
        if not unit.alive:
            return

        if isinstance(unit, (Character, Memosprite)):
            fire_hooks(unit, "on_before_knocked_out", self)
            if unit.hp > 0:
                return

        unit.hp = 0
        if isinstance(unit, Memosprite):
            self.dismiss_memosprite(unit)
            fire_hooks(unit, "on_knocked_out", self)
            return
        unit.alive = False
        unit.action_point = 0.0

        if isinstance(unit, Character):
            # 戦闘不能になったキャラは自身のバフを失う。
            # 他者に配ったバフは相手側に残るので、ここでは触らない。
            unit.buffs.clear()
            fire_hooks(unit, "on_knocked_out", self)
            for sprite in list(self.memosprites):
                if sprite.summoner is unit:
                    self.dismiss_memosprite(sprite)
        else:
            self._grant_defeat_energy(unit)

    def revive(self, character, ratio: float = 0.5):
        """
        戦闘不能のキャラを復活させる。行動値は0から再開する。
        """
        if character is None or isinstance(character, Memosprite) or character.alive:
            return
        character.alive = True
        character.hp = max(1.0, current_max_hp(character) * ratio)
        character.action_point = 0.0

    def _grant_defeat_energy(self, target):
        """
        とどめを刺した味方に撃破ボーナスEPを与える。
        EPが満タンになれば必殺技の発動判定も行う。

        撃破者は deal_damage が記録したものを使う。以前はログを遡って
        「その敵を最後に攻撃した味方」を探していたが、撃破が起きる時点では
        とどめを刺した行動の行がまだ書かれていないため、本人には決して
        辿り着けなかった（1つ前の行動が誤って撃破者になっていた）。
        """
        attacker = target.custom_state.get("last_attacker")
        if attacker is None or attacker not in self.party.members:
            return  # 敵同士のダメージや、攻撃者不明のダメージでは誰も得しない
        if not attacker.alive:
            return
        # gain_energy が ctx を受け取って notify_energy_changed を通すので、
        # 満タンの判定はそこで行われる。ここで重ねて呼ばないこと（§EP判定）。
        gain_energy(attacker, "enemy_defeated", self)

    def apply_buff(self, target, buff: Buff):
        """バフを付与する。同じ発生源のバフがあっても重ねて付く（スタックする効果用）。"""
        if target is not None:
            buff.fresh = True        # 付いたターンは数えない（Buff の註釈）
            target.buffs.append(buff)
            self._notify_debuff(target, buff)

    def refresh_buff(self, target, buff: Buff):
        """
        同じ発生源の既存バフを取り除いてから付与する。
        「効果は重ならず、かけ直すと継続時間が更新される」タイプのバフに使う。
        """
        if target is None:
            return
        target.buffs = [b for b in target.buffs if b.name != buff.name]
        buff.fresh = True            # 付け直したターンは数えない（Buff の註釈）
        target.buffs.append(buff)
        self._notify_debuff(target, buff)

    def _notify_debuff(self, target, buff: Buff):
        """
        味方が敵に効果を付与したことを、付与した味方に知らせる。
        付与者は Buff.source、無ければ Buff.owner で判定する（敵に貼るデバフの多くは
        付与者のターンで減らすので owner が付与者になっている。敵自身のターンで減る
        デバフは owner=None なので source で付与者を示す）。付与者の無い効果や、
        味方への付与は知らせない。
        """
        source = buff.source if buff.source is not None else buff.owner
        if not isinstance(source, (Character, Memosprite)) or not isinstance(target, Enemy):
            return
        fire_hooks(source, "on_debuff_inflicted", self, target=target, buff=buff)

    def try_inflict_debuff(self, source, target, buff: Buff, base_chance: float,
                           stream: str = STREAM_DEBUFF) -> bool:
        """
        デバフの付着を判定し、成功したときだけ付与する。付着したら True を返す。

        HSR の付着確率:
            実効確率 = 基礎確率 × (1 + 付与側の効果命中) × (1 - 受け手の効果抵抗)
        0〜1で頭打ちにする。基礎確率が100%でも効果抵抗があれば外れうる。

        確率が1.0でも必ず乱数を1つ消費する。重畳や効果命中を変えて比較したときに
        乱数列の長さが揃い、付着以外の差が混ざらないようにするため。

        「既に付いているなら判定しない」といった条件は効果ごとに違うので、
        呼び出し側で `has_buff` を見てから呼ぶこと。
        """
        if target is None or not getattr(target, "alive", True):
            return False
        hit = effective_stats(source).effect_hit if source is not None else 0.0
        res = effective_stats(target).effect_res
        chance = min(1.0, max(0.0, base_chance * (1.0 + hit) * (1.0 - res)))
        success = self.rng(stream).random() < chance
        self._action_detail["debuffs"].append(       # 観測専用
            (buff.name, "hit" if success else "miss"))
        if not success:
            return False
        self.apply_buff(target, buff)
        return True

    # ---- 行動順の操作 ----

    # 主行動が始まるまでの位相。この間に行動中の本人へかかった行動順の操作は無効
    # （実機確認: 前倒しは行動した後でなければ効かない。次ターンへ持ち越さない）。
    # 主行動の中で起きた操作は「行動した後」として効く。例: セイバーの戦闘スキルの
    # EP回復で魔力放出の条件を満たすと、即行動が発動する。
    _OWN_TURN_LOCKED_PHASES = frozenset({
        TurnPhase.START, TurnPhase.START_BUFF_TICK,
        TurnPhase.PRE_ACTION_ULTIMATE,
    })

    def _action_order_locked(self, unit) -> bool:
        """unit が今ターン中の本人で、まだ主行動を始めていないなら True。"""
        state = self.turn_state
        return (not getattr(unit, "takes_turns", True)
                or (state is not None and state.owner is unit
                    and state.phase in self._OWN_TURN_LOCKED_PHASES))

    def _effect_source(self, source):
        return self._active_action.actor if source is None and self._active_action else source

    def action_of(self, source):
        """source が現在解決中の行動の主体なら、その行動名を返す。"""
        active = self._active_action
        return active.action if active is not None and active.actor is source else None

    def _advance_blocked(self, target, source) -> bool:
        if self._action_order_locked(target):
            return True
        source = self._effect_source(source)
        if source is None or source is target or not isinstance(target, (Character, Memosprite)):
            return False
        summoner = getattr(source, "summoner", None)
        return any(b.blocks_ally_advance for unit in (source, summoner)
                   if unit is not None for b in unit.buffs)

    def mark_ready(self, unit, before: float, serial: int | None = None):
        """
        行動順の操作の後に呼び、行動可能（AP が閾値）になった瞬間を記録する。

        記録は (タイミングの通し番号, 到達前の残り行動値)。同時に行動可能な者が
        複数いるときの順番（simulation.pick_actor、実機確認）に使う:
          1. 後から行動可能になった方が先（通し番号が新しい方）
          2. 同じタイミングなら、到達前の残り行動値が小さかった方が先
          3. それも同じなら編成の左から（味方 → 敵 → カウントダウン）
        閾値を下回ったら記録を消す。
        """
        ready = unit.action_point >= AP_THRESHOLD - 1e-9
        if not ready:
            unit.ready_mark = None
            return
        if before >= AP_THRESHOLD - 1e-9:
            return                       # もともと行動可能。記録はそのまま
        from core.entities import current_spd
        spd = current_spd(unit)
        remaining = (AP_THRESHOLD - before) / spd if spd > 0 else float("inf")
        unit.ready_mark = (self._timing_serial if serial is None else serial,
                           round(remaining, 9))

    def immediate_action(self, character, *, source=None):
        """即行動。APを一気に閾値まで満たす。主行動前の本人には効かない。"""
        if self._advance_blocked(character, character if source is None else source):
            return
        before = character.action_point
        character.action_point = AP_THRESHOLD
        self.mark_ready(character, before)

    def advance_action(self, character, pct: float, *, source=None, from_start: bool = False):
        """
        行動順を pct（0〜1）だけ前倒しする。
        HSR仕様では前倒し量は基礎行動値ベースで、速度バフの影響を受けない。
        AP方式では AP_THRESHOLD × pct を加算することでこれを表現できる。
        from_start=True の場合は行動値の進みを0に戻してから前倒しする。
        主行動前の本人には効かない（_action_order_locked）。
        """
        if self._advance_blocked(character, source):
            return
        before = 0.0 if from_start else character.action_point
        character.action_point = min(AP_THRESHOLD, before + AP_THRESHOLD * pct)
        self.mark_ready(character, before)

    def delay_action(self, unit, pct: float):
        """
        行動順を pct（0〜1）だけ遅延させる。弱点撃破時の遅延などに使う。
        前倒しと同じく基礎行動値ベースなので、APを AP_THRESHOLD × pct 減らす。
        遅延後のAPは負になりうる。0で下げ止めると、現在APが少ないほど
        遅延量が失われ、指定割合どおりの行動順遅延にならない。
        主行動前の本人には効かない（_action_order_locked）。
        """
        if self._action_order_locked(unit):
            return
        before = unit.action_point
        unit.action_point -= AP_THRESHOLD * pct
        self.mark_ready(unit, before)

    # ---- 靭性・弱点撃破 ----

    def reduce_toughness(self, target, amount: float, attacker) -> float:
        """
        削靭を行う。キットは靭性を直接触らず、必ずこの関数を通す。

        処理の順序:
          1. 靭性を持たない / 撃破済み / 攻撃側の属性が弱点でない場合は削れない
          2. 攻撃側の弱点撃破効率を乗算する
          3. 敵側の修正（toughness_taken_pct、on_toughness_damage フック）を適用する
             ここで削靭をブロックする敵に対応できる
          4. 靭性が0になったら弱点撃破

        戻り値: 実際に削れた靭性値
        """
        if target is None or not target.alive or amount <= 0:
            return 0.0
        if target.stats.max_toughness <= 0 or target.broken:
            return 0.0
        if attacker is not None and attacker.element not in target.stats.weaknesses:
            return 0.0  # 弱点属性でなければ靭性は削れない

        applied = amount
        if attacker is not None:
            applied *= 1.0 + effective_stats(attacker).break_efficiency
        applied *= 1.0 + sum_buffs(target).toughness_taken_pct

        if target.on_toughness_damage is not None:
            applied = target.on_toughness_damage(target, applied, attacker, self)

        if applied <= 0:
            return 0.0

        before = target.toughness
        target.toughness = max(0.0, before - applied)

        if target.toughness <= 0:
            self._weakness_break(target, attacker)

        dealt = before - target.toughness
        self._action_detail["toughness"] += dealt   # 観測専用
        return dealt

    def _weakness_break(self, target, attacker):
        """
        弱点撃破。敵の行動を遅延させ、撃破状態に入れる。
        撃破ダメージはダメージ計算式が未実装なので、まだ発生させていない。
        靭性の回復は、撃破された敵が次のターンを終えた時点で行う（_take_enemy_turn）。
        """
        target.broken = True
        self._action_detail["broke"].append(target.name)   # 観測専用
        self.delay_action(target, BREAK_DELAY_PCT)

        if attacker is not None:
            fire_hooks(attacker, "on_weakness_break", self, target=target)

        self.reserve_row(
            actor=attacker.name if attacker is not None else "",
            action="weakness_break",
            target=target.name,
            damage="",  # TODO: 撃破ダメージ（ダメージ計算式の実装後）
        )

    def restore_toughness(self, target):
        """撃破状態を解除し、靭性を最大まで戻す。"""
        if target is None:
            return
        target.broken = False
        target.toughness = target.stats.max_toughness

    # ---- 必殺技（行動値を消費しない追加行動）----

    def resolve_reactions(self, *, allow_follow_ups=True, allow_ultimates=True):
        """
        現在の反応位相で、追加攻撃と必殺技を共通順序で解決する。

        追加攻撃を先入れ先出しで1件処理し、無ければ満タンの生存キャラから
        次の必殺技を1人選ぶ。新しい反応が生じたら先頭から繰り返す。
        行動途中とターン外では実行しない。
        """
        if not self.battle_started or self._depth > 0:
            return
        if self.turn_state is None:
            raise RuntimeError("ターン外で反応処理を実行しました")
        if self._resolving_reactions:
            return  # 発動中の入れ子呼び出し。外側のループが続きを見る
        self._resolving_reactions = True
        try:
            for _ in range(ULTIMATE_ROUND_LIMIT):
                if self.all_waves_cleared():
                    # 戦闘終了。積まれていた追加攻撃は出ず、必殺技も撃たない
                    self._pending_follow_ups.clear()
                    return
                if allow_follow_ups and self._pending_follow_ups:
                    request = self._pending_follow_ups.pop(0)
                    self._execute_follow_up(*request)
                    continue
                # 候補は「生存 かつ 最大EPが正で満タン」だけ。ここが唯一の硬いルールで、
                # キットの方針も優先度も候補を絞らない（どちらも既定値を
                # 決めるためのヒューリスティックにすぎない）。
                candidates = ([c for c in self.party.members
                               if c.alive and c.max_energy > 0 and c.energy >= c.max_energy]
                              if allow_ultimates else [])
                if not candidates:
                    return
                policy = (getattr(self.party, "ultimate_order_policy", None)
                          or default_ultimate_order_policy)
                chosen = policy(candidates, self)
                if chosen is None:
                    return
                self._fire_ultimate(chosen)
            raise UltimateLoopError(
                f"必殺技の発動が {ULTIMATE_ROUND_LIMIT} 巡を超えた。"
                f"EPが即座に満タンへ戻る組み合わせで無限に撃ち続けている可能性がある")
        finally:
            self._resolving_reactions = False

    def resolve_ultimates(self):
        """
        味方ターンの主行動前の窓を解決する。

        反応処理は1種類だけで、この窓も他の窓と同じ規則で解く。積まれた追加攻撃を
        先入れ先出しで先に出し、無ければ必殺技を1つ撃つ、を繰り返す。したがって
        必殺技で積まれた追加攻撃は、その必殺技の直後・次の必殺技より前に出る。
        """
        self.resolve_reactions(allow_follow_ups=True, allow_ultimates=True)

    def _fire_ultimate(self, character):
        """必殺技を1つ発動する。候補の判定は反応解決側が済ませている。"""
        saved = self.begin_action(character, "ultimate")
        # EP消費 → 必殺技の処理 → 必殺技自体による回復 → キャラ固有の追加回復、の順で処理する。
        # EPは処理の前に消費する。必殺技のとどめで得た撃破EPは処理の途中で入るので、
        # 後から0にすると消えてしまう。
        consumed_energy = character.energy
        character.energy = 0.0
        self.notify_ally_action(character, "ultimate")
        # 「必殺技を発動する時」の効果。EP消費の後・ダメージ計算より前に入るので、
        # ここで回復したEPは消えず、付いたバフはトリガーになった必殺技自体のダメージにも乗る。
        # 「必殺技を発動した後」の効果は on_after_ultimate に書く。
        fire_hooks(character, "on_before_ultimate", self, consumed_energy=consumed_energy)
        # 「任意の味方が必殺技を発動する時」の効果（セイバーの天賦など）。
        # 発動者自身も含めて全員に通知する。「発動した後」は on_ally_ultimate。
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_ally_before_ultimate", self, caster=character,
                           consumed_energy=consumed_energy)
        kit_func = character.kit.get("ultimate")
        if kit_func is not None:
            targets, damages = kit_func(character, self)
        else:
            targets, damages = default_resolve(character, "ultimate", self)

        gain_energy(character, "ultimate", self)

        fire_hooks(character, "on_after_ultimate", self)

        # 味方の必殺技の発動後に効果を通知する（トリビーの追加攻撃など）。
        for ally in self.allies:
            if ally.alive:
                fire_hooks(ally, "on_ally_ultimate", self, caster=character)

        self.record_action(character, "ultimate", targets, damages, saved)

    # ---- 攻撃の通知 ----

    def all_units(self) -> list:
        return self.allies + list(self.enemies)

    def notify_ally_action(self, actor_unit, action: str):
        """味方の行動を、その効果が解決される前に通知する。"""
        for member in self.allies:
            if member.alive:
                fire_hooks(member, "on_ally_action", self, actor_unit=actor_unit, action=action)

    def notify_energy_recovered(self, character, amount: float):
        """上限と回復効率を適用した後、実際に増えたEPを味方へ通知する。"""
        for member in self.party.members:
            if member.alive:
                fire_hooks(member, "on_ally_energy_recovered", self, ally=character, amount=amount)

    def notify_before_attack(self, attacker, action: str):
        """攻撃の参照ステータスを読む前に、攻撃行動1回につき一度だけ呼ぶ。"""
        active = self._active_action
        if active is not None:
            if active.attack_started:
                return
            active.attack_started = True
        for member in self.allies:
            if member.alive:
                fire_hooks(member, "on_ally_before_attack", self, attacker=attacker, action=action)

    def _notify_attack_from_hit(self, attacker, types):
        active = self._active_action
        if (active is not None and not active.attack_started and attacker is active.actor
                and not dmg.MAIN_TYPES.isdisjoint(types or ())):
            self.notify_before_attack(attacker, active.action)

    def notify_attack(self, attacker, action: str, targets, damages, types=None):
        """
        「行動による攻撃」が行われたことを味方全員に通知する。

        通知するのは行動単位（通常攻撃・スキル・必殺技・追加攻撃）だけ。
        付加ダメージや確定ダメージは行動ではないので通知しない。
        これらを通知に含めると、付加ダメージが再び攻撃として扱われて連鎖してしまう。
        """
        hit = [t for t in (targets or []) if isinstance(t, Enemy)]
        if not hit:
            return
        result = AttackResult(attacker=attacker, action=action,
                              targets=hit, damages=list(damages or []),
                              types=self.action_damage_types(attacker, action)
                              if types is None else frozenset(types))
        for member in self.allies:
            if member.alive:
                fire_hooks(member, "on_ally_attack", self, attack=result)

    def follow_up_attack(self, character, func, action: str = "follow_up",
                         energy_gain: float = 0.0, *, notify_ally_action: bool = True,
                         can_execute=None):
        """
        追加攻撃（追撃）を予約する。行動値を消費せず、バフの持続ターンも減らさない。

        **予約は列に並べるだけで、戦闘の状態を何も変えない。** 追加攻撃の結果
        （ダメージ・EP・バフ・行動順の操作など）は、すべて反応処理で実行された時に
        起きる。実行時の順序はエンジンが決める（`_execute_follow_up`）:
          1. on_ally_action（notify_ally_action=False の場合は省略）
          2. func(character, ctx) -> (targets, damages)  攻撃そのもの
          3. energy_gain                                 行動EP（回復効率が掛かる）
          4. 攻撃の記録と通知（on_ally_attack）
          5. on_after_follow_up フック                   「追加攻撃の後に〜」の効果はここに書く
        キットは予約の前後に、追加攻撃の結果にあたる処理を書かないこと。

        energy_gain: 追加攻撃によるEP回復量。行動によるEP回復なので回復効率が掛かる。
        can_execute: (character, ctx) -> bool。実行直前の条件を満たさなければ行動を取り消す。
        """
        if character is None or not character.alive:
            return None
        self._pending_follow_ups.append(
            (character, func, action, energy_gain, notify_ally_action, can_execute))
        return None

    def _execute_follow_up(self, character, func, action, energy_gain, notify_ally_action=True,
                           can_execute=None):
        """反応位相で、キューから取り出した追加攻撃を1件実行する。"""
        if character is None or not character.alive:
            return None
        if can_execute is not None and not can_execute(character, self):
            return None
        saved = self.begin_action(character, action)
        if notify_ally_action:
            self.notify_ally_action(character, action)
        targets, damages = func(character, self)
        if energy_gain:
            add_energy_flat(character, energy_gain, apply_efficiency=True, ctx=self)
        self.record_action(character, action, targets, damages, saved)
        fire_hooks(character, "on_after_follow_up", self, action=action)
        return AttackResult(attacker=character, action=action,
                            targets=list(targets or []), damages=list(damages or []))

    # ---- 行動単位の記録 ----

    def begin_action(self, actor=None, action=None):
        """
        行動の開始。ログ上の席をこの時点で確保し、入れ子（必殺技の中の追加攻撃など）
        に備えて前の蓄積を退避する。

        席の確保をここで行うのが要点。record_action で append すると、その行動中に
        出た行（追撃・弱点撃破）が全て親より前に並んでしまう。
        戻り値は record_action にそのまま渡す（中身は触らないこと）。
        """
        if self._depth == 0:
            self._timing_serial += 1     # 行動1つ＝1つのタイミング（入れ子は外側と同じ）
        scope = (self._extra_damage, self.reserve_row(), self._depth,
                 self._action_detail, self.party.shared_sp, self._active_action)
        self._extra_damage = []
        self._action_detail = new_action_detail()
        self._active_action = _ActionState(actor, action) if actor is not None else None
        self._depth += 1
        return scope

    def record_action(self, actor, action: str, targets, damages, scope,
                      *, notify_attack: bool = True):
        """
        行動の結果を記録する。begin_action と対で使う。

        begin_action が確保した席を埋め、攻撃として通知し、その行動中に発生した
        付加・確定ダメージをログ行へ書き戻す。通常ターン・必殺技・追加攻撃で共通の手順。
        戻り値はログ行（後から書き換えたい場合に使う）。
        """
        saved, row, depth, saved_detail, sp_before, previous_action = scope
        self._depth = depth
        self._fill_log(row, actor, action, targets, damages)
        if self._active_action is not None:
            row["action_label"] = self._active_action.label
        if notify_attack:
            self.notify_attack(actor, action, targets, damages)
        self.finish_action(row, saved, saved_detail, sp_before)
        self._active_action = previous_action
        return row

    def label_action(self, label: str):
        """現在の行動に表示名を付ける。行動キーとフックの判定には影響しない。"""
        if self._active_action is not None:
            self._active_action.label = label

    def finish_action(self, row, saved, saved_detail=None, sp_before=None):
        """
        行動の終了。蓄積した付加・確定ダメージと行動の集計をログ行に書き戻し、
        退避した分を復元する。同じ対象・同じ種別はまとめる。

        入れ子の行動（必殺技の中の追撃）は、自分のぶんだけを自分の行に書いて
        親の集計を汚さない。そのために begin_action で退避した器をここで戻す。
        """
        if row is not None and self._extra_damage:
            merged = {}
            for name, kind, amount in self._extra_damage:
                merged[(name, kind)] = merged.get((name, kind), 0.0) + amount
            row["extra_damage"] = ",".join(
                f"{name}:{round(total, 1)}({kind})" for (name, kind), total in merged.items()
            )
        if row is not None:
            sp_delta = (self.party.shared_sp - sp_before) if sp_before is not None else ""
            row.update(format_action_detail(self._action_detail, sp_delta))
        self._extra_damage = saved
        if saved_detail is not None:
            self._action_detail = saved_detail

    # ---- ログ ----

    def record_extra_turn(self, actor: Character):
        """現在のターン内に、表示用の追加ターンを1行記録する。"""
        self.reserve_row(actor=actor.name, action="extra_turn", turn_kind="extra_turn",
                         depth=0, energy_after=round(actor.energy, 1), sp_delta=0)

    def _fill_log(self, row, actor, action, targets, damages):
        """begin_action が確保した席に、行動の結果を書き込む。"""
        row.update({
            "actor": actor.name,
            "action": action,
            "target": ",".join(t.name for t in targets) if targets else "",
            "buffs_received": format_buffs(actor),
            "damage": ",".join(str(d) for d in damages) if damages else "",
            "sp_after": self.party.shared_sp,
            "energy_after": round(actor.energy, 1) if hasattr(actor, "energy") else "",
        })
        # 席を取った時点（begin_action）ではなく、行動が終わった時点の状態に取り直す。
        # buffs_received と同じ時点に揃えないと、同じ行の中で参照時刻が食い違う。
        #
        # snapshot_state（ally_hp / enemy_state）もここに含める。含めないと、
        # 行動そのものがHPを動かす場合に支払い前・回復前の値が残る
        # （Mortenax Blade の戦闘スキルはHPを支払い、フォフォの必殺技は回復する）。
        # 指標層の ally_min_hp_ratio がこの列を読むので、取りこぼすと
        # 最低HPを実際より高く見積もる。
        row.update(self.snapshot_buffs())
        row.update(self.snapshot_state())
        row.update(self.snapshot_actor_stats(actor))
        return row
