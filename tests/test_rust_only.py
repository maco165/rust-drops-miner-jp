"""
Checks what makes this build different: Japanese from the first run, and Rust as the only game.
Nothing here connects to Twitch - all of the responses are made up.
"""
from __future__ import annotations

import os
import sys
import json
import asyncio
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

import gui
import twitch
import updates
import settings as settings_module
from texts import LANGUAGE
from translate import _
from settings import Settings
from constants import State

RUST = {"id": "263490", "displayName": "Rust", "name": "Rust"}
OTHER = {"id": "123456", "displayName": "Other Game", "name": "Other Game"}
# what the original application saves after someone has used it for another game
ORIGINAL_SETTINGS = {
    "language": "English",
    "priority": ["Other Game"],
    "exclude": {"__type": "set", "data": ["Rust"]},
    "priority_mode": {"__type": "PriorityMode", "data": 0},
}


@pytest.fixture(params=[None, ORIGINAL_SETTINGS], ids=["first_run", "original_settings"])
def settings(request, tmp_path, monkeypatch) -> Settings:
    path = tmp_path / "settings.json"
    if request.param is not None:
        path.write_text(json.dumps(request.param), encoding="utf8")
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", path)
    return Settings(SimpleNamespace(tray=False, dump=False, logging_level=40))


def campaign(cid: str, game: dict, *, claimable: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (now + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    benefit = {
        "id": f"benefit-{cid}",
        "name": f"Reward {cid}",
        "distributionType": "DIRECT_ENTITLEMENT",
        "imageAssetURL": "https://example.com/reward.png",
    }
    return {
        "id": cid,
        "name": f"Campaign {cid}",
        "status": "ACTIVE",
        "game": {**game, "boxArtURL": "https://example.com/box-285x380.jpg"},
        "self": {"isAccountConnected": True},
        "accountLinkURL": "https://example.com/connect",
        "startAt": start,
        "endAt": end,
        "allow": {"channels": None, "isEnabled": False},
        "timeBasedDrops": [{
            "id": f"drop-{cid}",
            "name": f"Drop {cid}",
            "benefitEdges": [{"benefit": benefit}],
            "startAt": start,
            "endAt": end,
            "self": {
                "dropInstanceID": f"claim-{cid}" if claimable else None,
                "isClaimed": False,
                "currentMinutesWatched": 60 if claimable else 0,
            },
            "requiredMinutesWatched": 60,
            "preconditionDrops": None,
        }],
    }


class FakeTwitch:
    """Runs the real client until it settles, answering its GQL requests by itself."""

    def __init__(self, settings: Settings, monkeypatch, *, games_in_list: bool = True):
        self.details: list[str] = []
        self.claimed: list[str] = []
        self.games_in_list = games_in_list
        self.in_progress = [
            campaign("rust-1", RUST, claimable=True), campaign("other-1", OTHER, claimable=True)
        ]
        self.available = {
            c["id"]: c for c in (campaign("rust-2", RUST), campaign("other-2", OTHER))
        }
        monkeypatch.setattr(twitch, "GUIManager", MagicMock())
        self.client = client = twitch.Twitch(settings)
        client.gui.inv.add_campaign = AsyncMock()
        client.gui.close_requested = False
        client.gui.channels.get_selection.return_value = None
        client.websocket = MagicMock(start=AsyncMock(), stop=AsyncMock())
        client.get_auth = AsyncMock(return_value=SimpleNamespace(user_id=1))
        client.get_live_streams = AsyncMock(return_value=[])
        client.gql_request = self.gql_request

    async def gql_request(self, ops):
        if isinstance(ops, list):
            return [await self.gql_request(op) for op in ops]
        name, variables = ops["operationName"], ops.get("variables", {})
        if name == "Inventory":
            return {"data": {"currentUser": {"inventory": {
                "dropCampaignsInProgress": self.in_progress, "gameEventDrops": [],
            }}}}
        elif name == "ViewerDropsDashboard":
            keys = ["id", "name", "status"] + ["game"] * self.games_in_list
            return {"data": {"currentUser": {"dropCampaigns": [
                {k: c[k] for k in keys} for c in self.available.values()
            ]}}}
        elif name == "DropCampaignDetails":
            self.details.append(variables["dropID"])
            return {"data": {"user": {"dropCampaign": self.available[variables["dropID"]]}}}
        elif name == "DropsPage_ClaimDropRewards":
            self.claimed.append(variables["input"]["dropInstanceID"])
            return {"data": {"claimDropRewards": {"status": "ELIGIBLE_FOR_ALL"}}}
        raise AssertionError(f"Unexpected request: {name}")

    def run(self) -> None:
        async def main():
            # the client goes idle at the end, because there's never a channel to watch
            # NOTE: its state can't be used to tell, because it's also idle before it starts
            idle = asyncio.Event()
            self.client.gui.tray.change_icon.side_effect = (
                lambda icon: idle.set() if icon == "idle" else None
            )
            task = asyncio.create_task(self.client._run())
            waiter = asyncio.create_task(idle.wait())
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
            waiter.cancel()
            self.client.change_state(State.EXIT)
            await task
            for leftover in (self.client._watching_task, self.client._mnt_task):
                if leftover is not None:
                    leftover.cancel()

        asyncio.run(asyncio.wait_for(main(), timeout=10))


def test_it_is_always_japanese():
    _.set_language(LANGUAGE)
    try:
        assert _("gui", "tabs", "settings") == "設定"
    finally:
        _.set_language("English")
    # main.py can't be started here. It doesn't matter what an older version has saved.
    source = Path(updates.__file__).parents[1].joinpath("main.py").read_text(encoding="utf8")
    assert "_.set_language(LANGUAGE)" in source and "settings.language" not in source


def test_only_rust_is_fetched_mined_and_claimed(settings, monkeypatch):
    fake = FakeTwitch(settings, monkeypatch)
    fake.run()
    assert {c.id for c in fake.client.inventory} == {"rust-1", "rust-2"}
    assert [g.name for g in fake.client.wanted_games] == ["Rust"]
    assert fake.details == ["rust-2"]
    assert fake.claimed == ["claim-rust-1"]


def test_only_rust_is_left_when_the_list_has_no_games(settings, monkeypatch):
    # there's no proof that the list always includes them, so the details have to decide too
    fake = FakeTwitch(settings, monkeypatch, games_in_list=False)
    fake.run()
    assert {c.id for c in fake.client.inventory} == {"rust-1", "rust-2"}
    assert fake.claimed == ["claim-rust-1"]


def test_other_games_are_left_for_the_user(settings, monkeypatch, caplog):
    fake = FakeTwitch(settings, monkeypatch)
    fake.run()
    fake.client.change_state = MagicMock()
    caplog.clear()
    claim = {"drop_id": "drop-other-1", "drop_instance_id": "claim-other-1"}
    reminder = {"id": "reminder-1", "type": "user_drop_reward_reminder_notification"}

    async def main():
        await fake.client.process_drops(1, {"type": "drop-claim", "data": claim})
        # deleting the reminder would fail here, as an unexpected request
        await fake.client.process_notifications(
            1, {"type": "create-notification", "data": {"notification": reminder}}
        )

    asyncio.run(main())
    assert fake.claimed == ["claim-rust-1"]
    # it's nothing to worry the user with, but it can still be a drop for Rust
    assert not caplog.records
    fake.client.change_state.assert_called_once_with(State.INVENTORY_FETCH)


@pytest.mark.parametrize("language", ["English", "日本語"])
def test_help_does_not_mention_the_removed_settings(language):
    _.set_language(language)
    try:
        text = _("gui", "help", "getting_started_text")
        removed = [_("gui", "settings", key) for key in ("priority", "exclude")]
        reload = _("gui", "settings", "reload")
    finally:
        _.set_language("English")
    assert reload in text
    assert not [name for name in removed if name.lower() in text.lower()]


def shown_texts(widget) -> list[str]:
    texts = []
    if widget.winfo_ismapped():
        if "text" in widget.keys():
            texts.append(str(widget.cget("text")))
        for child in widget.winfo_children():
            texts.extend(shown_texts(child))
    return texts


@pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="needs a display"
)
def test_game_selection_is_not_shown(settings):
    async def main() -> tuple[list[str], list[str], bool]:
        manager = gui.GUIManager(MagicMock(settings=settings))
        root = manager._root
        try:
            root.deiconify()
            texts = []
            for page, *_rest in manager.tabs._pages[1:3]:
                manager.tabs.show(page)
                root.update()
                texts.append(shown_texts(page))
            return texts[0], texts[1], bool(manager.inv._filters["not_linked"].get())
        finally:
            root.destroy()

    inventory, options, not_linked = asyncio.run(main())
    # these two prove that the tabs have been read at all
    assert _("gui", "inventory", "filter", "upcoming") in inventory
    assert _("gui", "settings", "general", "dark_mode").strip().rstrip(':：') in options
    assert _("gui", "inventory", "filter", "excluded") not in inventory
    assert _("gui", "settings", "priority") not in options
    assert _("gui", "settings", "exclude") not in options
    assert _("gui", "settings", "general", "priority_mode") not in options
    # linking the account is the first thing to do, so those campaigns can't be hidden
    assert not_linked
