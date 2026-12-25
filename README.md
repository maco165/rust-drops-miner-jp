# Rust Drops Miner JP

> [!IMPORTANT]
> **ここは、Kick の Drops と新しい画面を足した、試験用のブランチ (`kick`) です。本体の [`rust-jp`](https://github.com/maco165/rust-drops-miner-jp/tree/rust-jp) には取り込みません。**
>
> - **使うと、Kick のアカウントも停止されるおそれがあります。** [Kick の利用規約](https://kick.com/terms-of-service) は、自動化された仕組みでのアクセスを禁じています (2026-12-25 に確認)
> - 下のボタンの exe 版は本体です。Kick と新しい画面は入っていません。[ソース版](docs/install.md#ソース版) を、`git clone -b kick https://github.com/maco165/rust-drops-miner-jp` で入れてください。Windows 専用です
> - Kick のログインは、アプリのフォルダの中の `kick` に残ります。人に渡さないでください
> - [安全性の確認](#安全性) をしたのは本体だけです。Kick の部分は、そのあとに足しました

[![exe 版をダウンロード (Windows 用)](https://img.shields.io/badge/%E2%AC%87%20exe%20%E7%89%88%E3%82%92%E3%83%80%E3%82%A6%E3%83%B3%E3%83%AD%E3%83%BC%E3%83%89-Windows%20%E7%94%A8-2ea44f?style=for-the-badge)](https://github.com/maco165/rust-drops-miner-jp/releases/latest)

入れ方は [導入手順](docs/install.md#exe-版) にあります。開く前に、下の注意を読んでください。

[![動作確認 2026-12-24](https://img.shields.io/badge/%E5%8B%95%E4%BD%9C%E7%A2%BA%E8%AA%8D-2026--12--24-2ea44f)](#今の状態)
[![対応 Windows 11](https://img.shields.io/badge/%E5%AF%BE%E5%BF%9C-Windows%2011-0078d4)](#今の状態)
[![Python 3.11 以上](https://img.shields.io/badge/Python-3.11%20%E4%BB%A5%E4%B8%8A-3776ab)](docs/install.md#ソース版)
[![ゲーム Rust](https://img.shields.io/badge/%E3%82%B2%E3%83%BC%E3%83%A0-Rust-ce422b)](https://twitch.facepunch.com/)
[![元のツール TwitchDropsMiner](https://img.shields.io/badge/%E5%85%83%E3%81%AE%E3%83%84%E3%83%BC%E3%83%AB-TwitchDropsMiner-9146ff)](https://github.com/DevilXD/TwitchDropsMiner)
[![ライセンス MIT](https://img.shields.io/badge/%E3%83%A9%E3%82%A4%E3%82%BB%E3%83%B3%E3%82%B9-MIT-6e7781)](#ライセンス)
[![安全性の確認 Claude Opus 5.6](https://img.shields.io/badge/%E5%AE%89%E5%85%A8%E6%80%A7%E3%81%AE%E7%A2%BA%E8%AA%8D-Claude%20Opus%205.6-d97757?logo=claude&logoColor=white)](#安全性)

ゲーム Rust の Twitch Drops を、自動で進めて受け取る Windows 用のツールです。
[DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner) を元にした、個人の非公式の改変版です。

> [!NOTE]
> **今は動いています (2026-12-24 に確認)。ただし、これから動かなくなることがあります。**
>
> 実際の Twitch アカウントで、ログインから Rust の Drops の受け取りまで動くことを確かめました。
> Twitch が仕組みを変えると、予告なく動かなくなります。直すのに時間がかかることや、直せないこともあります。

> [!WARNING]
> **使うと、Twitch のアカウントが停止されるおそれがあります。**
>
> このツールは映像を開かず、配信を見ているように見せる通信を自動で Twitch に送ります。
> [Twitch の利用規約](https://legal.twitch.com/en/legal/terms-of-service/) の 10 条 xi は、自動化された手段でのアクセスを禁じています (2026-08-12 版で確認)。
> 停止されると、購入したものも使えなくなることがあります (同 18 条)。
>
> 停止されて困る場合は使わないでください。[Rust の Drops のページ](https://twitch.facepunch.com/) から対象の配信をブラウザで見れば、このツールなしで受け取れます。

<p align="center"><img src="docs/images/main.png" width="620" alt="アプリの画面 (中身は見本)"></p>

**目次**: [元のツールとの違い](#元のツールとの違い) ・ [始め方](#始め方) ・ [安全性](#安全性) ・ [中身のしくみ](#中身のしくみ) ・ [今の状態](#今の状態) ・ [不具合の報告](#不具合の報告) ・ [ライセンス](#ライセンス)

## 元のツールとの違い

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart LR
    O["<b>元のツールのまま 86%</b><br>ログイン、視聴の通信、<br>報酬の受け取り"] --> V(["この版"])
    C["<b>変えた・足した 14%</b><br>Rust だけ、日本語、<br>暗号化、伏せ字の記録、<br>小さく表示"] --> V
```

割合は、本体のコードの行数で数えました (2026-12-24)。変えた所は次のとおりです。

| | 元のツール | この版 |
|---|---|---|
| 対象のゲーム | Drops のあるゲーム全般 | **Rust だけ** |
| 表示の言葉 | 英語が初期設定 | **日本語が初期設定** |
| 保存するログイン情報 | 暗号化しない | **暗号化する** |
| 最初の起動 | すぐにログインへ進む | **停止のおそれを読み、同意してから進む** |
| エラーの記録 | 起動のときに指定した場合だけ | **いつも 7 日分。ログイン情報は伏せ字** |
| 画面 | 元の画面 | **新しいデザイン (このブランチだけ)。Twitch と Kick を切り替えられる。「小さく表示」と、タスクバーの進み具合を追加** |
| 新しい版 | 自分で見に行く | **画面でお知らせ** |
| 入れる部品 | 多くは、その時の最新の版 | **確かめた版に固定** |
| Twitch にすぐ切られたとき | 待たずにつなぎ直す | **間を空けてつなぎ直す** |
| 使える OS | Windows、macOS、Linux | Windows ([Linux と mac は試作](docs/install.md#linux-と-mac)) |

- **変えていない所**: ログイン、視聴の通信、Drops を受け取る仕組みは元のツールのままです。視聴の通信を送る `app/channel.py` は、1 行も変えていません
- ゲームの優先・除外の設定はありません。ほかのゲームの Drops は、[Twitch のインベントリ](https://www.twitch.tv/drops/inventory) で自分で受け取ってください

## 始め方

使う前に [安全のための説明](docs/safety.md) を読んでください。くわしい手順は **[導入手順](docs/install.md)** にあります。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TD
    A(["安全のための説明を読む"]) -->|"簡単に始めたい"| C["<b>exe 版</b><br>zip を展開して、exe を開く"]
    A -->|"今すぐ使いたい"| D["<b>ソース版</b><br>Git と Python を入れる"]
    D --> E["setup_env.bat で準備して<br>run_dev.bat で起動する"]
    C --> F["最初の確認画面を読んで<br>「始める」を押す"]
    E --> F
    F --> G["開いたブラウザで<br>Twitch にログインする"]
    G --> H(["あとは自動"])
```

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

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TD
    T(["Twitch"]) <-->|"パスワードは<br>Twitch にだけ入れる"| W
    T <-->|"配信の情報<br>視聴、受け取り"| A
    G(["GitHub"]) <-->|"新しい版が<br>あるかだけ"| A
    subgraph PC["あなたのパソコン"]
        W["ログイン用のブラウザ<br>(ふだんとは別の空の状態)"] -->|"ログインの<br>印だけ渡す"| A["<b>Rust Drops Miner JP</b>"]
        A --> J[("cookies.jar<br>暗号化したログイン情報")]
        A --> L[("logs<br>伏せ字にした記録")]
    end
```

- **パスワード**: アプリには渡りません。ブラウザで開いた Twitch のページに入れます
- **ログイン情報**: このパソコンの、このユーザーだけが元に戻せる形で暗号化します
- **記録**: ログイン情報やユーザー名は `***` に置き換えます。自動でどこかに送ることはありません
- **アカウントに対して行うこと**: 視聴しているように見せる通信、Rust の Drops の受け取り、ログインの取り消しだけです。フォローやチャットはしません
- **入れる部品**: 確かめた版だけが入ります。中身が 1 文字でも違うと、導入が止まります

**安全性の確認をしたのは、AI の Claude です。モデルは Opus 5.6 です。** 2026-12-24 に、元のツールから引き継いだ部分も含めた全部のコードを読み、見つかった問題を直しました。
AI による確認なので、安全を保証するものではありません。

**防げないこと**

- Twitch のアカウントが停止されるおそれ
- 同じパソコンの同じユーザーで動く、怪しいアプリにログイン情報を読まれること

くわしくは [安全のための説明](docs/safety.md) と [通信先の一覧](docs/safety.md#通信先) を見てください。

## 中身のしくみ

起動してログインすると、次のことを自動でくり返します。映像はダウンロードしません。
進められる報酬が無いときは、待ってから調べ直します。

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 400}}}%%
flowchart TD
    A(["起動してログイン"]) --> B["<b>1. 調べる</b><br>Rust のキャンペーン<br>(約 1 時間ごと)"]
    B --> C["<b>2. 選ぶ</b><br>対象の配信を 1 つ"]
    C --> D["<b>3. 進める</b><br>視聴しているように<br>見せる通信を送る<br>(約 20 秒ごと)"]
    D -->|"100% になったら"| E["<b>4. 受け取る</b>"]
    E -->|"次の報酬へ"| B
```

コードは 2 つのフォルダに分けています。

**`app`: 元のツールから引き継いだもの**

| ファイル | 役目 | 変えた所 |
|---|---|---|
| `channel.py` | 視聴の通信 | なし |
| `inventory.py` | キャンペーンと報酬 | なし |
| `twitch.py` | 全体の流れ、Twitch とのやりとり | Rust だけに絞った |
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
| `unix.py` | mac と Linux で、Windows と同じように守るための処理 |

## 今の状態

| | 状態 |
|---|---|
| ソース版 | 使えます |
| exe 版 | [使えます](https://github.com/maco165/rust-drops-miner-jp/releases/latest) (Windows 用) |
| 確かめた環境 | Windows 11。ソース版は Python 3.11 で確かめました |
| Linux と mac | [試作](docs/install.md#linux-と-mac) です。Linux は起動とログインのページまで確かめました。mac では動かしていません |
| 実際のアカウントで確かめたこと (2026-12-24) | ソース版と exe 版で、ログイン、視聴、Rust の Drops の受け取り、起動し直したときのログインの引き継ぎ |

## 不具合の報告

この版の不具合は、[このリポジトリの Issues](https://github.com/maco165/rust-drops-miner-jp/issues) に書いてください。
書く前に [報告のしかた](docs/troubleshooting.md#報告のしかた) を見てください。
元の作者は改変版のサポートをしていません。元のリポジトリには書かないでください。

## ライセンス

[MIT License](LICENSE) (Copyright (c) 2024 DevilXD) です。日本語訳は、元のツールの ShimadaNanaki さんの訳が土台です。

`setup_env.bat` が入れる部品は、このリポジトリには含まれず、それぞれのライセンスに従います。
主なものは zendriver (AGPL-3.0)、pystray (LGPL-3.0)、aiohttp (Apache-2.0 と MIT)、Pillow (MIT-CMU)、truststore (MIT)、pywin32 (BSD 形式) です。
exe 版にはこれらの部品が入るため、exe 全体は AGPL-3.0 の条件で配ります。

Twitch、Facepunch Studios、DevilXD さん、Anthropic とは関係ありません。
