# AI エージェント向けの案内

ゲーム Rust の Twitch Drops だけを扱う、[DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner) の日本語の改変版です。
目的は、日本の人が安全に使えることです。作業に要ることは、このリポジトリだけでそろいます。

返事、説明書、コミットの文は日本語で書きます。コードの中の名前とコメントは英語です。

## 必ず守ること

- 視聴の通信の送り方、間隔、回数を変えない。Twitch の検知や制限を避ける工夫を足さない
- `cookies.jar` の中身を読まない、送らない、公開しない。`settings.json` と `logs` もコミットしない
- ログイン情報を平文で保存しない。暗号化できないときは、保存をやめる
- 停止のおそれの警告と、最初の確認画面 (`jp/consent.py`) の文は、持ち主の承認なしに変えない
- 実際のアカウントでのログインと確認は、持ち主が自分で行う
- コミットの文に「#番号」を書かない。元のリポジトリの Issue に参照が出て、元の作者の迷惑になる
- 元のリポジトリに、Issue、PR、コメントを書かない

次のことは、内容を見せて、持ち主の承認を得てから行います。承認は 1 回ごとです。

- push。push するのは `rust-jp` と `kick` だけで、`master` は変えない。`kick` は Kick と新しい画面を足した試験用で、`rust-jp` に取り込まない
- Releases の公開、差し替え、削除
- 自動ビルド (GitHub Actions) を使うこと
- 通信先や、ライセンスの違う部品を足すこと
- Issues への返事

## フォルダ

| 場所 | 中身 |
|---|---|
| `main.py` | 入口。`app` と `jp` の場所を Python に教えてから始める |
| `app` | 元のツールから引き継いだコード、画像、言語ファイル |
| `jp` | この版で足したコード |
| `tools` | exe 作り、部品の固定、取り込み状況、アイコン作り |
| `requirements` | 版とハッシュを固定した部品の一覧 |
| `docs`、`tests` | 説明書、テスト |

## コマンド

| すること | Windows | Linux、mac |
|---|---|---|
| 準備 | `setup_env.bat` | `./setup_env.sh` |
| テスト用の部品 | `env\Scripts\python -m pip install --require-hashes -r requirements\dev.lock.txt` | `env/bin/python -m pip install --require-hashes -r requirements/dev.lock.txt` |
| テスト | `env\Scripts\python -m pytest tests -q` | `env/bin/python -m pytest tests -q` |
| 起動 (持ち主だけ) | `run_dev.bat` | `./run_dev.sh` |
| 配るファイルを作る | `tools\pack.bat` | `tools/pack.sh` (Ubuntu だけ) |
| 元のツールの更新を調べる | `env\Scripts\python tools\upstream_status.py` | `env/bin/python tools/upstream_status.py` |

テストは Twitch と通信しません。

起動は持ち主が行います。一度同意したフォルダでは、確認画面が出ずに、保存したログインですぐに Twitch と通信し、視聴を始めるためです。
AI が起動を確かめるときは、`settings.json` と `cookies.jar` の無い別のフォルダを使い、最初の確認画面から先に進めません。

## 直し方

- Twitch の変更で動かなくなるたびに、元のツールの直しを取り込みます。ぶつからないように、`app` の変更は小さくし、この版だけの機能は `jp` に置いて数行で呼びます
- 対象は Rust だけです。`app/twitch.py` で、Twitch のゲームの番号 (263490) を使って絞っています。名前では絞りません。ほかのゲームの Drops は受け取らず、知らせも消しません
- 優先と除外の設定は、値を固定し、画面には置いていません。コードごと消すと、取り込みのたびにぶつかるためです
- 本体の画面の配置と色は大きく変えません。`kick` だけは、持ち主が選んだ新しいデザインです。見た目は `jp/window.py` と `jp/pages.py` に置き、`app/gui.py` のクラスは動きの土台として残します
- 画面は日本語だけです。ほかの言語のファイルは使いませんが、更新を取り込みやすいように、元のツールのまま残します
- 元のツールの画面の文は `app/lang/日本語.json` にあります。この版で足した文は、`jp` と `app/gui.py` の中に書いてあります
- 部品を足すときや上げるときは、`tools/lock.py` で固定のファイルを作り直し、ライセンスも確かめます
- 画面や動きを変えたら、説明書も直します。確かめていないことを「動く」と書きません
- 直したら、テストを足して全部動かします。1 つのコミットに入れる目的は 1 つです

取り込み、実機での確認、ビルド、公開のくわしい手順は [直す人向けの説明](docs/maintain.md) にあります。
何を確かめたかは [README の「今の状態」](README.md#今の状態)、これからすることは [残っていること](docs/maintain.md#残っていること) を見てください。
