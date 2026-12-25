"""
What the pages for Twitch and for Kick both say, so that they say it in the same way.
"""
from __future__ import annotations

from datetime import datetime


NOTHING = "進めている報酬はありません"
FINISHED = "全部見終わりました"
ALL_CLAIMED = "いまある報酬は、全部受け取りました。新しい報酬が出たら、自動で始めます。"
NO_CAMPAIGNS = "いまは、{} の Rust の Drops はありません。新しいものが出たら、自動で始めます。"
CLAIMED = "受け取り済み"
CLAIM_URL = "https://kick.com/drops/inventory"


def time_left(starts_at: datetime, ends_at: datetime, now: datetime) -> str:
    if now >= ends_at:
        return "終わりました"
    elif now < starts_at:
        return "まだ始まっていません"
    left = ends_at - now
    return f"あと {left.days} 日" if left.days else f"あと {left.seconds // 3600} 時間"
