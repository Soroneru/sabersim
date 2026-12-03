# 開発ガイド

## 開発環境とテスト

リポジトリ直下で Python 3.12 以上を使い、PowerShell で実行します。

```powershell
.\setup.bat
.\.venv\Scripts\python.exe -m pip install -r app/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q app/tests
Push-Location sabersim
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -X utf8 check_architecture.py
Pop-Location
```

装備・Enka の一部テストには公開用ソースに含まれない取り込みデータが必要です。対象ファイルがない場合は理由を表示してスキップします。HoYoWiki の公式原文を使う日本語名の照合テストも、原文がない場合はスキップします。`regression.py` で変更前後を比較する場合は、変更前に `python regression.py baseline.pkl save` で基準を作り、変更後に `python regression.py baseline.pkl compare` を実行します。どちらも `sabersim/` で実行します。

## GUI の開発と再ビルド

GUI の変更には Node.js が必要です。別のターミナルで `run.bat` を起動しておくと、開発サーバーから API を呼べます。

```powershell
Set-Location web
npm ci
npm test
npm run dev      # http://localhost:5173。/api は 8765 番ポートへ転送
npm run build    # web/dist を更新
```

## フォルダ構成

| パス | 内容 |
|---|---|
| `sabersim/` | 戦闘エンジン、キャラクター・装備の実装、探索、エンジンのテスト |
| `app/hsrgui/` | 戦闘エンジンと GUI をつなぐブリッジ、FastAPI サーバー、UID の取り込み |
| `app/tests/` | ブリッジ・探索・サーバー・取り込みのテスト |
| `app/tests/fixtures/` | 個人情報を伏せたテスト用 API 応答と参照データの抜粋 |
| `web/` | React・TypeScript・Vite による GUI。ビルド済みのファイルは `web/dist/` |
| `docs/` | 要件、設計、タスク、M1・M2 の達成状況 |
| `docs/images/` | README 用スクリーンショットの置き場所 |
| `user_data/` | ワークスペース、探索結果、取り込みデータなどの実行時の保存先。UID を含むため Git の対象外 |

フィクスチャを再作成する場合は、`app/` から `..\.venv\Scripts\python.exe -m hsrgui.capture_fixtures <UID>` を実行します。生の応答は `user_data/fixtures/` に保存されます。
