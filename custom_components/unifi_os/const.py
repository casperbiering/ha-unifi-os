"""Constants for the UniFi OS integration."""

import logging
from datetime import timedelta

from homeassistant.const import Platform

LOGGER = logging.getLogger(__package__)
DOMAIN = "unifi_os"

PLATFORMS = [Platform.UPDATE]

SCAN_INTERVAL = timedelta(minutes=30)
INSTALL_SCAN_INTERVAL = timedelta(seconds=10)
INSTALL_POLL_GRACE = timedelta(minutes=5)

DEFAULT_PORT = 443
DEFAULT_VERIFY_SSL = False

ATTR_MANUFACTURER = "Ubiquiti"

APP_TITLES = {
    "access": "UniFi Access Application",
    "connect": "UniFi Connect Application",
    "innerspace": "UniFi Innerspace Application",
    "network": "UniFi Network Application",
    "protect": "UniFi Protect Application",
    "talk": "UniFi Talk Application",
}

FIRMWARE_STATUS_UPDATE_AVAILABLE = "updateAvailable"
UPDATE_STATE_NOT_STARTED = "NOT_STARTED"
INSTALL_STATE_INSTALLED = "installed"
APP_INSTALL_IN_PROGRESS = frozenset({"updatePending", "updating"})
PROGRESS_IN_PROGRESS = frozenset(
    {"downloading", "download", "installing", "updating", "in_progress"}
)
PROGRESS_DOWNLOADING = frozenset({"downloading", "download"})
PROGRESS_DONE = "done"
