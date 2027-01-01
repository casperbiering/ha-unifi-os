"""UniFi OS login, GET /api/system, and update installs."""

import asyncio
import ssl
from collections.abc import Awaitable, Callable, Mapping
from http import HTTPStatus
from json import JSONDecodeError
from typing import Any, Literal

import aiounifi
from aiohttp import ClientError, CookieJar
from aiounifi.models.configuration import Configuration
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import aiohttp_client

from .const import LOGGER
from .errors import (
    AuthenticationRequired,
    CannotConnect,
    InstallFailed,
    InstallForbidden,
    NotUnifiOs,
)

_FIRMWARE_INSTALL_BODY = {"persistFullData": True}


async def async_get_controller(
    hass: HomeAssistant,
    config: Mapping[str, Any],
) -> aiounifi.Controller:
    """Create an aiounifi controller and log in."""
    ssl_context: ssl.SSLContext | Literal[False] = False

    if verify_ssl := config.get(CONF_VERIFY_SSL):
        session = aiohttp_client.async_get_clientsession(hass)
        if isinstance(verify_ssl, str):
            ssl_context = ssl.create_default_context(cafile=verify_ssl)
    else:
        session = aiohttp_client.async_create_clientsession(
            hass, verify_ssl=False, cookie_jar=CookieJar(unsafe=True)
        )

    api = aiounifi.Controller(
        Configuration(
            session,
            host=config[CONF_HOST],
            username=config[CONF_USERNAME],
            password=config[CONF_PASSWORD],
            port=config[CONF_PORT],
            site="default",
            ssl_context=ssl_context,
        )
    )

    try:
        async with asyncio.timeout(10):
            await api.login()
    except aiounifi.Unauthorized as err:
        raise AuthenticationRequired from err
    except (
        TimeoutError,
        aiounifi.BadGateway,
        aiounifi.Forbidden,
        aiounifi.ServiceUnavailable,
        aiounifi.RequestError,
        aiounifi.ResponseError,
    ) as err:
        LOGGER.debug("Error connecting to UniFi OS at %s: %s", config[CONF_HOST], err)
        raise CannotConnect from err
    except aiounifi.LoginRequired as err:
        raise AuthenticationRequired from err
    except aiounifi.AiounifiException as err:
        LOGGER.exception("Unknown UniFi OS communication error: %s", err)
        raise AuthenticationRequired from err

    if not api.connectivity.is_unifi_os:
        raise NotUnifiOs

    return api


async def async_get_system(api: aiounifi.Controller) -> dict[str, Any]:
    """Fetch GET /api/system using the authenticated aiounifi session."""
    try:
        return await _request_system(api)
    except AuthenticationRequired:
        await api.login()
        return await _request_system(api)


async def _request_system(api: aiounifi.Controller) -> dict[str, Any]:
    """Perform GET /api/system once."""
    url = f"{api.connectivity.config.url}/api/system"
    try:
        async with api.connectivity.config.session.get(
            url,
            ssl=api.connectivity.config.ssl_context,
            headers=api.connectivity.headers,
        ) as response:
            if response.status == HTTPStatus.UNAUTHORIZED:
                raise AuthenticationRequired
            if response.status >= HTTPStatus.BAD_REQUEST:
                raise CannotConnect
            try:
                payload = await response.json()
            except (JSONDecodeError, ValueError) as err:
                raise CannotConnect from err
            if not isinstance(payload, dict):
                raise CannotConnect
            return payload
    except (TimeoutError, OSError, ClientError) as err:
        raise CannotConnect from err


async def async_install_app(api: aiounifi.Controller, name: str) -> None:
    """Install an application with POST /api/controllers/{name}/update."""
    await _async_install_with_retry(lambda: _request_install_app(api, name), api)


async def async_install_firmware(api: aiounifi.Controller) -> None:
    """Install UniFi OS firmware with POST /api/firmware/update."""
    await _async_install_with_retry(lambda: _request_install_firmware(api), api)


async def _async_install_with_retry(
    request_install: Callable[[], Awaitable[None]],
    api: aiounifi.Controller,
) -> None:
    """Run one install request, then retry once after a bounded re-login."""
    try:
        await request_install()
    except AuthenticationRequired, InstallForbidden:
        try:
            async with asyncio.timeout(10):
                await api.login()
        except (aiounifi.AiounifiException, TimeoutError) as err:
            raise AuthenticationRequired("UniFi OS login failed") from err
        try:
            await request_install()
        except AuthenticationRequired as err:
            raise AuthenticationRequired("UniFi OS login failed") from err
        except InstallForbidden as err:
            raise InstallForbidden("UniFi OS rejected the update install") from err


async def _request_install_app(api: aiounifi.Controller, name: str) -> None:
    """Perform one empty-body application install POST."""
    url = f"{api.connectivity.config.url}/api/controllers/{name}/update"
    await _post_install(api, url, data=b"")


async def _request_install_firmware(api: aiounifi.Controller) -> None:
    """Perform one UniFi OS firmware install POST."""
    url = f"{api.connectivity.config.url}/api/firmware/update"
    await _post_install(api, url, json=_FIRMWARE_INSTALL_BODY)


async def _post_install(
    api: aiounifi.Controller,
    url: str,
    *,
    data: bytes | None = None,
    json: dict[str, bool] | None = None,
) -> None:
    """POST one install request on the UniFi OS root."""
    try:
        async with (
            asyncio.timeout(10),
            api.connectivity.config.session.post(
                url,
                data=data,
                json=json,
                ssl=api.connectivity.config.ssl_context,
                headers=api.connectivity.headers,
            ) as response,
        ):
            if HTTPStatus.OK <= response.status < HTTPStatus.BAD_REQUEST:
                return
            body = (await response.text())[:200]
            LOGGER.warning(
                "UniFi OS install returned %s for %s: %s",
                response.status,
                url,
                body,
            )
            if response.status == HTTPStatus.UNAUTHORIZED:
                raise AuthenticationRequired
            if response.status == HTTPStatus.FORBIDDEN:
                raise InstallForbidden("UniFi OS rejected the update install")
            raise InstallFailed("Unable to install the UniFi update")
    except (TimeoutError, OSError, ClientError) as err:
        raise CannotConnect("Unable to reach UniFi OS") from err
