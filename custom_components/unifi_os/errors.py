"""Errors for the UniFi OS integration."""

from homeassistant.exceptions import HomeAssistantError


class UnifiOsError(HomeAssistantError):
    """Base class for UniFi OS exceptions."""


class AuthenticationRequired(UnifiOsError):
    """Authentication failed or session expired."""


class CannotConnect(UnifiOsError):
    """Unable to connect to the UniFi OS console."""


class NotUnifiOs(UnifiOsError):
    """Host is not a UniFi OS console."""


class InstallForbidden(UnifiOsError):
    """UniFi OS rejected an update install with HTTP 403."""


class InstallFailed(UnifiOsError):
    """UniFi OS rejected an application install."""
