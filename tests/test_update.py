"""Test UniFi OS update entities."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.components.update import (
    ATTR_IN_PROGRESS,
    ATTR_INSTALLED_VERSION,
    ATTR_LATEST_VERSION,
    ATTR_UPDATE_PERCENTAGE,
    SERVICE_INSTALL,
    UpdateEntityFeature,
)
from homeassistant.components.update import (
    DOMAIN as UPDATE_DOMAIN,
)
from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.unifi_os.errors import (
    AuthenticationRequired,
    InstallFailed,
    InstallForbidden,
)

from .conftest import CONSOLE_MAC, DEFAULT_HOST, DEFAULT_PORT, DOMAIN

OS_ENTITY = "update.udm_se_firmware"
NETWORK_ENTITY = "update.udm_se_unifi_network_application"
PROTECT_ENTITY = "update.udm_se_unifi_protect_application"

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


@pytest.mark.usefixtures("init_integration")
async def test_update_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test UniFi OS is current, Network has an update, and Protect is absent."""
    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.state == STATE_OFF
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.1.31"
    assert os_state.attributes[ATTR_LATEST_VERSION] == "5.1.31"
    assert os_state.attributes["supported_features"] == UpdateEntityFeature.PROGRESS
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.state == STATE_ON
    assert network_state.attributes[ATTR_INSTALLED_VERSION] == "10.5.67"
    assert network_state.attributes[ATTR_LATEST_VERSION] == "10.6.101"
    assert network_state.attributes["release_channel"] == "release"
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert network_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert network_state.attributes["supported_features"] == (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )

    assert hass.states.get(PROTECT_ENTITY) is None

    os_entry = entity_registry.async_get(OS_ENTITY)
    assert os_entry is not None
    assert os_entry.unique_id == f"unifi_os-{CONSOLE_MAC}"
    assert os_entry.original_name == "Firmware"
    assert os_entry.entity_category is EntityCategory.CONFIG

    network_entry = entity_registry.async_get(NETWORK_ENTITY)
    assert network_entry is not None
    assert network_entry.unique_id == f"unifi_app-{CONSOLE_MAC}-network"
    assert network_entry.original_name == "UniFi Network Application"
    assert network_entry.entity_category is EntityCategory.CONFIG

    console = device_registry.async_get_device_by_connection(
        (dr.CONNECTION_NETWORK_MAC, CONSOLE_MAC), mock_config_entry.entry_id
    )
    assert console is not None
    assert console.name == "UDM SE"
    assert console.model == "UDMPROSE"
    assert os_entry.device_id == console.id
    assert network_entry.device_id == console.id
    assert entity_registry.async_get(PROTECT_ENTITY) is None
    assert (
        len(
            dr.async_entries_for_config_entry(
                device_registry, mock_config_entry.entry_id
            )
        )
        == 1
    )


@pytest.mark.usefixtures("init_integration")
async def test_update_entities_unavailable(
    hass: HomeAssistant,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test update entities go unavailable when the console cannot be reached."""
    assert hass.states.get(OS_ENTITY).state == STATE_OFF
    assert hass.states.get(NETWORK_ENTITY).state == STATE_ON

    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system_status=500)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=30))
    await hass.async_block_till_done()

    assert hass.states.get(OS_ENTITY).state == STATE_UNAVAILABLE
    assert hass.states.get(NETWORK_ENTITY).state == STATE_UNAVAILABLE


async def test_os_update_available(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    system_payload: dict[str, Any],
) -> None:
    """Test the UniFi OS entity when an OS update is available."""
    console = system_payload["devices"]["unifiOS"][0]
    console["firmwareStatus"] = "updateAvailable"
    system_payload["firmware"]["latest"]["version"] = "v5.2.0+abc123"

    mock_unifi_os_requests(system=system_payload)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.state == STATE_ON
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.1.31"
    assert os_state.attributes[ATTR_LATEST_VERSION] == "5.2.0"
    assert os_state.attributes["supported_features"] == (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    )
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None


async def test_legacy_application_devices_removed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    device_registry: dr.DeviceRegistry,
) -> None:
    """Test leftover per-app service devices are removed on setup."""
    mock_config_entry.add_to_hass(hass)
    leftover = device_registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        entry_type=dr.DeviceEntryType.SERVICE,
        identifiers={(DOMAIN, f"{CONSOLE_MAC}-network")},
        name="UniFi Network Application",
    )
    mock_unifi_os_requests()
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert device_registry.async_get(leftover.id) is None
    assert (
        len(
            dr.async_entries_for_config_entry(
                device_registry, mock_config_entry.entry_id
            )
        )
        == 1
    )


def _install_url() -> str:
    """Return the mocked Network application install URL."""
    return f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/controllers/network/update"


def _install_calls(aioclient_mock: AiohttpClientMocker) -> list[tuple]:
    """Return recorded application install requests."""
    return [
        call
        for call in aioclient_mock.mock_calls
        if call[0].lower() == "post"
        and getattr(call[1], "path", str(call[1])).endswith(
            "/api/controllers/network/update"
        )
    ]


@pytest.mark.parametrize("install_state", ["updating", "updatePending"])
@pytest.mark.usefixtures("init_integration")
async def test_install_application(  # noqa: PLR0917
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
    install_state: str,
) -> None:
    """Test installing Network posts an empty body and follows installState."""
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)

    updating = {
        **system_payload,
        "apps": {
            "controllers": [
                {
                    **system_payload["apps"]["controllers"][0],
                    "installState": install_state,
                },
                system_payload["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    aioclient_mock.post(_install_url(), status=204)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": NETWORK_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    install_calls = _install_calls(aioclient_mock)
    assert len(install_calls) == 1
    assert install_calls[0][2] in (None, b"")
    assert install_calls[0][3]["x-csrf-token"] == "csrf-token"

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is True
    assert network_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)

    settled = {
        **updating,
        "apps": {
            "controllers": [
                {
                    **updating["apps"]["controllers"][0],
                    "installState": "installed",
                    "version": "10.6.101",
                    "updateAvailable": None,
                },
                updating["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert network_state.state == STATE_OFF
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


@pytest.mark.usefixtures("init_integration")
async def test_install_application_forbidden(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test a forbidden install does not mark the entity in progress."""
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    aioclient_mock.post(_install_url(), status=403)

    with pytest.raises(InstallForbidden, match="rejected the update install"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": NETWORK_ENTITY},
            blocking=True,
        )

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    assert login_after == login_before + 1
    assert len(_install_calls(aioclient_mock)) == (login_after - login_before) + 1
    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


@pytest.mark.usefixtures("init_integration")
async def test_install_application_rejected(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test a failed install does not start fast polling."""
    aioclient_mock.post(_install_url(), status=500)

    with pytest.raises(InstallFailed, match="Unable to install"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": NETWORK_ENTITY},
            blocking=True,
        )

    assert len(_install_calls(aioclient_mock)) == 1
    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


@pytest.mark.usefixtures("init_integration")
async def test_install_retries_after_unauthorized(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test one 401 refreshes the session and retries the install."""
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    remaining = {"auth": 1}

    async def side_effect(
        method: str, url: str, data: bytes | None
    ) -> AiohttpClientMockResponse:
        status = 401 if remaining["auth"] else 204
        remaining["auth"] = 0
        return AiohttpClientMockResponse(method=method, url=url, status=status)

    aioclient_mock.post(_install_url(), side_effect=side_effect)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": NETWORK_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    assert login_after == login_before + 1
    assert len(_install_calls(aioclient_mock)) == (login_after - login_before) + 1
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


@pytest.mark.usefixtures("init_integration")
async def test_install_retries_after_forbidden(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test one 403 refreshes the session and retries the install."""
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    remaining = {"auth": 1}

    async def side_effect(
        method: str, url: str, data: bytes | None
    ) -> AiohttpClientMockResponse:
        status = 403 if remaining["auth"] else 204
        remaining["auth"] = 0
        return AiohttpClientMockResponse(method=method, url=url, status=status)

    aioclient_mock.post(_install_url(), side_effect=side_effect)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": NETWORK_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    install_calls = _install_calls(aioclient_mock)
    assert login_after == login_before + 1
    assert len(install_calls) == (login_after - login_before) + 1
    assert install_calls[0][3]["x-csrf-token"] == "csrf-token"
    assert install_calls[1][3]["x-csrf-token"] == "csrf-token"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


@pytest.mark.usefixtures("init_integration")
async def test_install_keeps_fast_poll_before_console_reports(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test a successful install polls quickly before installState changes."""
    aioclient_mock.post(_install_url(), status=204)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": NETWORK_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


@pytest.mark.usefixtures("init_integration")
async def test_application_not_updatable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test an application that cannot be updated has no install action."""
    locked = {
        **system_payload,
        "apps": {
            "controllers": [
                {**system_payload["apps"]["controllers"][0], "updatable": False},
                system_payload["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=locked)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert (
        network_state.attributes["supported_features"] == UpdateEntityFeature.PROGRESS
    )


@pytest.mark.usefixtures("init_integration")
async def test_install_login_timeout(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test a timed-out retry login starts reauthentication."""
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/auth/login",
        exc=TimeoutError(),
    )
    mock_unifi_os_requests()
    aioclient_mock.post(_install_url(), status=401)

    with pytest.raises(AuthenticationRequired, match="login failed"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": NETWORK_ENTITY},
            blocking=True,
        )
    await hass.async_block_till_done()

    reauth_flows = list(mock_config_entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
    assert len(reauth_flows) == 1
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


@pytest.mark.usefixtures("init_integration")
async def test_install_grace_survives_other_app(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test one app finishing does not drop another app's fast poll."""
    network = system_payload["apps"]["controllers"][0]
    protect = {
        "name": "protect",
        "isInstalled": True,
        "version": "6.0.0",
        "updateAvailable": "6.1.0",
        "updatable": True,
        "releaseChannel": "release",
        "installState": "installed",
    }
    both_busy = {
        **system_payload,
        "apps": {
            "controllers": [
                {**network, "installState": "updating"},
                protect,
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=both_busy)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(PROTECT_ENTITY) is not None

    aioclient_mock.post(
        f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/controllers/protect/update",
        status=204,
    )
    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": PROTECT_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    settled = {
        **system_payload,
        "apps": {
            "controllers": [
                {**network, "installState": "installed"},
                protect,
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    protect_state = hass.states.get(PROTECT_ENTITY)
    assert protect_state is not None
    assert protect_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


@pytest.mark.usefixtures("init_integration")
async def test_install_reports_update_progress(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test an installing application publishes UniFi updateProgress."""
    progress = 82
    updating = {
        **system_payload,
        "apps": {
            "controllers": [
                {
                    **system_payload["apps"]["controllers"][0],
                    "installState": "updating",
                    "updateProgress": progress,
                },
                system_payload["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is True
    assert network_state.attributes[ATTR_UPDATE_PERCENTAGE] == progress

    settled = {
        **updating,
        "apps": {
            "controllers": [
                {
                    **updating["apps"]["controllers"][0],
                    "installState": "installed",
                    "version": "10.6.101",
                    "updateAvailable": None,
                    "updateProgress": 100,
                },
                updating["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert network_state.attributes[ATTR_UPDATE_PERCENTAGE] is None


@pytest.mark.parametrize(
    ("install_state", "update_progress", "expected_percentage"),
    [
        ("updatePending", 0, 0),
        ("updating", 100, 100),
        ("updating", "82", None),
        ("updating", 101, None),
    ],
)
@pytest.mark.usefixtures("init_integration")
async def test_install_update_progress_edges(  # noqa: PLR0917
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
    install_state: str,
    update_progress: object,
    expected_percentage: int | None,
) -> None:
    """Test queued, finished, and invalid UniFi updateProgress values."""
    payload = {
        **system_payload,
        "apps": {
            "controllers": [
                {
                    **system_payload["apps"]["controllers"][0],
                    "installState": install_state,
                    "updateProgress": update_progress,
                },
                system_payload["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=payload)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_IN_PROGRESS] is True
    assert network_state.attributes[ATTR_UPDATE_PERCENTAGE] == expected_percentage


def _firmware_url() -> str:
    """Return the mocked UniFi OS firmware install URL."""
    return f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/firmware/update"


def _firmware_calls(aioclient_mock: AiohttpClientMocker) -> list[tuple]:
    """Return recorded UniFi OS firmware install requests."""
    return [
        call
        for call in aioclient_mock.mock_calls
        if call[0].lower() == "post"
        and getattr(call[1], "path", str(call[1])).endswith("/api/firmware/update")
    ]


def _firmware_available(system_payload: dict[str, Any]) -> dict[str, Any]:
    """Return a system payload that offers a UniFi OS firmware update."""
    console = {
        **system_payload["devices"]["unifiOS"][0],
        "firmwareStatus": "updateAvailable",
    }
    return {
        **system_payload,
        "devices": {"unifiOS": [console]},
        "firmware": {
            **system_payload["firmware"],
            "latest": {
                **system_payload["firmware"]["latest"],
                "version": "v5.2.0+abc123",
            },
        },
    }


async def _setup_firmware_update(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    system_payload: dict[str, Any],
) -> dict[str, Any]:
    """Set up the integration with a UniFi OS firmware update available."""
    available = _firmware_available(system_payload)
    mock_unifi_os_requests(system=available)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return available


async def test_install_firmware(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test installing firmware posts persistFullData and follows progress."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    progress = 41
    updating = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": progress, "state": "downloading"},
            "update": {"state": "DOWNLOADING"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    aioclient_mock.post(_firmware_url(), status=200)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    firmware_calls = _firmware_calls(aioclient_mock)
    assert len(firmware_calls) == 1
    assert firmware_calls[0][2] == {"persistFullData": True}
    assert firmware_calls[0][3]["x-csrf-token"] == "csrf-token"

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] == progress
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)

    settled = {
        **available,
        "devices": {
            "unifiOS": [
                {
                    **available["devices"]["unifiOS"][0],
                    "firmware": "5.2.0",
                    "firmwareStatus": "upToDate",
                }
            ]
        },
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 100, "state": "done"},
            "update": {"state": "NOT_STARTED"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert os_state.state == STATE_OFF
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


async def test_install_firmware_forbidden(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a forbidden firmware install does not mark the entity in progress."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    aioclient_mock.post(_firmware_url(), status=403)

    with pytest.raises(InstallForbidden, match="rejected the update install"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": OS_ENTITY},
            blocking=True,
        )

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    firmware_calls = _firmware_calls(aioclient_mock)
    assert login_after == login_before + 1
    assert len(firmware_calls) == (login_after - login_before) + 1
    assert firmware_calls[0][3]["x-csrf-token"] == "csrf-token"
    assert firmware_calls[1][3]["x-csrf-token"] == "csrf-token"
    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


async def test_install_firmware_login_timeout(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a timed-out firmware retry login starts reauthentication."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/auth/login",
        exc=TimeoutError(),
    )
    mock_unifi_os_requests(system=_firmware_available(system_payload))
    aioclient_mock.post(_firmware_url(), status=401)

    with pytest.raises(AuthenticationRequired, match="login failed"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": OS_ENTITY},
            blocking=True,
        )
    await hass.async_block_till_done()

    reauth_flows = list(mock_config_entry.async_get_active_flows(hass, {SOURCE_REAUTH}))
    assert len(reauth_flows) == 1
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


async def test_firmware_install_survives_reboot_gap(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a failed poll during firmware install keeps the last snapshot."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.post(_firmware_url(), status=200)
    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=available, system_status=500)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.state != STATE_UNAVAILABLE
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.1.31"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_firmware_install_survives_html_system_response(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test an HTML system response during firmware install keeps the snapshot."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.post(_firmware_url(), status=200)
    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"https://{DEFAULT_HOST}:{DEFAULT_PORT}/api/system",
        status=200,
        text="<html>UniFi OS</html>",
        headers={"content-type": "text/html"},
    )
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.state != STATE_UNAVAILABLE
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_install_firmware_keeps_fast_poll_before_console_reports(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a successful firmware install polls quickly before progress appears."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.post(_firmware_url(), status=200)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


@pytest.mark.parametrize(
    ("progress_state", "update_state", "progress", "expected_percentage"),
    [
        ("downloading", "NOT_STARTED", 0, 0),
        ("installing", "INSTALLING", 100, None),
        ("done", "IN_PROGRESS", 100, None),
        ("downloading", "DOWNLOADING", "41", None),
        ("downloading", "DOWNLOADING", 101, None),
    ],
)
async def test_firmware_update_progress_edges(  # noqa: PLR0917
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
    progress_state: str,
    update_state: str,
    progress: object,
    expected_percentage: int | None,
) -> None:
    """Test queued, finished, and invalid UniFi firmware progress values."""
    available = _firmware_available(system_payload)
    payload = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": progress, "state": progress_state},
            "update": {"state": update_state},
        },
    }
    mock_unifi_os_requests(system=payload)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] == expected_percentage
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_install_firmware_rejected(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a failed firmware install does not start fast polling."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.post(_firmware_url(), status=500)

    with pytest.raises(InstallFailed, match="Unable to install"):
        await hass.services.async_call(
            UPDATE_DOMAIN,
            SERVICE_INSTALL,
            {"entity_id": OS_ENTITY},
            blocking=True,
        )

    assert len(_firmware_calls(aioclient_mock)) == 1
    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)


async def test_install_firmware_retries_after_unauthorized(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test one firmware 401 refreshes the session and retries the install."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    remaining = {"auth": 1}

    async def side_effect(
        method: str, url: str, data: bytes | dict[str, bool] | None
    ) -> AiohttpClientMockResponse:
        status = 401 if remaining["auth"] else 200
        remaining["auth"] = 0
        return AiohttpClientMockResponse(method=method, url=url, status=status)

    aioclient_mock.post(_firmware_url(), side_effect=side_effect)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    firmware_calls = _firmware_calls(aioclient_mock)
    assert login_after == login_before + 1
    assert len(firmware_calls) == (login_after - login_before) + 1
    assert firmware_calls[1][2] == {"persistFullData": True}
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_install_firmware_retries_after_forbidden(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test one firmware 403 refreshes the session and retries the install."""
    await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    login_before = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    remaining = {"auth": 1}

    async def side_effect(
        method: str, url: str, data: bytes | dict[str, bool] | None
    ) -> AiohttpClientMockResponse:
        status = 403 if remaining["auth"] else 200
        remaining["auth"] = 0
        return AiohttpClientMockResponse(method=method, url=url, status=status)

    aioclient_mock.post(_firmware_url(), side_effect=side_effect)

    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    login_after = sum(
        "api/auth/login" in str(call[1]) for call in aioclient_mock.mock_calls
    )
    firmware_calls = _firmware_calls(aioclient_mock)
    assert login_after == login_before + 1
    assert len(firmware_calls) == (login_after - login_before) + 1
    assert firmware_calls[0][3]["x-csrf-token"] == "csrf-token"
    assert firmware_calls[1][2] == {"persistFullData": True}
    assert firmware_calls[1][3]["x-csrf-token"] == "csrf-token"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_firmware_reboot_gap_keeps_reported_progress(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a failed poll keeps firmware progress already reported by UniFi."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    progress = 41
    updating = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": progress, "state": "downloading"},
            "update": {"state": "DOWNLOADING"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] == progress

    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating, system_status=500)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.state != STATE_UNAVAILABLE
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] == progress
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.1.31"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_firmware_progress_keeps_fast_poll_after_app_finishes(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test firmware progress keeps the fast poll after an application finishes."""
    available = _firmware_available(system_payload)
    progress = 41
    firmware_busy = {
        **available,
        "apps": {
            "controllers": [
                {
                    **available["apps"]["controllers"][0],
                    "installState": "updating",
                },
                available["apps"]["controllers"][1],
            ]
        },
        "firmware": {
            **available["firmware"],
            "progress": {"progress": progress, "state": "downloading"},
            "update": {"state": "DOWNLOADING"},
        },
    }
    mock_unifi_os_requests(system=firmware_busy)
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)

    settled_app = {
        **firmware_busy,
        "apps": {
            "controllers": [
                {
                    **firmware_busy["apps"]["controllers"][0],
                    "installState": "installed",
                    "version": "10.6.101",
                    "updateAvailable": None,
                },
                firmware_busy["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled_app)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    network_state = hass.states.get(NETWORK_ENTITY)
    assert os_state is not None
    assert network_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] == progress
    assert network_state.attributes[ATTR_IN_PROGRESS] is False
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_firmware_unavailable_after_install_settles(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a failed poll goes unavailable after a firmware install finishes."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    aioclient_mock.post(_firmware_url(), status=200)
    await hass.services.async_call(
        UPDATE_DOMAIN,
        SERVICE_INSTALL,
        {"entity_id": OS_ENTITY},
        blocking=True,
    )
    await hass.async_block_till_done()

    updating = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 41, "state": "downloading"},
            "update": {"state": "DOWNLOADING"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    settled = {
        **available,
        "devices": {
            "unifiOS": [
                {
                    **available["devices"]["unifiOS"][0],
                    "firmware": "5.2.0",
                    "firmwareStatus": "upToDate",
                }
            ]
        },
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 100, "state": "done"},
            "update": {"state": "NOT_STARTED"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)

    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled, system_status=500)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(OS_ENTITY).state == STATE_UNAVAILABLE
    assert hass.states.get(NETWORK_ENTITY).state == STATE_UNAVAILABLE


async def test_firmware_download_done_gap_stays_in_progress(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test firmware stays in progress after download finishes and before install."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    downloading = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 95, "state": "downloading"},
            "update": {"state": "NOT_STARTED"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=downloading)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    downloaded = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 100, "state": "done"},
            "update": {"state": "NOT_STARTED"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=downloaded)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.1.31"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)

    installing = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 100, "state": "done"},
            "update": {"state": "IN_PROGRESS"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=installing)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    assert os_state is not None
    assert os_state.attributes[ATTR_IN_PROGRESS] is True
    assert os_state.attributes[ATTR_UPDATE_PERCENTAGE] is None
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)


async def test_firmware_reboot_keeps_previous_app_version(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_unifi_os_requests: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
    system_payload: dict[str, Any],
) -> None:
    """Test a firmware reboot keeps the last app version until UniFi recovers it."""
    available = await _setup_firmware_update(
        hass, mock_config_entry, mock_unifi_os_requests, system_payload
    )
    updating = {
        **available,
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 41, "state": "downloading"},
            "update": {"state": "IN_PROGRESS"},
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=updating)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    bundled_network = "10.4.0"
    settled = {
        **available,
        "devices": {
            "unifiOS": [
                {
                    **available["devices"]["unifiOS"][0],
                    "firmware": "5.2.0",
                    "firmwareStatus": "upToDate",
                }
            ]
        },
        "firmware": {
            **available["firmware"],
            "progress": {"progress": 100, "state": "done"},
            "update": {"state": "NOT_STARTED"},
        },
        "apps": {
            "controllers": [
                {
                    **available["apps"]["controllers"][0],
                    "version": bundled_network,
                    "updateAvailable": None,
                },
                available["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    os_state = hass.states.get(OS_ENTITY)
    network_state = hass.states.get(NETWORK_ENTITY)
    assert os_state is not None
    assert network_state is not None
    assert os_state.attributes[ATTR_INSTALLED_VERSION] == "5.2.0"
    assert os_state.attributes[ATTR_IN_PROGRESS] is False
    assert network_state.attributes[ATTR_INSTALLED_VERSION] == "10.5.67"
    assert mock_config_entry.runtime_data.update_interval == timedelta(seconds=10)

    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=settled, system_status=500)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.state != STATE_UNAVAILABLE
    assert network_state.attributes[ATTR_INSTALLED_VERSION] == "10.5.67"

    recovered = {
        **settled,
        "apps": {
            "controllers": [
                {
                    **settled["apps"]["controllers"][0],
                    "version": "10.5.67",
                    "updateAvailable": "10.6.101",
                },
                settled["apps"]["controllers"][1],
            ]
        },
    }
    aioclient_mock.clear_requests()
    mock_unifi_os_requests(system=recovered)
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    network_state = hass.states.get(NETWORK_ENTITY)
    assert network_state is not None
    assert network_state.attributes[ATTR_INSTALLED_VERSION] == "10.5.67"
    assert mock_config_entry.runtime_data.update_interval == timedelta(minutes=30)
