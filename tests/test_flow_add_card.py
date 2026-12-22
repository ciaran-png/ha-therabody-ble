"""The add-card step of the setup dialog, end to end. Dashboards and values are invented."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.therabody_ble.card_setup import NOT_NOW
from custom_components.therabody_ble.const import DOMAIN
from custom_components.therabody_ble.frontend import CARD_TYPE

from .conftest import FakeBluetooth, make_service_info
from .test_card_setup import _FakeDashboard, _FakeLovelace
from .test_repository_hygiene import FakeGogglesGattClient

ROOT = Path(__file__).resolve().parent.parent
OTHER = {"type": "markdown", "content": "keep me"}


@pytest.fixture
def dashboards(hass: HomeAssistant) -> dict[str | None, _FakeDashboard]:
    boards: dict[str | None, _FakeDashboard] = {
        None: _FakeDashboard({"views": [{"title": "Home", "cards": [OTHER]}]}),
    }
    yaml_board = _FakeDashboard({"views": [{"cards": []}]})
    yaml_board.mode = "yaml"
    boards["yaml-board"] = yaml_board
    hass.data["lovelace"] = _FakeLovelace(boards)
    return boards


@pytest.fixture(autouse=True)
def fake_connect() -> Any:
    client = FakeGogglesGattClient()

    async def _fake_establish(*_args: Any, **_kwargs: Any) -> FakeGogglesGattClient:
        client.is_connected = True
        return client

    with patch(
        "custom_components.therabody_ble.coordinator.establish_connection",
        side_effect=_fake_establish,
    ):
        yield


async def _to_add_card(hass: HomeAssistant, fake_bt: FakeBluetooth) -> dict[str, Any]:
    info = make_service_info()
    fake_bt.heard.append(info)
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "bluetooth"}, data=info)
    return await hass.config_entries.flow.async_configure(res["flow_id"], user_input={})


async def test_add_card_form_preselects_main_and_offers_not_now(
    hass: HomeAssistant, fake_bt: FakeBluetooth, dashboards: dict
) -> None:
    form = await _to_add_card(hass, fake_bt)
    assert form["type"] is FlowResultType.FORM and form["step_id"] == "add_card"
    (key,) = form["data_schema"].schema
    assert key.default() == "lovelace"
    config = form["data_schema"].schema[key].config
    assert [o["value"] for o in config["options"]] == ["lovelace", NOT_NOW]
    assert config["translation_key"] == "add_card"


async def test_chosen_dashboard_gets_one_card_at_the_end(
    hass: HomeAssistant, fake_bt: FakeBluetooth, dashboards: dict
) -> None:
    form = await _to_add_card(hass, fake_bt)
    done = await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": "lovelace"})
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["description"] == "ready_card"
    board = dashboards[None]
    assert board.save_calls == 1
    cards = (await board.async_load(False))["views"][0]["cards"]
    assert cards[0] == OTHER and cards[-1]["type"] == CARD_TYPE and len(cards) == 2


async def test_not_now_saves_nothing(
    hass: HomeAssistant, fake_bt: FakeBluetooth, dashboards: dict
) -> None:
    form = await _to_add_card(hass, fake_bt)
    done = await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": NOT_NOW})
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY and done["description"] == "ready"
    assert dashboards[None].save_calls == 0


async def test_second_discovery_of_a_configured_mask_aborts(
    hass: HomeAssistant, fake_bt: FakeBluetooth, dashboards: dict
) -> None:
    form = await _to_add_card(hass, fake_bt)
    await hass.config_entries.flow.async_configure(form["flow_id"], {"dashboard": NOT_NOW})
    await hass.async_block_till_done()
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "bluetooth"}, data=make_service_info()
    )
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"


def test_dialog_copy_states_the_append_only_rule() -> None:
    for path in ("strings.json", "translations/en.json"):
        data = json.loads((ROOT / "custom_components/therabody_ble" / path).read_text())
        text = data["config"]["step"]["add_card"]["description"]
        assert "added at the end of the first view on that dashboard that can hold cards" in text
        assert "nothing else on the dashboard is changed" in text
        assert "If that dashboard already has a card for {name}, nothing is added." in text
        assert "{" not in data["config"]["abort"]["already_configured"]
        assert data["selector"]["add_card"]["options"]["not_now"] == "Not now"
