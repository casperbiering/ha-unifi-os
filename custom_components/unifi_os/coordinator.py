"""Data update coordinator for UniFi OS."""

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
from .const import (
    DEFAULT_PORT,
    DOMAIN,
    INSTALL_POLL_GRACE,
    INSTALL_SCAN_INTERVAL,
    LOGGER,
    SCAN_INTERVAL,
)
from .errors import AuthenticationRequired, CannotConnect
from .models import UnifiOsSystem, parse_system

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
            raise UpdateFailed("Unable to reach UniFi OS") from err

        try:
            system = parse_system(raw)
        except (KeyError, ValueError, TypeError) as err:
            raise UpdateFailed("Unexpected UniFi OS system payload") from err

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

    def _set_poll_interval(self, system: UnifiOsSystem) -> None:
        """Poll quickly during an install and briefly after one is accepted."""
        now = dt_util.utcnow()
        for app in system.apps:
            if app.in_progress:
                self._fast_until.pop(app.name, None)
        self._fast_until = {
            app_name: deadline
            for app_name, deadline in self._fast_until.items()
            if deadline > now
        }
        if any(app.in_progress for app in system.apps) or self._fast_until:
            self.update_interval = INSTALL_SCAN_INTERVAL
            return
        self.update_interval = SCAN_INTERVAL
