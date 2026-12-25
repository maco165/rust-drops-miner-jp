<p align="center"><img src="docs/images/banner.png" width="100%" alt="Rust Drops Miner JP。Twitch と Kick の Rust Drops を、自動で進める"></p>

# Rust Drops Miner JP

**Twitch と Kick の両方で、ゲーム Rust の Drops を自動で進める Windows 用のツールです。**
1 つの画面で切り替えられ、Twitch と Kick を同時に進められます。

[![Kick 入りの exe 版をダウンロード (Windows 用)](https://img.shields.io/badge/%E2%AC%87%20exe%20%E7%89%88%E3%82%92%E3%83%80%E3%82%A6%E3%83%B3%E3%83%AD%E3%83%BC%E3%83%89-Twitch%20%E3%81%A8%20Kick%20%28Windows%20%E7%94%A8%29-2ea44f?style=for-the-badge)](https://github.com/maco165/rust-drops-miner-jp/releases/tag/v1.0.0-kick)

入れ方は [導入手順](docs/install.md#exe-版) にあります。開く前に、下の注意を読んでください。

<p align="center"><img src="docs/images/flow.png" width="860" alt="Twitch は、キャンペーンを調べる、配信を選ぶ、見ているように見せる通信で進める、受け取るまで自動。Kick は、専用の Chrome で配信を再生して進め、受け取りのページが開いたら自分で押す"></p>

| | Twitch | Kick |
|---|---|---|
| 配信を選ぶ | 自動 | 自動 |
| 時間を進める | 自動。見ているように見せる通信を送ります | 自動。専用の Chrome で、配信を実際に再生します (窓は隠れます) |
| 受け取る | **自動** | ページが自動で開きます。**「受け取る」は自分で押します** |
| ログイン | はじめの 1 回だけ | はじめの 1 回だけ |

> [!IMPORTANT]
> **ここは、Kick と新しい画面を足した、試験用のブランチ (`kick`) です。Twitch だけの本体は [`rust-jp`](https://github.com/maco165/rust-drops-miner-jp/tree/rust-jp) にあり、そこには取り込みません。**
>
> - 入れ方は、上のボタンの exe 版か、[ソース版](docs/install.md#ソース版) (`git clone -b kick https://github.com/maco165/rust-drops-miner-jp`) です
> - [リリースのページ](https://github.com/maco165/rust-drops-miner-jp/releases) にある、名前に「Kick」が無い zip は本体です。Kick と新しい画面は入っていません
> - Kick のログインは、アプリのフォルダの中の `kick` に残ります。人に渡さないでください
> - [安全性の確認](#安全性) をしたのは本体だけです。Kick の部分は、そのあとに足しました

[![動作確認 2026-12-24](https://img.shields.io/badge/%E5%8B%95%E4%BD%9C%E7%A2%BA%E8%AA%8D-2026--12--24-2ea44f)](#今の状態)
[![対応 Windows 11](https://img.shields.io/badge/%E5%AF%BE%E5%BF%9C-Windows%2011-0078d4)](#今の状態)
[![Python 3.11 以上](https://img.shields.io/badge/Python-3.11%20%E4%BB%A5%E4%B8%8A-3776ab)](docs/install.md#ソース版)
[![ゲーム Rust](https://img.shields.io/badge/%E3%82%B2%E3%83%BC%E3%83%A0-Rust-ce422b)](https://twitch.facepunch.com/)
[![元のツール TwitchDropsMiner](https://img.shields.io/badge/%E5%85%83%E3%81%AE%E3%83%84%E3%83%BC%E3%83%AB-TwitchDropsMiner-9146ff)](https://github.com/DevilXD/TwitchDropsMiner)
[![ライセンス MIT](https://img.shields.io/badge/%E3%83%A9%E3%82%A4%E3%82%BB%E3%83%B3%E3%82%B9-MIT-6e7781)](#ライセンス)
[![安全性の確認 Claude Opus 5.6](https://img.shields.io/badge/%E5%AE%89%E5%85%A8%E6%80%A7%E3%81%AE%E7%A2%BA%E8%AA%8D-Claude%20Opus%205.6-d97757?logo=claude&logoColor=white)](#安全性)

[DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner) を元にした、個人の非公式の改変版です。

> [!NOTE]
> **Twitch も Kick も、今は動いています。ただし、これから動かなくなることがあります。**
>
> - **Twitch**: 実際のアカウントで、ログインから Rust の Drops の受け取りまで動くことを確かめました (2026-12-24)
> - **Kick**: 実際のアカウントで、6 個の報酬を受け取れる時間まで進むことを確かめました (2026-12-25)。そのあと画面を新しくしました。新しい画面での視聴は、まだ確かめていません
>
> Twitch や Kick が仕組みを変えると、予告なく動かなくなります。直すのに時間がかかることや、直せないこともあります。

> [!WARNING]
> **使うと、Twitch と Kick のアカウントが停止されるおそれがあります。**
>
> - **Twitch**: このツールは映像を開かず、配信を見ているように見せる通信を自動で Twitch に送ります。[Twitch の利用規約](https://legal.twitch.com/en/legal/terms-of-service/) の 10 条 xi は、自動化された手段でのアクセスを禁じています (2026-08-12 版で確認)。停止されると、購入したものも使えなくなることがあります (同 18 条)
> - **Kick**: このツールは配信を自動で選び、専用の Chrome で再生します。[Kick の利用規約](https://kick.com/terms-of-service) は、自動化された仕組みでのアクセスを禁じています (2026-12-25 に確認)
>
> 停止されて困る場合は使わないでください。[Twitch の Rust の Drops のページ](https://twitch.facepunch.com/) と [Kick のページ](https://kick.facepunch.com/) から対象の配信をブラウザで見れば、このツールなしで受け取れます。

<p align="center">
  <img src="docs/images/main.png" width="49%" alt="Twitch を選んだときの画面 (中身は見本)">
  <img src="docs/images/kick.png" width="49%" alt="Kick を選んだときの画面 (中身は見本)">
</p>

**目次**: [元のツールとの違い](#元のツールとの違い) ・ [始め方](#始め方) ・ [安全性](#安全性) ・ [中身のしくみ](#中身のしくみ) ・ [今の状態](#今の状態) ・ [不具合の報告](#不具合の報告) ・ [ライセンス](#ライセンス)

## 元のツールとの違い

<p align="center"><img src="docs/images/origin.png" width="480" alt="コードの行数の割合。元のツールのまま 56%、新しい画面 21%、日本語・暗号化・記録など 12%、Kick 11%"></p>

割合は、このブランチのコードの行数で数えました (2026-12-25)。変えた所は次のとおりです。

| | 元のツール | この版 |
|---|---|---|
| 対象のサービス | Twitch | **Twitch と Kick** |
| 対象のゲーム | Drops のあるゲーム全般 | **Rust だけ** |
| 表示の言葉 | 英語など 21 から選ぶ | **日本語だけ** |
| 保存するログイン情報 | 暗号化しない | **暗号化する** |
| 最初の起動 | すぐにログインへ進む | **停止のおそれを読み、同意してから進む。ログインの画面は、「ログイン」を押すと開く** |
| エラーの記録 | 起動のときに指定した場合だけ | **いつも 7 日分。ログイン情報は伏せ字** |
| 画面 | 元の画面 | **新しいデザイン。「小さく表示」と、タスクバーの進み具合を追加** |
| 新しい版 | 自分で見に行く | **画面でお知らせ** |
| 入れる部品 | 多くは、その時の最新の版 | **確かめた版に固定** |
| Twitch にすぐ切られたとき | 待たずにつなぎ直す | **間を空けてつなぎ直す** |
| 使える OS | Windows、macOS、Linux | Windows ([Linux と mac は試作](docs/install.md#linux-と-mac)) |

- **変えていない所**: Twitch の視聴の通信と、Drops を受け取る仕組みは元のツールのままです。視聴の通信を送る `app/channel.py` は、1 行も変えていません
- ゲームの優先・除外の設定はありません。ほかのゲームの Drops は、[Twitch のインベントリ](https://www.twitch.tv/drops/inventory) で自分で受け取ってください

## 始め方

使う前に [安全のための説明](docs/safety.md) を読んでください。くわしい手順は **[導入手順](docs/install.md)** にあります。

<p align="center"><img src="docs/images/start.png" width="860" alt="安全のための説明を読む。exe 版は zip を展開して exe を開く。ソース版は setup_env.bat と run_dev.bat を開く。確認画面で「始める」を押し、Twitch と Kick の「ログイン」を押すと、あとは自動"></p>

使いたい方だけログインすれば使えます。

| 知りたいこと | 説明書 |
|---|---|
| 入れ方、新しい版への替え方 | [導入手順](docs/install.md) ([exe 版](docs/install.md#exe-版) ・ [ソース版](docs/install.md#ソース版)) |
| 画面の見方、設定、終わり方 | [使い方](docs/usage.md) |
| 停止のおそれ、ログイン情報、通信先 | [安全のための説明](docs/safety.md) |
| うまく動かないとき | [困ったとき](docs/troubleshooting.md) |
| 元のツールの取り込み、ビルド、公開 | [直す人向けの説明](docs/maintain.md) |
| AI に作業を頼むときのきまり | [AGENTS.md](AGENTS.md) |

## 安全性

アプリが通信する相手は、Twitch、Kick、GitHub だけです。作者にデータを送ることはありません。

<p align="center"><img src="docs/images/safety.png" width="860" alt="パスワードは、ブラウザで開いた Twitch や Kick のページにだけ入れる。アプリに渡るのはログインの印だけ。Twitch の分は暗号化して cookies.jar に、Kick の分は専用の Chrome に残る。送る相手は、それぞれ Twitch と Kick だけ"></p>

- **パスワード**: アプリには渡りません。ブラウザで開いた Twitch や Kick のページに入れます
- **ログイン情報**: Twitch の分は、このパソコンの、このユーザーだけが元に戻せる形で暗号化します。Kick の分は、専用の Chrome が自分のフォルダに保存します。どちらも、「設定」の「ログアウト」で消せます
- **記録**: ログイン情報やユーザー名は `***` に置き換えます。自動でどこかに送ることはありません
- **Twitch のアカウントに対して行うこと**: 視聴しているように見せる通信、Rust の Drops の受け取り、ログインの取り消しだけです。フォローやチャットはしません
- **Kick のアカウントに対して行うこと**: 専用の Chrome での配信の再生と、進み具合の確認だけです
- **GitHub**: 新しい版があるかを調べるだけです
- **入れる部品**: 確かめた版だけが入ります。中身が 1 文字でも違うと、導入が止まります

**安全性の確認をしたのは、AI の Claude です。モデルは Opus 5.6 です。** 2026-12-24 に、元のツールから引き継いだ部分も含めた全部のコードを読み、見つかった問題を直しました。
AI による確認なので、安全を保証するものではありません。

**防げないこと**

- Twitch や Kick のアカウントが停止されるおそれ
- 同じパソコンの同じユーザーで動く、怪しいアプリにログイン情報を読まれること

くわしくは [安全のための説明](docs/safety.md) と [通信先の一覧](docs/safety.md#通信先) を見てください。

## 中身のしくみ

起動してログインすると、[はじめの図](#rust-drops-miner-jp) の流れを自動でくり返します。Twitch と Kick は別々に動きます。

- **調べる**: キャンペーンを約 1 時間ごとに調べます。進められる報酬が無いときは、出るまで待ちます
- **Twitch**: 見ているように見せる通信を、約 20 秒ごとに送ります。映像はダウンロードしません
- **Kick**: 専用の Chrome で配信を再生します。進み具合は 5 分ごとに Kick に聞いて、画面の時間を合わせます

コードは 2 つのフォルダに分けています。

**`app`: 元のツールから引き継いだもの**

| ファイル | 役目 | 変えた所 |
|---|---|---|
| `channel.py` | 視聴の通信 | なし |
| `inventory.py` | キャンペーンと報酬 | なし |
| `twitch.py` | 全体の流れ、Twitch とのやりとり | Rust だけに絞った。ログインは、ボタンを押してから始める |
| `websocket.py` | Twitch からの知らせ | すぐに切られたときだけ待つ |
| `gui.py` | 画面の動き | 日本語にして、見た目は `jp` に移した |
| そのほか | 設定、画像、言語、共通の処理 | なし、または小さな変更 |

**`jp`: この版で足したもの**

| ファイル | 役目 |
|---|---|
| `cookie_store.py`、`secret_store.py` | ログイン情報の暗号化 |
| `consent.py` | 最初の確認画面 |
| `logs.py` | 記録と伏せ字 |
| `updates.py` | 新しい版のお知らせ |
| `compact.py`、`taskbar.py` | 小さく表示、タスクバーの進み具合 |
| `window.py`、`pages.py` | ホーム、インベントリ、設定 |
| `look.py`、`shapes.py`、`widgets.py`、`texts.py` | 色と書体、アイコン、画面の部品、Twitch と Kick に共通の文 |
| `kick_tab.py`、`kick_drops.py`、`kick_browser.py` | Kick の画面、データ、専用のブラウザ |
| `shortcut.py`、`instance.py` | デスクトップのアイコン、もう一度開いたときに窓を出す処理 |
| `unix.py` | mac と Linux で、Windows と同じように守るための処理 |

## 今の状態

| | 状態 |
|---|---|
| Twitch | 使えます。実際のアカウントで、ログイン、視聴、Rust の Drops の受け取り、起動し直したときのログインの引き継ぎを確かめました (2026-12-24) |
| Kick | 使えます。Windows だけです。実際のアカウントで、ログイン、視聴、進み具合、受け取りのページが開くことを確かめました (2026-12-25)。新しい画面での視聴は、まだ確かめていません |
| 入れ方 | [Kick 入りの exe 版](https://github.com/maco165/rust-drops-miner-jp/releases/tag/v1.0.0-kick) とソース版です。[名前に「Kick」が無い exe 版](https://github.com/maco165/rust-drops-miner-jp/releases/latest) は本体 (Twitch だけ) です |
| 確かめた環境 | Windows 11。ソース版は Python 3.11 で確かめました |
| Linux と mac | Twitch だけの [試作](docs/install.md#linux-と-mac) です。Linux は起動とログインのページまで確かめました。mac では動かしていません |

## 不具合の報告

この版の不具合は、[このリポジトリの Issues](https://github.com/maco165/rust-drops-miner-jp/issues) に書いてください。
書く前に [報告のしかた](docs/troubleshooting.md#報告のしかた) を見てください。
元の作者は改変版のサポートをしていません。元のリポジトリには書かないでください。

## ライセンス

[MIT License](LICENSE) (Copyright (c) 2024 DevilXD) です。日本語訳は、元のツールの ShimadaNanaki さんの訳が土台です。

`setup_env.bat` が入れる部品は、このリポジトリには含まれず、それぞれのライセンスに従います。
主なものは zendriver (AGPL-3.0)、pystray (LGPL-3.0)、aiohttp (Apache-2.0 と MIT)、Pillow (MIT-CMU)、truststore (MIT)、pywin32 (BSD 形式) です。
exe 版にはこれらの部品が入るため、exe 全体は AGPL-3.0 の条件で配ります。

Twitch、Kick、Facepunch Studios、DevilXD さん、Anthropic とは関係ありません。
