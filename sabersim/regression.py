"""
リファクタ前後で挙動が変わっていないことを確認するための基準。

行動列・ダメージ・最終状態をまとめて指紋にする。
構造を変えるだけの修正なら、この指紋は一致しなければならない。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.engine import Party, Enemy, run_simulation
from core.stats import EnemyStats
from core.rng import SimSettings, CRIT_EXPECTED, CRIT_RANDOM
from characters import (saber, tribbie, huohuo, mortenax_blade, placeholder_ally, gilgamesh,
                        robin_summeretto, trailblazer_remembrance)
from gear import (HAWK_4PC, SALSOTTO, SPRIGHTLY_VONWACQ, ATK_CRIT, HP_CRIT,
                  dance_dance_dance, quid_pro_quo,
                  resolution_shines_as_pearls_of_sweat)


def build_party():
    s = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT, use_technique=True)
    t = tribbie(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT,
                light_cone=dance_dance_dance(5))
    f = huohuo(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT,
             light_cone=quid_pro_quo(5))
    return Party(members=[t, s, f], shared_sp=3)


def build_enemies(hp=400000, waves=1, weaknesses=("wind", "quantum"), flat_damage=400):
    # flat_damage の既定値 400 は変えないこと。既存ケースの指紋がそのまま動く。
    # 耐久を見るケースだけが、この値を上げた敵を使う。
    def wave(n):
        return [Enemy(name=f"W{n}E{i}", spd=90, hp=hp, max_hp=hp, flat_damage=flat_damage,
                      stats=EnemyStats(level=80, max_toughness=300,
                                       weaknesses=weaknesses))
                for i in (1, 2, 3)]
    return [wave(n) for n in range(1, waves + 1)] if waves > 1 else wave(1)


def build_party_with_blade():
    """
    刃を加えた4人編成。刃のキットは味方に強く依存するので、他の3人と組ませて
    以下の経路を通す。
      - on_ally_attack  : 結界中に味方が攻撃するたびの修羅の炎付与とチャージ
      - on_damaged      : 被弾時のチャージ（敵の flat_damage が起点）
      - HP消費と回復     : 戦闘スキルの最大HP10%消費と、フォフォの回復の噛み合い
      - modify_damage_types : E2の「味方の必殺技を追加攻撃と見なす」
    回復役の隣に置きたいので、刃はフォフォの隣（末尾）に配置する。
    """
    t = tribbie(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT,
                light_cone=dance_dance_dance(5))
    s = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT, use_technique=True)
    h = huohuo(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT,
               light_cone=quid_pro_quo(5))
    b = mortenax_blade(relics=HAWK_4PC, ornament=SALSOTTO, substats=HP_CRIT)
    return Party(members=[t, s, h, b], shared_sp=3)


def build_party_with_blade_resolution():
    """
    刃に「決意は汗のように輝く」を持たせた編成。デバフの付着判定を通す。
    重畳1（基礎確率60%）にしてあるのは、成功と失敗の両方を経路に含めるため。
    重畳5だと確率100%で必ず成功し、外れた側が一度も通らない。
    """
    party = build_party_with_blade()
    blade = mortenax_blade(relics=HAWK_4PC, ornament=SALSOTTO, substats=HP_CRIT,
                           light_cone=resolution_shines_as_pearls_of_sweat(1))
    party.members[-1] = blade
    return party


def build_party_dying_ally():
    """
    被弾で必ず倒れる味方だけの編成。**倒れた味方が必殺技を撃たないこと**を回帰に固定する。

    max_energy を10にしてあるので、初期EP充填(50%)の5に被弾EPの5が乗って
    ちょうど満タンになる。同じ一撃でHPも尽きるので、
    `check_ultimate` の alive ガードが外れると「倒れた味方の ultimate 行」が現れる。

    かつては `_take_enemy_turn` の呼び出し口だけが `target.alive` を見ていたが、
    EP変化からの必殺技判定を入れた時点でそこを迂回するようになり、
    実際に倒れたキャラが撃つ状態になっていた。
    """
    victim = placeholder_ally("Victim", spd=1, max_energy=10)
    victim.hp = 1.0
    return Party(members=[victim], shared_sp=3)


def build_party_with_placeholder():
    """キットを持たない味方を含む編成。default_resolve の経路を通すために使う。"""
    s = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT, use_technique=True)
    return Party(members=[s, placeholder_ally("Ally_1", spd=110),
                          placeholder_ally("Ally_2", spd=100)], shared_sp=3)


def build_party_with_gilgamesh():
    """基本編成のフォフォをギルガメッシュに替え、セイバーとの連携を通す。"""
    party = build_party()
    party.members[-1] = gilgamesh(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT)
    return party


def build_party_with_robin():
    """基本編成にロビンを加え、フライトの行動とカウントダウンを通す。"""
    party = build_party()
    party.members.append(robin_summeretto())
    return party


def build_party_with_trailblazer_remembrance():
    """基本編成に開拓者・記憶を加え、ミュリオンの応援と連携攻撃を通す。"""
    party = build_party()
    party.members.append(trailblazer_remembrance())
    return party


CASES = {
    "基本": dict(hp=400000, waves=1, max_time=400, crit=CRIT_EXPECTED),
    "会心乱数": dict(hp=400000, waves=1, max_time=400, crit=CRIT_RANDOM),
    "複数ウェーブ": dict(hp=120000, waves=3, max_time=900, crit=CRIT_EXPECTED),
    "撃破可能": dict(hp=60000, waves=1, max_time=900, crit=CRIT_EXPECTED),
    "長期戦": dict(hp=9999999, waves=1, max_time=900, crit=CRIT_EXPECTED),
    "仮の味方入り": dict(hp=400000, waves=1, max_time=400, crit=CRIT_EXPECTED,
                    party=build_party_with_placeholder),
    "刃入り": dict(hp=400000, waves=1, max_time=400, crit=CRIT_EXPECTED,
                party=build_party_with_blade,
                weaknesses=("wind", "quantum", "fire")),
    # 短期決戦だと結界が張られたまま決着してしまうので、カウントダウンが
    # 一巡して _exit_fury が走るところまで伸ばした長期戦も見ておく。
    "刃・長期戦": dict(hp=9999999, waves=1, max_time=900, crit=CRIT_EXPECTED,
                   party=build_party_with_blade,
                   weaknesses=("wind", "quantum", "fire")),
    # 「決意は汗のように輝く」の付着判定と、防御ダウンがダメージに乗る経路。
    "刃・決意": dict(hp=400000, waves=1, max_time=400, crit=CRIT_EXPECTED,
                 party=build_party_with_blade_resolution,
                 weaknesses=("wind", "quantum", "fire")),
    # 耐久が挙動に影響する唯一のケース。他のケースは flat_damage=400 で味方がほぼ削られず、
    # 被ダメージ軽減・治癒量・最大HP・ヘイトのどれを変えてもログが動かない。
    # 削られたまま勝ち切る水準（刃が最低14%まで落ち、回復が4回走る）にして、
    # これらの経路を回帰の対象に入れる。
    # これ以上上げると全滅・タイムアウトに倒れ、下げると無傷に戻る。窓は狭い。
    # 敵のダメージ計算式が未実装（固定値）なので、防御力だけはここでも効かない。
    # 倒れた味方が必殺技を撃たないこと（反応解決の alive ガード）。
    # 他のどのケースも味方が倒れないので、この経路はここだけが通す。
    "倒れた味方": dict(hp=400000, waves=1, max_time=200, crit=CRIT_EXPECTED,
                  party=build_party_dying_ally, flat_damage=99999),
    "耐久": dict(hp=1200000, waves=1, max_time=600, crit=CRIT_EXPECTED,
               party=build_party_with_blade, flat_damage=800,
               weaknesses=("wind", "quantum", "fire")),
    "ギル入り": dict(hp=400000, waves=1, max_time=400, crit=CRIT_EXPECTED,
                   party=build_party_with_gilgamesh),
    "ギル・長期戦": dict(hp=9999999, waves=1, max_time=900, crit=CRIT_EXPECTED,
                     party=build_party_with_gilgamesh),
    "ロビン入り": dict(hp=1500000, waves=1, max_time=900, crit=CRIT_EXPECTED,
                   party=build_party_with_robin),
    "開拓者・記憶入り": dict(hp=1500000, waves=1, max_time=900, crit=CRIT_EXPECTED,
                      party=build_party_with_trailblazer_remembrance,
                      weaknesses=("wind", "quantum", "ice")),
}


def fingerprint(case: dict) -> tuple:
    party = case.get("party", build_party)()
    result = run_simulation(
        party, build_enemies(case["hp"], case["waves"],
                             case.get("weaknesses", ("wind", "quantum")),
                             case.get("flat_damage", 400)),
        max_time=case["max_time"],
        settings=SimSettings(crit_mode=case["crit"]),
    )
    rows = tuple(
        (r["elapsed_av"], r["actor"], r["action"], r["target"],
         str(r["damage"]), str(r.get("extra_damage", "")),
         r["sp_after"], str(r["energy_after"]))
        for r in result.rows
    )
    return (result.outcome, result.elapsed_av, result.waves_cleared, rows)


def snapshot() -> dict:
    return {name: fingerprint(case) for name, case in CASES.items()}


if __name__ == "__main__":
    import pickle
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/baseline.pkl"
    mode = sys.argv[2] if len(sys.argv) > 2 else "save"
    current = snapshot()

    if mode == "save":
        with open(path, "wb") as f:
            pickle.dump(current, f)
        for name, fp in current.items():
            print(f"  {name:<12} {fp[0]:<8} AV={fp[1]:<7} 行数={len(fp[3])}")
        print(f"基準を保存しました -> {path}")
    else:
        with open(path, "rb") as f:
            base = pickle.load(f)
        ok = True
        for name in CASES:
            if name not in base:
                print(f"  {name:<12} 新規（基準に無いので比較しない）")
                continue
            same = base[name] == current[name]
            ok = ok and same
            print(f"  {name:<12} {'一致' if same else '不一致'}")
            if not same:
                for i, (b, c) in enumerate(zip(base[name][3], current[name][3])):
                    if b != c:
                        print(f"    最初の差分 行{i}:")
                        print(f"      前: {b}")
                        print(f"      後: {c}")
                        break
        for name in base:
            if name not in CASES:
                print(f"  {name:<12} 基準にあるがケースが消えている")
        print("すべて一致" if ok else "差分あり")
