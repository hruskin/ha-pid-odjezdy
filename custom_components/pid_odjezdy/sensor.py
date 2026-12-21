"""Senzory — odjezdová tabule (souhrnný senzor) a výluky/infotexty."""
from __future__ import annotations

from datetime import datetime, timezone

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from homeassistant.util import dt as dt_util

from .const import DOMAIN, TIMETABLE_MAX_ROWS, TIMETABLE_PREVIEW
from .coordinator import PidCoordinator, PidTimetableCoordinator
from .golemio_client import Departure
from .timetable import TZ, ScheduledDeparture, compact_week


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator: PidCoordinator | None = data.get("board")
    entities: list[SensorEntity] = []
    if coordinator is not None:
        device = _device_info(coordinator, entry.entry_id)
        entities += [
            PidBoardSensor(coordinator, entry.entry_id),
            PidInfotextSensor(coordinator, entry.entry_id),
        ]
    timetable: PidTimetableCoordinator | None = data.get("timetable")
    if timetable is not None:
        if coordinator is None:
            device = _route_device_info(timetable, entry)
        entities.append(
            PidTimetableSensor(timetable, device, entry.entry_id, back=False)
        )
        if timetable.both_directions:
            entities.append(
                PidTimetableSensor(timetable, device, entry.entry_id, back=True)
            )
    async_add_entities(entities)


def _device_info(coordinator: PidCoordinator, entry_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=f"Odjezdová tabule {coordinator.stop_name}",
        manufacturer="Golemio / PID",
        model="Departure board",
        configuration_url="https://api.golemio.cz/pid/docs/openapi/",
    )


def _route_device_info(timetable: PidTimetableCoordinator, entry: ConfigEntry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"Trasa {entry.title}",
        manufacturer="Golemio / PID",
        model="Timetable",
        configuration_url="https://api.golemio.cz/pid/docs/openapi/",
    )


def _departure_dict(dep: Departure) -> dict:
    now = datetime.now(timezone.utc)
    ts = dep.predicted or dep.scheduled
    minutes = round((ts - now).total_seconds() / 60) if ts else None
    return {
        "route": dep.route,
        "type": dep.route_type,
        "headsign": dep.headsign,
        "scheduled": dep.scheduled.isoformat() if dep.scheduled else None,
        "predicted": dep.predicted.isoformat() if dep.predicted else None,
        "minutes": minutes,
        "delay_min": dep.delay_min,
        "delay_available": dep.delay_available,
        "platform": dep.platform,
        "air_conditioned": dep.air_conditioned,
        "wheelchair_accessible": dep.wheelchair_accessible,
        "canceled": dep.canceled,
        "at_stop": dep.at_stop,
        "last_stop": dep.last_stop,
        "train_number": dep.train_number,
        "display": dep.display,
    }


class PidBoardSensor(CoordinatorEntity[PidCoordinator], SensorEntity):
    """Stav = čas nejbližšího odjezdu, atribut `departures` = celá tabule."""

    _attr_has_entity_name = True
    _attr_translation_key = "board"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:bus-clock"

    def __init__(self, coordinator: PidCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_board"
        self._attr_device_info = _device_info(coordinator, entry_id)

    @property
    def native_value(self) -> datetime | None:
        deps = self.coordinator.data.departures if self.coordinator.data else []
        if not deps:
            return None
        first = deps[0]
        return first.predicted or first.scheduled

    @property
    def extra_state_attributes(self) -> dict:
        board = self.coordinator.data
        if not board:
            return {}
        deps = board.departures
        first = deps[0] if deps else None
        return {
            "stop_name": board.stop_name,
            "platforms": board.platforms,
            "departures_count": len(deps),
            "next_route": first.route if first else None,
            "next_headsign": first.headsign if first else None,
            "next_display": first.display if first else None,
            "updated_at": board.fetched_at.isoformat() if board.fetched_at else None,
            "departures": [_departure_dict(d) for d in deps],
        }


class PidInfotextSensor(CoordinatorEntity[PidCoordinator], SensorEntity):
    """Stav = počet aktivních výluk/infotextů pro zastávku."""

    _attr_has_entity_name = True
    _attr_translation_key = "infotexts"
    _attr_icon = "mdi:alert-circle-outline"

    def __init__(self, coordinator: PidCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_infotexts"
        self._attr_device_info = _device_info(coordinator, entry_id)

    @property
    def native_value(self) -> int:
        board = self.coordinator.data
        return len(board.infotexts) if board else 0

    @property
    def extra_state_attributes(self) -> dict:
        board = self.coordinator.data
        if not board:
            return {}
        return {
            "infotexts": [
                {
                    "text": i.text,
                    "valid_from": i.valid_from.isoformat() if i.valid_from else None,
                    "valid_to": i.valid_to.isoformat() if i.valid_to else None,
                }
                for i in board.infotexts
            ],
        }


def _scheduled_dict(dep: ScheduledDeparture) -> dict:
    local = dep.departure.astimezone(TZ)
    return {
        "route": dep.route,
        "type": dep.route_type,
        "headsign": dep.headsign,
        "departure": dep.departure.isoformat(),
        "arrival": dep.arrival.isoformat() if dep.arrival else None,
        "travel_min": dep.travel_min,
        "platform": dep.platform,
        "display": local.strftime("%H:%M"),
    }


class PidTimetableSensor(CoordinatorEntity[PidTimetableCoordinator], SensorEntity):
    """Statický jízdní řád A -> B (nebo zpět B -> A).

    Stav = plánovaný čas dalšího odjezdu, `departures` = nejbližší spoje,
    `timetable` = celé období po dnech. Velké atributy se neukládají do
    recorderu.
    """

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:timetable"
    _unrecorded_attributes = frozenset({"departures", "timetable"})

    def __init__(
        self,
        coordinator: PidTimetableCoordinator,
        device: DeviceInfo,
        entry_id: str,
        *,
        back: bool,
    ) -> None:
        super().__init__(coordinator)
        self._back = back
        self._attr_translation_key = "timetable_back" if back else "timetable"
        self._attr_unique_id = f"{entry_id}_{self._attr_translation_key}"
        self._attr_device_info = device

    def _all(self) -> list[ScheduledDeparture]:
        data = self.coordinator.data
        if not data:
            return []
        return data.back if self._back else data.there

    def _upcoming(self) -> list[ScheduledDeparture]:
        now = dt_util.utcnow()
        return [d for d in self._all() if d.departure >= now]

    @property
    def native_value(self) -> datetime | None:
        upcoming = self._upcoming()
        return upcoming[0].departure if upcoming else None

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        if not data:
            return {}
        origin, dest = data.origin, data.destination
        if self._back:
            origin, dest = dest, origin
        upcoming = self._upcoming()
        first = upcoming[0] if upcoming else None
        rows = self._all()
        truncated = len(rows) > TIMETABLE_MAX_ROWS
        return {
            "from": origin,
            "to": dest,
            "next_route": first.route if first else None,
            "next_headsign": first.headsign if first else None,
            "next_arrival": (
                first.arrival.isoformat() if first and first.arrival else None
            ),
            "departures_count": len(rows),
            "updated_at": data.fetched_at.isoformat() if data.fetched_at else None,
            "departures": [_scheduled_dict(d) for d in upcoming[:TIMETABLE_PREVIEW]],
            "timetable": compact_week(
                rows[:TIMETABLE_MAX_ROWS], with_arrival=dest is not None
            ),
            "timetable_truncated": truncated,
        }
