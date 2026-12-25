# 直す人向けの説明

コマンドは、リポジトリのフォルダで開いたコマンドプロンプトで動かします。先に [ソース版の入れ方](install.md#入れ方) を済ませてください。

## 守ること

- 既存のファイルの変更は小さくします。この版だけの機能は新しいファイルに置き、既存のファイルからは数行で呼びます。元のツールの更新を取り込みやすくするためです
- 視聴の通信の送り方、間隔、回数を変えません。見つかりにくくする工夫を、新しく足しません
- 対象は Rust だけです
- `cookies.jar`、`settings.json`、`logs`、`kick` をコミットしません

### コミットの文に「#番号」を書かない

GitHub は、コミットの文の「#番号」を Issue へのリンクにします。
Fork では、それが元のリポジトリの同じ番号の Issue とつながり、そちらに知らせが載ることがあります。元の作者の迷惑になるので、番号は書きません。

## フォルダの構成

| 場所 | 中身 |
|---|---|
| 一番上 | 使う人が開くもの (`setup_env`、`run_dev`) と、入口の `main.py` |
| `app` | 元のツールから引き継いだコード、画像、言語ファイル |
| `jp` | この版で足したコード |
| `tools` | exe 作り、部品の固定、取り込み状況 |
| `requirements` | 固定した部品の一覧 |
| `docs`、`tests` | 説明書、テスト |

import の文は、元のツールのままです。`main.py` が `app` と `jp` の場所を Python に教えます。元のツールの更新は、引っ越した先のファイルに自動で入ります。
設定、ログイン情報、記録は、今までどおり一番上のフォルダに保存されます。

## テスト

初めてのときだけ、テストとビルドに使う部品を入れます。

```
env\Scripts\python -m pip install --require-hashes -r requirements\dev.lock.txt
```

テストを動かします。

```
env\Scripts\python -m pytest tests
```

Twitch には通信しません。画面の部品を作るテストでは、短い間だけ窓が出ることがあります。

## 元のツールの取り込み方

どこまで取り込んだかは [upstream.md](upstream.md) にあります。

1. `git status` で、コミットしていない変更が無いことを確かめます
2. 取り込んでいない更新を調べます

   ```
   env\Scripts\python tools\upstream_status.py
   ```

3. 変更の中身を読みます。ログイン、視聴の通信、Drops の受け取りの変更は、特によく読みます
4. 取り込み用のブランチを作り、取り込みます。元のリポジトリは登録せず、アドレスで読み込みます。間違えて push しないためです

   ```
   git switch -c merge-upstream
   git fetch --no-tags https://github.com/DevilXD/TwitchDropsMiner master
   git merge FETCH_HEAD
   ```

5. ぶつかった所を直します。この版で消したファイルが元で変わっていたら、消したままにします。元で新しく増えたファイルは一番上に入るので、`app` に移します
6. [テスト](#テスト) を動かします
7. [実機で確かめます](#実機で確かめること)
8. もう一度 `upstream_status.py` を動かします。[upstream.md](upstream.md) が書き直されるので、コミットします。手では直しません

元で新しい画面の文が増えると、日本語が無い所は英語で出ます。`app/lang/日本語.json` に足してください。

## 実機で確かめること

実際のアカウントで Twitch に通信します。停止のおそれがあるので、アカウントの持ち主が自分で行います。

1. 起動して、ログインできる
2. 「インベントリ」に Rust のキャンペーンだけが出る
3. 視聴が始まり、進み具合が増える。[Twitch のインベントリ](https://www.twitch.tv/drops/inventory) の値も増える
4. Drops を受け取れる
5. 終了してもう一度起動すると、ログインし直さずに使える

これまでに確かめたのは、Windows 11 のソース版 (Python 3.11) と exe 版で、1、4、5 と、3 のうちアプリの中の進み具合です (2026-12-24)。2 と、3 の Twitch のインベントリの値は、まだ確かめていません。

確かめたら、`README.md` の「動作確認」のバッジ、「今は動いています」、「今の状態」の日付を直します。動かなくなったときも、すぐに直します。

## 図の直し方

README と説明書の図は、[Mermaid](https://mermaid.js.org) で作った画像です。元は `docs/diagrams` の `.mmd` にあります。
直すときは `.mmd` を書き換え、Mermaid が使えるツールで画像にして、`docs/images` の同じ名前の PNG と置き換えます。

README の一番上の画像の元は、`docs/diagrams/banner.html` です。Chrome で開いて、見出しの部分を 2 倍の大きさで撮ります。

`origin` の割合は、`app` と `jp` の `.py` の行数から数えます。元のツールと比べて足した行が、変えた分です。

## 部品の版の上げ方

使う部品の版は固定しています。勝手に新しい版が入って、動かなくなるのを防ぐためです。

1. 上げたい部品の変更点を読みます。ライセンスが変わっていないかも見ます
2. 新しい版を入れます。例は aiohttp です

   ```
   env\Scripts\python -m pip install -U aiohttp
   ```

3. [テスト](#テスト) を動かします
4. 入っている版で、固定のファイル (`requirements` フォルダの 3 つ) を作り直します

   ```
   env\Scripts\python tools\lock.py
   ```

5. `git diff` で、変わった部品と版を確かめます
6. exe を作り、[実機で確かめます](#実機で確かめること)

Windows で使わない部品 (`cryptography`、`secretstorage`、`pyobjc` など) の版は、`tools/lock.py` の `OTHER_VERSIONS` に書いてあります。`pip` では上がらないので、こちらも直してから 4 を行います。mac と Linux でログイン情報を守る部品です。

## ビルドと zip

1. 変更をすべてコミットします。残っていると zip は作れません
2. `tools` フォルダの `pack.bat` を開きます。exe を作り直してから、zip を作ります

できるもの:

- `dist\Rust Drops Miner JP\Rust Drops Miner JP.exe`
- `dist\Rust-Drops-Miner-JP-Kick-v1.0.1-windows.zip`。番号は `app/version.py` の `JP_VERSION` です。exe のフォルダ、`LICENSE.txt`、`THIRD-PARTY-LICENSES.txt`、`licenses` が入ります

exe だけを作るときは、`tools` フォルダの `build.bat` を使います。
`dist` の中の exe は、そのまま使わないでください。次のビルドで、隣に保存された設定とログインごと消えるためです。使うときは、フォルダを別の場所に写します。
`THIRD-PARTY-LICENSES.txt` には、元になったコミットへのリンクが入ります。そのコミットを push するまで、リンクは開けません。

「No license found for」や「it's not known who made them」と出て止まったら、入れた部品のライセンスを確かめます。確かめずに配ってはいけません。

### Linux 版

Ubuntu 24.04 で、`setup_env.sh`、`tools/pack.sh` の順に動かします。`dist` に `tar.gz` ができます。
Ubuntu に入っている Python を使うときは、先に `sudo apt install libpython3.12` も要ります。
作った Ubuntu より古い Linux では動きません。OS から入ったライブラリのライセンスとソースの場所は、`dpkg` で調べて入れます。
PPA から入れた Python は使わないでください。ソースのリンクが開けなくなります。

### mac 版

Mac の上でしか作れません。まだ動かしたことがなく、`tools/pack.sh` は mac では止まります。配る前に、次のことが要ります。

- Mac で起動、ログイン、視聴、受け取りを確かめる
- `tools/pack.py` で `.app` を詰める。部品とライセンスの一覧も確かめる
- 署名が無いと、開くときに警告が出る。版を替えるたびに、キーチェーンの許可を聞かれるかも確かめる
- 配布版は、設定、ログイン情報、記録を `~/Library/Application Support/Rust Drops Miner JP` に置く。[安全のための説明](safety.md) と [やめるとき](install.md#やめるとき) に書く

## 公開の手順

push と公開は、持ち主の承認を得てから行います。[承認が要るもの](#公開の前に承認が要るもの) を見てください。

1. `app/version.py` の `JP_VERSION` を上げます。`__version__` は元のツールの版なので、変えません
2. [テスト](#テスト) を動かします
3. コミットします
4. 承認を得て、push します
5. `tools` フォルダの `pack.bat` で zip を作ります。exe には、`env` を作った Python がそのまま入ります。古い版には、公表された弱点が残っています。[python.org](https://www.python.org/downloads/) の最新の版で `env` を作り直してから作ります
6. zip を新しいフォルダに展開し、その exe を [実機で確かめます](#実機で確かめること)
7. zip の SHA-256 を調べます

   ```
   certutil -hashfile "dist\Rust-Drops-Miner-JP-Kick-v1.0.1-windows.zip" SHA256
   ```

8. GitHub の Releases で、Kick 入りの版のページ (`v1.0.0-kick`) を、鉛筆のボタンで編集します。版ごとにページを増やさず、同じページの zip と文章を替えます。アプリのお知らせは、zip の名前の番号を見ます
9. 文章に、変わったこと、SHA-256、停止のおそれの警告、zip を作ったコミットのリンクを書きます
10. zip は、下の「Attach binaries」の枠に入れます。文章の欄に入れると、本文が壊れます。前の zip は、その枠から外します
11. 「Set as a pre-release」のチェックは外しません。外すと、こちらが「最新の版」になり、本体の README のボタンがこちらを開きます。承認を得て、「Update release」を押します
12. Releases から zip をダウンロードし直し、SHA-256 が同じか確かめます

### 公開の前に承認が要るもの

次のことは、リポジトリの持ち主が内容を見て、承認してから行います。

- `rust-jp` への push
- 自動ビルド (GitHub Actions)。`ci.yml` は、手で始めたときだけ動く設定です。push では動きません
- Releases の公開、公開したものの差し替えと削除
- 停止のおそれの警告と、最初の確認の画面の文の変更
- 通信先を増やすこと
- ライセンスの違う部品を足すこと
- 実際のアカウントを使う確認
- Issues への返事や、元のリポジトリへの書き込み

## 残っていること

2026-12-24 の時点です。済んだら、ここから消します。

- 「インベントリ」に Rust のキャンペーンだけが出るか、Twitch のインベントリの値も増えるかを、実機で確かめる
- Linux 版を、実際のアカウントで確かめる
- [mac 版](#mac-版) を作って確かめる
- 自動ビルドを使う前に、`master` の `ci.yml` から、ビルドしたものを自動で公開する部分 (`dev-build`) を外す。外さないと、ライセンスの付かない exe が公開されることがある

## 詳しい記録の注意

起動のときに `-vvvv --log` を付けると、詳しい記録が `log.txt` に残ります。
この記録には、Twitch との通信の中身が入ります。ログイン情報は `***` に置き換えますが、取りこぼしが無いとは言い切れません。人に渡さず、使い終わったら消してください。
