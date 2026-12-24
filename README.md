# Rust Drops Miner JP

ゲーム Rust (Facepunch Studios) の Twitch Drops だけを対象にした、日本語の取得ツールです。
[DevilXD/TwitchDropsMiner](https://github.com/DevilXD/TwitchDropsMiner) を元にした、個人の非公式の改変版です。

> [!WARNING]
> **使うと、Twitch のアカウントが停止されるおそれがあります。**
>
> このツールは映像を開かず、配信を見ているように見せる通信を自動で Twitch に送ります。
> [Twitch の利用規約](https://legal.twitch.com/en/legal/terms-of-service/) の 10 条 xi は、自動化された手段でのアクセスを禁じています (2026-08-12 版で確認)。
> 停止されると、購入したものも使えなくなることがあります (同 18 条)。
>
> 停止されて困る場合は使わないでください。[Rust の Drops のページ](https://twitch.facepunch.com/) から対象の配信をブラウザで見れば、このツールなしで受け取れます。

## 始め方

Windows 用です。使う前に [安全のための説明](docs/safety.md) を読んでください。

| 選び方 | 向いている人 | 手順 |
|---|---|---|
| exe 版 (公開の準備中) | 簡単に始めたい人 | [exe 版の手順](docs/install.md#exe-版) |
| ソース版 | 今すぐ使いたい人、中身を直したい人 | [ソース版の手順](docs/install.md#ソース版) |

## 説明の一覧

- [導入手順](docs/install.md): 入れ方、新しい版への替え方
- [使い方](docs/usage.md): 画面の見方、設定、終わり方
- [安全のための説明](docs/safety.md): 停止のおそれ、ログイン情報、通信先
- [困ったとき](docs/troubleshooting.md): よくある問題と直し方
- [直す人向けの説明](docs/maintain.md): 元のツールの取り込み、ビルド、公開

## 元のツールとの違い

- 最初から日本語で表示します
- Rust のキャンペーンだけを取得して表示します。ゲームの優先・除外の設定はありません
- ほかのゲームの Drops は受け取りません。[Twitch のインベントリ](https://www.twitch.tv/drops/inventory) で自分で受け取ってください
- 保存するログイン情報を暗号化します
- ログイン、視聴の通信、Rust の Drops を受け取る仕組みは元のツールのままです

## 今の状態

開発中です。exe はまだ配っていないので、ソースから起動します。

確かめたのは、Windows 11 と Python 3.11 で、実際の Twitch アカウントを使い、ログイン、視聴、Rust の Drops の受け取り、起動し直したときのログインの引き継ぎが動くことです (2026-12-24)。
この確認のあとに、安全の見直しで一部を変えました。変えた所は、見本のデータでのテストと、ログインの手前までの起動で確かめています。
ほかの環境では確かめていません。

## 不具合の報告

この版の不具合は、[このリポジトリの Issues](https://github.com/maco165/rust-drops-miner-jp/issues) に書いてください。
書く前に [報告のしかた](docs/troubleshooting.md#報告のしかた) を見てください。
元の作者は改変版のサポートをしていません。元のリポジトリには書かないでください。

## ライセンス

[MIT License](LICENSE) (Copyright (c) 2024 DevilXD) です。日本語訳は、元のツールの ShimadaNanaki さんの訳が土台です。

`setup_env.bat` が入れる部品は、このリポジトリには含まれず、それぞれのライセンスに従います。
主なものは zendriver (AGPL-3.0)、pystray (LGPL-3.0)、aiohttp (Apache-2.0 と MIT)、Pillow (MIT-CMU)、truststore (MIT)、pywin32 (BSD 形式) です。
exe 版にはこれらの部品が入るため、exe 全体は AGPL-3.0 の条件で配ります。

Twitch、Facepunch Studios、DevilXD さんとは関係ありません。
