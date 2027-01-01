"""Data update coordinator for UniFi OS."""

from dataclasses import replace
from datetime import datetime

import aiounifi
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import async_get_system
from .api import async_install_app as request_app_install
from .api import async_install_firmware as request_firmware_install
from .const import (
    DEFAULT_PORT,
    DOMAIN,
    INSTALL_POLL_GRACE,
    INSTALL_SCAN_INTERVAL,
    LOGGER,
    PROGRESS_DONE,
    SCAN_INTERVAL,
)
from .errors import AuthenticationRequired, CannotConnect
from .models import UnifiAppInfo, UnifiOsSystem, parse_system

type UnifiOsConfigEntry = ConfigEntry[UnifiOsCoordinator]


class UnifiOsCoordinator(DataUpdateCoordinator[UnifiOsSystem]):
    """Poll GET /api/system for OS and application updates."""

    config_entry: UnifiOsConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: UnifiOsConfigEntry,
        api: aiounifi.Controller,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.api = api
        self._fast_until: dict[str, datetime] = {}
        self._firmware_fast_until: datetime | None = None
        self._app_hold_until: datetime | None = None

    @property
    def configuration_url(self) -> str:
        """Return the local UniFi OS configuration URL."""
        host: str = self.config_entry.data[CONF_HOST]
        port: int = self.config_entry.data[CONF_PORT]
        if port == DEFAULT_PORT:
            return f"https://{host}"
        return f"https://{host}:{port}"

    async def _async_update_data(self) -> UnifiOsSystem:
        """Fetch and parse the system payload."""
        try:
            raw = await async_get_system(self.api)
        except AuthenticationRequired as err:
            raise ConfigEntryAuthFailed from err
        except CannotConnect as err:
            if (system := self._firmware_busy_snapshot()) is not None:
                return system
            raise UpdateFailed("Unable to reach UniFi OS") from err

        try:
            system = parse_system(raw)
        except (KeyError, ValueError, TypeError) as err:
            raise UpdateFailed("Unexpected UniFi OS system payload") from err

        system = self._continue_firmware_install(system)
        system = self._retain_apps_after_firmware(system)
        self._set_poll_interval(system)
        return system

    async def async_install_app(self, name: str) -> None:
        """Install an application, then poll quickly while it is in progress."""
        try:
            await request_app_install(self.api, name)
        except AuthenticationRequired:
            self.config_entry.async_start_reauth(self.hass)
            raise
        self._fast_until[name] = dt_util.utcnow() + INSTALL_POLL_GRACE
        self.update_interval = INSTALL_SCAN_INTERVAL
        await self.async_refresh()

    async def async_install_firmware(self) -> None:
        """Install UniFi OS firmware, then poll quickly while it is in progress."""
        try:
            await request_firmware_install(self.api)
        except AuthenticationRequired:
            self.config_entry.async_start_reauth(self.hass)
            raise
        self._firmware_fast_until = dt_util.utcnow() + INSTALL_POLL_GRACE
        self.update_interval = INSTALL_SCAN_INTERVAL
        await self.async_refresh()

    def _continue_firmware_install(self, system: UnifiOsSystem) -> UnifiOsSystem:
        """Keep firmware in progress across the gap after download finishes."""
        previous = self.data
        if (
            previous is None
            or not previous.os.in_progress
            or system.os.in_progress
            or system.os.firmware != previous.os.firmware
            or system.os.progress_state != PROGRESS_DONE
        ):
            return system
        return UnifiOsSystem(
            os=replace(system.os, in_progress=True, update_progress=None),
            apps=system.apps,
        )

    def _retain_apps_after_firmware(self, system: UnifiOsSystem) -> UnifiOsSystem:
        """Keep the last app versions if UniFi reports an older bundled build."""
        previous = self.data
        now = dt_util.utcnow()
        if previous is not None and previous.os.firmware != system.os.firmware:
            self._app_hold_until = now + INSTALL_POLL_GRACE
        if self._app_hold_until is not None and self._app_hold_until <= now:
            self._app_hold_until = None
        if previous is None or self._app_hold_until is None:
            return system

        held: list[UnifiAppInfo] = []
        holding = False
        previous_apps = {app.name: app for app in previous.apps}
        for app in system.apps:
            old = previous_apps.get(app.name)
            if old is not None and _version_lower(app.version, old.version):
                held.append(old)
                holding = True
            else:
                held.append(app)
        if not holding:
            self._app_hold_until = None
            return system
        return UnifiOsSystem(os=system.os, apps=tuple(held))

    def _firmware_busy_snapshot(self) -> UnifiOsSystem | None:
        """Keep the last snapshot while a firmware install is underway."""
        if self.data is None:
            return None
        if self._app_hold_active() and not self._firmware_watch_active():
            self.update_interval = INSTALL_SCAN_INTERVAL
            return self.data
        if not self._firmware_watch_active():
            return None
        self.update_interval = INSTALL_SCAN_INTERVAL
        if self.data.os.in_progress:
            return self.data
        return UnifiOsSystem(
            os=replace(self.data.os, in_progress=True, update_progress=None),
            apps=self.data.apps,
        )

    def _firmware_watch_active(self) -> bool:
        """Return whether firmware install polling should survive a failed refresh."""
        if self.data is not None and self.data.os.in_progress:
            return True
        return (
            self._firmware_fast_until is not None
            and self._firmware_fast_until > dt_util.utcnow()
        )

    def _app_hold_active(self) -> bool:
        """Return whether older bundled app versions should still be ignored."""
        return (
            self._app_hold_until is not None and self._app_hold_until > dt_util.utcnow()
        )

    def _set_poll_interval(self, system: UnifiOsSystem) -> None:
        """Poll quickly during an install and briefly after one is accepted."""
        now = dt_util.utcnow()
        for app in system.apps:
            if app.in_progress:
                self._fast_until.pop(app.name, None)
        if system.os.in_progress:
            self._firmware_fast_until = None
        self._fast_until = {
            app_name: deadline
            for app_name, deadline in self._fast_until.items()
            if deadline > now
        }
        if self._firmware_fast_until is not None and self._firmware_fast_until <= now:
            self._firmware_fast_until = None
        if (
            system.os.in_progress
            or any(app.in_progress for app in system.apps)
            or self._fast_until
            or self._firmware_fast_until is not None
            or self._app_hold_active()
        ):
            self.update_interval = INSTALL_SCAN_INTERVAL
            return
        self.update_interval = SCAN_INTERVAL


def _version_lower(current: str, previous: str) -> bool:
    """Return whether current is an older dotted version than previous."""
    try:
        return tuple(int(part) for part in current.split(".")) < tuple(
            int(part) for part in previous.split(".")
        )
    except ValueError:
        return False
