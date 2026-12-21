"""Integrace PID Odjezdy — odjezdová tabule PID z Golemio API."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_API_TOKEN,
    CONF_DESTINATION_NAME,
    CONF_ENTRY_TYPE,
    CONF_TIMETABLE,
    DOMAIN,
    ENTRY_TYPE_ROUTE,
    PLATFORMS,
)
from .coordinator import PidCoordinator, PidTimetableCoordinator
from .golemio_client import GolemioAuthError, GolemioClient

_LOGGER = logging.getLogger(__name__)


def _is_route(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROUTE


def _platforms(entry: ConfigEntry) -> list[Platform]:
    # Trasa má jen senzory jízdního řádu, ne živou tabuli ani stav API.
    return [Platform.SENSOR] if _is_route(entry) else PLATFORMS


def _start_timetable(hass: HomeAssistant, entry: ConfigEntry, client, config) -> PidTimetableCoordinator:
    timetable = PidTimetableCoordinator(hass, client, config)
    # Prvotní stažení týdne trvá desítky sekund — neblokuj start HA,
    # senzory se naplní, jakmile doběhne.
    entry.async_create_background_task(
        hass, timetable.async_refresh(), f"{DOMAIN}_timetable_first_refresh"
    )
    return timetable


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    config = {**entry.data, **entry.options}
    session = async_get_clientsession(hass)
    client = GolemioClient(session, config[CONF_API_TOKEN])

    if _is_route(entry):
        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
            "timetable": _start_timetable(hass, entry, client, config)
        }
        await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
        return True

    coordinator = PidCoordinator(hass, client, config)

    try:
        await coordinator.async_config_entry_first_refresh()
    except GolemioAuthError as err:
        raise ConfigEntryAuthFailed from err

    data: dict = {"board": coordinator}
    # Jízdní řád: zapnutý přepínačem, nebo implicitně zadaným cílem.
    if config.get(CONF_TIMETABLE) or (config.get(CONF_DESTINATION_NAME) or "").strip():
        data["timetable"] = _start_timetable(hass, entry, client, config)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = data
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(entry))
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, _platforms(entry))
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
