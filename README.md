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

## 元のツールとの違い

- 最初から日本語で表示します
- Rust のキャンペーンだけを取得して表示します。ゲームの優先・除外の設定はありません
- ほかのゲームの Drops は受け取りません。[Twitch のインベントリ](https://www.twitch.tv/drops/inventory) で自分で受け取ってください
- ログイン、視聴の通信、Rust の Drops を受け取る仕組みは元のツールのままです

## 今の状態

開発中です。Windows 11 と実際の Twitch アカウントで、ログインから視聴、Rust の Drops 1 つの受け取りまで動くことを確かめました (2026-12-24、Python 3.11)。
exe はまだ配っていないので、ソースから起動します。

## 使い方 (Windows)

1. [Git](https://git-scm.com/downloads) と [Python](https://www.python.org/downloads/) 3.10 以上を入れます。Python がまだ無ければ、次の順に入れます
   1. Python のページの一番上のボタン「Download Python install manager」で取得したファイルを開き、「インストール」を押します
   2. コマンドプロンプトを開いて `python` と打ちます。最新の Python が自動で入り、`>>>` と出たら閉じます。途中で PATH に追加するか聞かれたら、どちらを選んでもかまいません

   Microsoft Store が開くなど、うまくいかないときは [Python の公式の説明](https://docs.python.org/ja/3/using/windows.html#troubleshooting) を見てください
2. コマンドプロンプトで取得します

   ```
   git clone https://github.com/maco165/rust-drops-miner-jp
   ```

3. フォルダの中の `setup_env.bat` を開き、必要な部品を入れます
4. `run_dev.bat` を開き、質問に `n` と答えると起動します
5. 開いたブラウザ (Chrome か Edge など) で Twitch にログインします
6. 「インベントリ」タブで、Rust のキャンペーンが「リンク済み」か確かめます。「リンクされていない」と出ていたら、その文字を押して連携し、「設定」タブの「再読み込み」を押します

- `cookies.jar` にはログインの情報が入っています。人に渡さないでください
- 使っている間に同じアカウントでほかの配信を見ると、進み具合が正しく出ないことがあります

## 不具合の報告

この版の不具合は、[このリポジトリの Issues](https://github.com/maco165/rust-drops-miner-jp/issues) に書いてください。
元の作者は改変版のサポートをしていません。元のリポジトリには書かないでください。

## ライセンス

[MIT License](LICENSE) (Copyright (c) 2024 DevilXD) です。日本語訳は、元のツールの ShimadaNanaki さんの訳が土台です。

`setup_env.bat` が入れる部品は、このリポジトリには含まれず、それぞれのライセンスに従います。
主なものは zendriver (AGPL-3.0)、pystray (LGPL-3.0)、aiohttp (Apache-2.0 と MIT)、Pillow (MIT-CMU)、truststore (MIT)、pywin32 (PSF) です。

Twitch、Facepunch Studios、DevilXD さんとは関係ありません。
