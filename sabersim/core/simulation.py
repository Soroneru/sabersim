"""
戦闘ループ。

行動値（AP）を進め、行動する順番を決め、ウェーブと勝敗を判定する。
「何をするか」はキットと行動方針が決めるので、ここでは扱わない。
"""

import csv
import os

from core.context import (BattleContext, choose_player_target, default_resolve,
                          forced_player_target)
from core.decisions import ENEMY_TARGET
from core.energy import gain_energy
from core.entities import (AP_THRESHOLD, Character, Countdown, Enemy, Memosprite,
                           LOG_DETAIL_FIELDS, Party, current_spd, fire_hooks,
                           format_ally_hp, tick_buffs,
                           TurnKind, TurnPhase)
from core.policies import default_action_policy
from core.rng import STREAM_ENEMY, SimSettings
from core.stats import damage_taken_multiplier, effective_stats, enemy_modifiers
from dataclasses import dataclass


# ============================================================
# 戦闘ループ
# ============================================================

# 既存の列。最適化以前に「何が起きたか」を追うための最小限。
LOG_BASE_FIELDS = ["elapsed_av", "turn_id", "turn_kind", "turn_owner", "turn_phase",
                   "depth", "actor", "action", "action_label", "target",
                   "buffs_received", "damage", "extra_damage", "sp_after", "energy_after"]

# 詳細列（LOG_DETAIL_FIELDS）は場全体のバフと行動者の実効ステータス。
# 名前の定義は entities.py にある（席を用意する reserve_row と共有するため）。
LOG_FIELDS = LOG_BASE_FIELDS + list(LOG_DETAIL_FIELDS)


@dataclass
class BattleResult:
    """
    戦闘の結果。

    outcome:
      "victory" 全ウェーブを撃破した
      "defeat"  味方が全滅した
      "timeout" max_time に達しても決着がつかなかった

    elapsed_av は決着時点の経過行動値。評価指標「撃破に必要な行動値」は
    outcome == "victory" のときの elapsed_av を見ればよい。
    timeout や defeat の場合は撃破できていないので、比較対象にはならない。

    enemy_hp_total / enemy_hp_removed は「どれだけ勝利に近づいたか」を測る。
    倒し切れなかった戦闘どうしを比べる唯一の材料で、ログからは復元できない
    （enemy_state は残HPしか出さず敵の最大HPを持たない。倒し終えたウェーブは
    snapshot_state の対象から外れる）。指標層がここを直接読む。
    """
    rows: list
    outcome: str
    elapsed_av: float
    waves_cleared: int
    total_waves: int
    enemy_hp_total: float = 0.0
    enemy_hp_removed: float = 0.0

    @property
    def cleared(self) -> bool:
        return self.outcome == "victory"

    def __len__(self):
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)


def normalize_waves(enemies) -> list:
    """
    敵の指定を必ず「ウェーブのリスト」に揃える。
      [Enemy, Enemy]              -> 1ウェーブ扱い
      [[Enemy, Enemy], [Enemy]]   -> そのまま2ウェーブ
    """
    if not enemies:
        return []
    if isinstance(enemies[0], (list, tuple)):
        return [list(w) for w in enemies]
    return [list(enemies)]


def run_simulation(party: Party, enemies: list, max_time: float,
                   csv_path: str | None = None, safety_limit: int = 100000,
                   settings: SimSettings | None = None,
                   initial_energy_ratio: float = 0.5) -> BattleResult:
    """
    アクションポイント(AP)方式で戦闘を進める。

      1. 各ユニットが閾値に到達するまでの残り時間 (AP_THRESHOLD - AP)/速度 を求め、
         その最小値 dt だけ時間を進める
      2. 全員のAPを 速度×dt だけ増やす
      3. 閾値に達したユニットが行動し、超過分を繰り越して AP -= AP_THRESHOLD

    速度が途中で変わってもAPはそのまま残るので、残り時間だけが自然に変化する（HSR仕様）。

    enemies: Enemy のリスト（1ウェーブ）か、そのリストのリスト（複数ウェーブ）。
      ウェーブを全て倒し切ると勝利。倒し切る前に味方が全滅すると敗北。
    max_time: 経過行動値の上限。これを超える行動は実行しない。
    csv_path: 指定するとCSVに書き出す。
    settings: 会心の扱いと乱数のシード（core/rng.py）。省略時は既定の設定を使う。
    initial_energy_ratio: 戦闘開始時に全味方を最大EPのこの割合まで充填する（既定0.5）。
      on_battle_start より前に適用するので、そこで走るキャラ固有のEP調整
      （セイバーの湖の祝福の60%判定など）が上書きできる。既にそれ以上のEPを
      持つキャラは下げない。0にすると充填しない。
    戻り値: BattleResult（決着の種類、経過行動値、行動ログ）
    """
    waves = normalize_waves(enemies)
    current = list(waves[0]) if waves else []
    wave_index = 0

    # 削ったHPの基準。基準を max_hp ではなく開始時の hp に取っているのは、
    # 初期状態で傷ついた敵を置いたときに、与えていないダメージを数えないため。
    # Enemy は全ウェーブぶんが戦闘の最初から最後まで残るので、決着後に
    # そのまま引き算できる（倒し終えたウェーブは hp=0、未着手は無傷）。
    all_enemies = [e for wave in waves for e in wave]
    enemy_hp_total = sum(e.hp for e in all_enemies)

    for unit in list(party.members) + current:
        unit.action_point = 0.0

    rows = []
    ctx = BattleContext(party, current, rows, settings=settings)
    ctx.set_waves(waves, 0)
    elapsed = 0.0
    outcome = "timeout"

    ctx.begin_turn(TurnKind.SYSTEM, "battle_start")

    # 戦闘開始時の初期EP: 全味方を最大EPの initial_energy_ratio まで充填する。
    # 直接代入する（gain ではないので回復効率を掛けず、on_energy_changed も発火しない）。
    # この時点ではまだ on_battle_start が走っておらず、EP変化を条件にする効果
    # （セイバーの即行動など）は誰も武装していないため、通知は不要。
    # on_battle_start より前に置くので、そこで走るキャラ固有のEP調整が上書きできる。
    for c in party.members:
        floor = c.max_energy * initial_energy_ratio
        if c.energy < floor:
            c.energy = floor

    # 戦闘開始フック（セイバーの炉心共鳴+1など）。
    # 秘技は use_technique が立っているキャラだけ、状態の初期化が済んだ後に発動する。
    for c in party.members:
        fire_hooks(c, "on_battle_start", ctx)
    for c in party.members:
        if c.use_technique:
            fire_hooks(c, "on_technique", ctx)
    
    ctx.battle_started = True
    
    # 開始時点で満タンの味方は、システムターンの反応位相で発動する。
    _run_reaction_phase(ctx)
    ctx.end_turn()

    for _ in range(safety_limit):
        # ---- 決着とウェーブ進行の判定（ターンの切れ目で行う）----
        if not any(c.alive for c in party.members):
            outcome = "defeat"
            break

        if ctx.current_wave_cleared():
            # waves_cleared は「倒し切ったウェーブ数」。勝利時も1つ進める
            # （ctx.wave_index は「現在のウェーブ番号」で意味が違う）。
            wave_index += 1
            if not ctx.has_next_wave():
                outcome = "victory"
                break
            ctx.wave_index += 1
            _start_wave(ctx, ctx.waves[ctx.wave_index], ctx.wave_index, elapsed)

        actor, elapsed = pick_actor(ctx, party, elapsed, max_time)
        if actor is None:
            break
        perform_turn(actor, party, ctx, elapsed)

    if csv_path is not None:
        directory = os.path.dirname(csv_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=LOG_FIELDS, restval="")
            writer.writeheader()
            writer.writerows(rows)

    return BattleResult(
        rows=rows,
        outcome=outcome,
        elapsed_av=round(elapsed, 1),
        waves_cleared=wave_index,
        total_waves=len(waves),
        enemy_hp_total=enemy_hp_total,
        enemy_hp_removed=enemy_hp_total - sum(e.hp for e in all_enemies),
    )


def pick_actor(ctx: BattleContext, party: Party, elapsed: float, max_time: float):
    """
    主ループの1周のうち「誰が次に動くか」を決めるところ。

    行動値を進め、閾値に達したユニットのうち最もAPが大きいものを返す。
    次の行動が max_time を超えるなら (None, elapsed) を返す。

    **この関数と `perform_turn` は主ループの写経を防ぐために切り出してある。**
    0行動値の閉包（`analysis/closure.py`）も同じものを呼ぶ。別々に書くと、
    行動値の加算・`current_time` の更新・カウントダウンの扱いのどれかがずれ、
    閉包の中でだけ違う結果が出る。
    """
    candidates = ([c for c in ctx.allies if c.alive and c.takes_turns]
                  + [e for e in ctx.enemies if e.alive]
                  + [c for c in ctx.countdowns if c.alive])
    if not candidates:
        return None, elapsed

    def time_to_act(u):
        spd = current_spd(u)
        if spd <= 0:
            return float("inf")
        return max(0.0, (AP_THRESHOLD - u.action_point) / spd)

    dt = min(time_to_act(u) for u in candidates)
    if elapsed + dt > max_time:
        return None, elapsed

    before = {id(u): u.action_point for u in candidates}
    for u in candidates:
        u.action_point += current_spd(u) * dt
    elapsed += dt

    # 時間の経過で閾値に達した者は、まとめて1つのタイミングとして記録する
    crossed = [u for u in candidates
               if before[id(u)] < AP_THRESHOLD - 1e-9 <= u.action_point]
    if crossed:
        ctx._timing_serial += 1
        for u in crossed:
            ctx.mark_ready(u, before[id(u)])

    # 行動可能な者の順番（実機確認、BattleContext.mark_ready）:
    #   後から行動可能になった方 → 到達前の残り行動値が小さい方 → 編成の左（味方→敵→カウントダウン）
    ready = [(i, u) for i, u in enumerate(candidates)
             if u.action_point >= AP_THRESHOLD - 1e-9]

    def priority(item):
        index, unit = item
        serial, remaining = unit.ready_mark or (-1, 0.0)
        return (-serial, remaining, index)

    actor = min(ready, key=priority)[1]
    actor.action_point -= AP_THRESHOLD
    actor.ready_mark = None

    ctx.current_time = elapsed
    return actor, elapsed


def _run_reaction_phase(ctx: BattleContext):
    """現在のターンを反応位相へ進め、追加攻撃と必殺技を解決する。"""
    ctx.set_turn_phase(TurnPhase.REACTION)
    ctx.resolve_reactions()


def perform_turn(actor, party: Party, ctx: BattleContext, elapsed: float):
    """主ループの1周のうち「選ばれたユニットが動く」ところ。"""
    # カウントダウンはユニットではないので、バフの継続には関与しない
    if isinstance(actor, Countdown):
        ctx.begin_turn(TurnKind.COUNTDOWN, actor)
        ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
        _expire_countdown(actor, ctx, elapsed)
        _run_reaction_phase(ctx)
        ctx.end_turn()
        return

    kind = TurnKind.ENEMY if isinstance(actor, Enemy) else TurnKind.ALLY
    ctx.begin_turn(kind, actor)
    ctx.set_turn_phase(TurnPhase.START_BUFF_TICK)
    tick_buffs(actor, "turn_start", ctx.all_units(), skip_fresh=True)

    if isinstance(actor, Enemy):
        _take_enemy_turn(actor, ctx, elapsed)
    else:
        _take_character_turn(actor, party, ctx, elapsed)

    ctx.set_turn_phase(TurnPhase.END_BUFF_TICK)
    tick_buffs(actor, "turn_end", ctx.all_units(), skip_fresh=True)
    if isinstance(actor, Enemy) and actor.broken:
        ctx.restore_toughness(actor)
    ctx.end_turn()


def _start_wave(ctx: BattleContext, wave: list, wave_index: int, elapsed: float):
    """
    次のウェーブの敵に入れ替える。

    敵リストは参照を保ったまま中身を入れ替える（キット側が ctx.enemies を
    保持していても壊れないようにするため）。
    味方のEP・SP・バフ・行動値は引き継ぎ、新しい敵は行動値0から始まる。
    """
    ctx.current_time = elapsed
    ctx.begin_turn(TurnKind.SYSTEM, f"wave_{wave_index + 1}")
    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    ctx.enemies[:] = list(wave)
    for e in ctx.enemies:
        e.action_point = 0.0

    ctx.reserve_row(
        elapsed_av=round(elapsed, 1),
        actor=f"Wave_{wave_index + 1}",
        action="wave_start",
        target=",".join(e.name for e in ctx.enemies),
    )

    for c in ctx.allies:
        fire_hooks(c, "on_wave_start", ctx)

    _run_reaction_phase(ctx)
    ctx.end_turn()


def _take_character_turn(actor: Character | Memosprite, party: Party, ctx: BattleContext, elapsed: float):
    # ターン開始の通知。行動そのものより前に発動する効果（光円錐のEP回復、
    # Huohuoの厄払いによる回復など）がここで走る。
    ctx.set_turn_phase(TurnPhase.START)
    fire_hooks(actor, "on_turn_start", ctx)
    for member in ctx.allies:
        if member.alive:
            fire_hooks(member, "on_ally_turn_start", ctx, ally=actor)
    if not actor.alive or not actor.takes_turns:
        _run_reaction_phase(ctx)
        return  # 通知の途中で戦闘不能や行動値凍結に入った場合は主行動を行わない

    ctx.set_turn_phase(TurnPhase.PRE_ACTION_ULTIMATE)
    ctx.resolve_ultimates()
    if not actor.alive or not actor.takes_turns:
        _run_reaction_phase(ctx)
        return

    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    if isinstance(actor, Memosprite):
        action = "memosprite_skill"
    else:
        policy = actor.kit.get("forced_action") or actor.action_policy or default_action_policy
        action = policy(actor, party, ctx)
    saved = ctx.begin_action(actor, action)
    ctx.notify_ally_action(actor, action)

    kit_func = actor.kit.get(action)
    if kit_func is not None:
        targets, damages = kit_func(actor, ctx)
    elif isinstance(actor, Memosprite):
        targets, damages = [], []
    else:
        targets, damages = default_resolve(actor, action, ctx)

    gain_energy(actor, action, ctx)

    ctx.record_action(actor, action, targets, damages, saved)

    _run_reaction_phase(ctx)


def _expire_countdown(countdown, ctx: BattleContext, elapsed: float):
    """カウントダウンの順番が回ってきた時の処理。効果を起こして行動バーから外す。"""
    ctx.reserve_row(elapsed_av=round(elapsed, 1),
                    actor=countdown.name, action="countdown_expire")
    ctx.remove_countdown(countdown)
    if countdown.on_expire is not None:
        countdown.on_expire(countdown, ctx)


def _take_enemy_turn(actor: Enemy, ctx: BattleContext, elapsed: float):
    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    # 既定の狙い（挑発 > ヘイト抽選）。抽選は探索するときも必ず引いておく。
    # 引かないと乱数の流れが変わり、台本を使い切った後の既定の狙いがずれる。
    target = choose_player_target(ctx.allies, ctx.rng(STREAM_ENEMY), attacker=actor)
    if target is not None and forced_player_target(actor) is None:
        target = ctx.choose_unit(ENEMY_TARGET, actor,
                                 [c for c in ctx.allies if c.alive], target)
    damage = 0.0

    # 被弾フックから追撃が出ることがあるので、先に席を取ってから殴る。
    # 後から append すると、その追撃の行がこの攻撃より前に並んでしまう。
    saved = ctx.begin_action()

    if target is not None:
        # 敵のダメージ計算式は未実装。今は Enemy.flat_damage の固定値を使う。
        # 0 のままなら味方は倒れないので、従来通りの挙動になる。
        # 被ダメージ軽減を適用する。敵のダメージ計算式は未実装なので固定値が元になる。
        # flat_damage は敵の基礎攻撃力での値とみなし、敵の攻撃力の増減
        # （フォフォの秘技の攻撃力ダウンなど）を同じ割合で掛ける。
        taken_mult = damage_taken_multiplier(target)
        atk_mult = max(0.0, 1.0 + enemy_modifiers(actor).atk_pct)
        damage = actor.flat_damage * atk_mult * taken_mult
        if damage > 0:
            ctx.deal_damage(target, damage, attacker=actor)
            fire_hooks(target, "on_damaged", ctx, attacker=actor, amount=damage)
        gain_energy(target, "hit_taken", ctx)  # 被弾によるEP。ログには出さない

    row = ctx.record_action(
        actor, "enemy_attack", [target] if target else [],
        [damage] if target else [], saved, notify_attack=False,
    )
    # 敵の攻撃は compute_damage を通らないので、被ダメージ倍率だけを内訳として残す。
    # 耐久ビルドの比較では、軽減がどれだけ効いたかがこの1つに集約される。
    if target is not None:
        row["dmg_coeffs"] = f"taken_mult={round(taken_mult, 4)}"
    row["ally_hp"] = format_ally_hp(ctx.allies)

    _run_reaction_phase(ctx)
