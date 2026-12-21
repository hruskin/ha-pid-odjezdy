"""Integrace PID Odjezdy — odjezdová tabule PID z Golemio API."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_API_TOKEN,
    CONF_DESTINATION_NAME,
    CONF_TIMETABLE,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import PidCoordinator, PidTimetableCoordinator
from .golemio_client import GolemioAuthError, GolemioClient

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    config = {**entry.data, **entry.options}
    session = async_get_clientsession(hass)
    client = GolemioClient(session, config[CONF_API_TOKEN])
    coordinator = PidCoordinator(hass, client, config)

    try:
        await coordinator.async_config_entry_first_refresh()
    except GolemioAuthError as err:
        raise ConfigEntryAuthFailed from err

    data: dict = {"board": coordinator}
    # Jízdní řád: zapnutý přepínačem, nebo implicitně zadaným cílem.
    if config.get(CONF_TIMETABLE) or (config.get(CONF_DESTINATION_NAME) or "").strip():
        timetable = PidTimetableCoordinator(hass, client, config)
        data["timetable"] = timetable
        # Prvotní stažení týdne trvá desítky sekund — neblokuj start HA,
        # senzory se naplní, jakmile doběhne.
        entry.async_create_background_task(
            hass, timetable.async_refresh(), f"{DOMAIN}_timetable_first_refresh"
        )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = data
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
