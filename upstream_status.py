"""
Development tool: lists the changes of the original application that aren't in this build yet.
Only reads from the original repository. Usage: python upstream_status.py
"""
from __future__ import annotations

import os
import re
import sys
import subprocess
from pathlib import Path
from datetime import date
from typing import NamedTuple


ROOT = Path(__file__).resolve().parent
UPSTREAM_URL = "https://github.com/DevilXD/TwitchDropsMiner"
URGENT, SCREEN, UNUSED = CATEGORIES = (
    "急ぎ (Twitch との通信)",
    "画面など",
    "この版では使わないもの",
)
URGENT_FILES = {
    "twitch.py", "constants.py", "channel.py", "websocket.py", "inventory.py", "requirements.txt"
}


class GitError(Exception):
    pass


class Commit(NamedTuple):
    sha: str
    date: str
    title: str
    category: str = ''

    @property
    def link(self) -> str:
        return f"{UPSTREAM_URL}/commit/{self.sha}"


class Status(NamedTuple):
    last: Commit  # the newest one that's already here
    missing: list[Commit]


def git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-c", "core.quotepath=off", "-c", "i18n.logOutputEncoding=UTF-8", *args],
            cwd=root,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf8",
            errors="replace",
            timeout=300,
        )
    except FileNotFoundError:
        raise GitError("git が見つかりません。") from None
    except subprocess.TimeoutExpired:
        raise GitError("git の応答がありません。") from None
    if result.returncode != 0:
        raise GitError(result.stderr.strip())
    return result.stdout


def fetch(root: Path, url: str) -> str:
    # NOTE: fetching by the address means there's no remote that could be pushed to by mistake
    git(root, "fetch", "--quiet", "--no-tags", url, "refs/heads/master")
    return git(root, "rev-parse", "FETCH_HEAD").strip()


def is_unused(path: str) -> bool:
    return (
        path.startswith("lang/") and path != "lang/日本語.json"
        or path.startswith("appimage/")
        or path.endswith(".sh")  # Linux and macOS
        or path == ".github/FUNDING.yml"
    )


def categorize(paths: list[str]) -> str:
    if any(path in URGENT_FILES for path in paths):
        return URGENT
    elif all(is_unused(path) for path in paths):
        return UNUSED
    # anything unknown goes here too, so that it's not overlooked
    return SCREEN


def clean_title(title: str) -> str:
    # GitHub turns "#123" and "GH-123" into references
    return re.sub(r"(?:#|\bGH-)(\d+)", r"No.\1", title, flags=re.IGNORECASE)


def get_status(root: Path, upstream: str) -> Status:
    # '=' marks the commits which have the same change on our side, under a different hash
    output = git(
        root, "log", "--cherry-mark", "--right-only", "--no-merges", "--topo-order",
        "--no-renames", "--name-only", "--format=%x1e%m%x1f%H%x1f%as%x1f%s%x1f",
        f"HEAD...{upstream}",
    )
    last: Commit | None = None
    missing: list[Commit] = []
    for entry in output.split('\x1e')[1:]:
        mark, sha, day, title, paths = entry.split('\x1f')
        if mark != '=':
            category = categorize(paths.strip().splitlines())
            missing.append(Commit(sha, day, clean_title(title), category))
        elif last is None:
            last = Commit(sha, day, clean_title(title))
    if last is None:
        base = git(root, "merge-base", "HEAD", upstream).strip()
        sha, day, title = git(
            root, "log", "-1", "--format=%H%x1f%as%x1f%s", base
        ).strip().split('\x1f')
        last = Commit(sha, day, clean_title(title))
    return Status(last, missing)


def escape(text: str) -> str:
    return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", text)


def to_text(status: Status) -> str:
    last, missing = status
    lines = [
        f"取り込み済みの最後のコミット：{last.sha[:7]} ({last.date}) {last.title}",
        f"まだ取り込んでいないコミット：{len(missing)} 件",
    ]
    for category in CATEGORIES:
        if commits := [commit for commit in missing if commit.category == category]:
            lines.extend(['', f"■ {category}：{len(commits)} 件"])
            for commit in commits:
                lines.extend([f"{commit.date} {commit.title}", f"    {commit.link}"])
    return '\n'.join(lines)


def to_markdown(status: Status, today: date) -> str:
    last, missing = status
    lines = [
        "# 元のツールの取り込み状況",
        '',
        f"[元のツール (DevilXD 版)]({UPSTREAM_URL}) の変更を、この版にどこまで取り込んだかの記録です。",
        "`python upstream_status.py` が書き出します。手で直さないでください。",
        '',
        f"- 確認した日：{today.isoformat()}",
        f"- 取り込み済みの最後のコミット：[{last.sha[:7]}]({last.link})"
        f" ({last.date}) {escape(last.title)}",
        f"- まだ取り込んでいないコミット：{len(missing)} 件",
    ]
    if missing:
        lines.extend(['', "| 分類 | 日付 | 題 | リンク |", "|---|---|---|---|"])
        for category in CATEGORIES:
            lines.extend(
                f"| {category} | {commit.date} | {escape(commit.title)}"
                f" | [{commit.sha[:7]}]({commit.link}) |"
                for commit in missing if commit.category == category
            )
    return '\n'.join(lines) + '\n'


def main(root: Path = ROOT, url: str = UPSTREAM_URL) -> int:
    try:
        upstream = fetch(root, url)
    except GitError as exc:
        print(
            "元のツールを読み込めませんでした。"
            f"ネットの接続を確かめて、もう一度動かしてください。\n{exc}"
        )
        return 1
    try:
        status = get_status(root, upstream)
    except GitError as exc:
        print(f"取り込み状況を調べられませんでした。\n{exc}")
        return 1
    path = Path(root, "docs", "upstream.md")
    path.parent.mkdir(exist_ok=True)
    path.write_text(to_markdown(status, date.today()), encoding="utf8")
    print(to_text(status))
    print(f"\n{path} に書きました。")
    return 0


if __name__ == "__main__":
    # titles can have characters that the console is unable to show
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
