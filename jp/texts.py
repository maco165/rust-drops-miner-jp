"""
What the pages for Twitch and for Kick both say, so that they say it in the same way.
"""
from __future__ import annotations

from datetime import datetime


# what this build has added is only there in Japanese, and half of a translation is worse than none
LANGUAGE = "日本語"
NOTHING = "進めている報酬はありません"
FINISHED = "全部見終わりました"
ALL_CLAIMED = "いまある報酬は、全部受け取りました。新しい報酬が出たら、自動で始めます。"
NO_CAMPAIGNS = "いまは、{} の Rust の Drops はありません。新しいものが出たら、自動で始めます。"
CLAIMED = "受け取り済み"
OPEN_CLAIM_PAGE = "受け取りのページを開く"
CLAIM_URL = "https://kick.com/drops/inventory"
# in place of the streams, for as long as nobody is logged in
TWITCH_HELP = (
    "ログインすると、次からは開くだけで始まります。「ログイン」を押すと、Twitch にログインするためのブラウザが開きます。"
    "報酬は、自動で受け取ります。"
)
KICK_HELP = (
    "ログインすると、次からは開くだけで始まります。はじめの 15 秒ほどは、右下に小さな窓が出ます。"
    "報酬の時間になると、受け取りのページをいつものブラウザで開くので、「受け取る」を押してください。"
)
KICK_WARNING = "Kick の規約は自動のアクセスを禁じているので、アカウントが停止されるおそれがあります。"
# before taking the login back
TWITCH_SIGN_OUT = """\
Twitch からログアウトしますか?

・このパソコンに保存したログイン情報を消します
・Twitch の側でも、このアプリのログインを取り消します"""
TWITCH_FILE_PROBLEM = (
    "ログイン情報のファイルを消せませんでした。アプリを終えて、フォルダの中の cookies.jar を消してください。"
)
TWITCH_SIGN_OUT_PROBLEM = (
    "Twitch の側では取り消せませんでした。説明書の「安全のための説明」にある「ログインの取り消し方」を見てください。"
)
KICK_SIGN_OUT = """\
Kick からログアウトしますか?

・専用の Chrome に保存したログイン情報を消します。「Kick 160p」は残ります
・Kick の側では、取り消されません"""


def time_left(starts_at: datetime, ends_at: datetime, now: datetime) -> str:
    if now >= ends_at:
        return "終わりました"
    elif now < starts_at:
        return "まだ始まっていません"
    left = ends_at - now
    return f"あと {left.days} 日" if left.days else f"あと {left.seconds // 3600} 時間"
