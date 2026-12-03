# コンテンツ仕様

このディレクトリは、キャラクター・光円錐・遺物・オーナメントの個別仕様を置く。
**各ファイルが原作仕様とシミュレータで再現する範囲の正本であり、コードは実装である。**
食い違いを見つけたときはコードの現状を仕様として追認せず、「実装差分」に記録する。

共通の実装規約は `docs/ARCHITECTURE.md`、編成非依存の理論は
`docs/COMBAT_THEORY.md`、特定編成での実測は `docs/MODEL.md` が扱う。

## 記載単位

- キャラクター、光円錐、遺物セット、オーナメントごとに1ファイルとする。
- ファイル名は実装IDに近い英小文字の `snake_case` とする。
- 表示名・実装対象・原作照合状況はファイル内に書く。
- バフとデバフは `SPEC_TEMPLATE.md` の状態表を使う。
- 数値をこの索引へ再掲しない。数値の正本を複数作らないためである。

## キャラクター

| 実装ID | 仕様書 |
|---|---|
| `saber` | `characters/saber.md` |
| `huohuo` | `characters/huohuo.md` |
| `tribbie` | `characters/tribbie.md` |
| `mortenax_blade` | `characters/mortenax_blade.md` |
| `gilgamesh` | `characters/gilgamesh.md` |
| `robin_summeretto` | `characters/robin_summeretto.md` |
| `trailblazer_remembrance` | `characters/trailblazer_remembrance.md` |

## 光円錐

| 実装ID | 仕様書 |
|---|---|
| `UNREWARDED_CORONATION` | `light_cones/unrewarded_coronation.md` |
| `dance_dance_dance` | `light_cones/dance_dance_dance.md` |
| `quid_pro_quo` | `light_cones/quid_pro_quo.md` |
| `resolution_shines_as_pearls_of_sweat` | `light_cones/resolution.md` |

`NO_LIGHT_CONE` は装備なしを表す番兵値であり、コンテンツ仕様書を持たない。

## トンネル遺物

| 実装ID | 仕様書 |
|---|---|
| `HAWK_4PC` | `relics/hawk.md` |
| `SCHOLAR_4PC` | `relics/scholar.md` |
| `CAPTAIN_4PC` | `relics/captain.md` |
| `ARTISAN_4PC` | `relics/artisan.md` |

## 次元界オーナメント

| 実装ID | 仕様書 |
|---|---|
| `SALSOTTO` | `ornaments/salsotto.md` |
| `VONWACQ_ART` | `ornaments/vonwacq_art.md` |
| `GLAMOTH` | `ornaments/glamoth.md` |
| `SPRIGHTLY_VONWACQ` | `ornaments/sprightly_vonwacq.md` |
| `LUSHAKA` | `ornaments/lushaka.md` |
| `SPACE_LIFE_INSTITUTE` | `ornaments/space_life_institute.md` |

