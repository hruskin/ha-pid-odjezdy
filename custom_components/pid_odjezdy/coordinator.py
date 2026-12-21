"""DataUpdateCoordinator pro integraci PID Odjezdy."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CANCELED_SKIP,
    CONF_BOTH_DIRECTIONS,
    CONF_DESTINATION_NAME,
    CONF_TIMETABLE_DAYS,
    CONF_CANCELED_MODE,
    CONF_DEPARTURES_COUNT,
    CONF_MINUTES_AFTER,
    CONF_PLATFORM_FILTER,
    CONF_ROUTE_FILTER,
    CONF_SCAN_INTERVAL,
    CONF_STOP_NAME,
    DEFAULT_CANCELED_MODE,
    DEFAULT_DEPARTURES_COUNT,
    DEFAULT_MINUTES_AFTER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMETABLE_DAYS,
    DOMAIN,
    GTFS_REQUEST_PAUSE_S,
    TIMETABLE_REFRESH_S,
)
from .golemio_client import (
    BoardData,
    GolemioClient,
    GolemioAuthError,
    GolemioError,
    GolemioStopNotFound,
    GtfsStop,
)
from .timetable import ScheduledDeparture, build_timetable

_LOGGER = logging.getLogger(__name__)

# Při aktivním filtru linek/nástupiště se stahuje větší okno, aby po
# odfiltrování zbyl plný počet spojů.
FILTER_FETCH_LIMIT = 100


def _split_filter(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


class PidCoordinator(DataUpdateCoordinator[BoardData]):
    def __init__(
        self,
        hass: HomeAssistant,
        client: GolemioClient,
        config: dict,
    ) -> None:
        self.stop_name: str = config[CONF_STOP_NAME]
        self.count: int = config.get(CONF_DEPARTURES_COUNT, DEFAULT_DEPARTURES_COUNT)
        self._minutes_after: int = config.get(CONF_MINUTES_AFTER, DEFAULT_MINUTES_AFTER)
        self._skip_canceled: bool = (
            config.get(CONF_CANCELED_MODE, DEFAULT_CANCELED_MODE) == CANCELED_SKIP
        )
        self._route_filter = _split_filter(config.get(CONF_ROUTE_FILTER))
        self._platform_filter = _split_filter(config.get(CONF_PLATFORM_FILTER))
        self._client = client

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.stop_name}",
            update_interval=timedelta(
                seconds=config.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )

    async def _async_update_data(self) -> BoardData:
        has_filter = bool(self._route_filter or self._platform_filter)
        limit = FILTER_FETCH_LIMIT if has_filter else self.count
        try:
            board = await self._client.fetch_board(
                self.stop_name,
                limit=limit,
                minutes_after=self._minutes_after,
                skip_canceled=self._skip_canceled,
            )
        except GolemioError as err:
            raise UpdateFailed(str(err)) from err

        departures = board.departures
        if self._route_filter:
            departures = [
                d for d in departures
                if d.route and d.route.lower() in self._route_filter
            ]
        if self._platform_filter:
            departures = [
                d for d in departures
                if d.platform and d.platform.lower() in self._platform_filter
            ]
        board.departures = departures[: self.count]
        return board


# --- Statický jízdní řád -------------------------------------------------


@dataclass
class TimetableData:
    origin: str
    destination: str | None
    there: list[ScheduledDeparture] = field(default_factory=list)  # A -> B
    back: list[ScheduledDeparture] = field(default_factory=list)   # B -> A
    first_day: date | None = None
    fetched_at: datetime | None = None


class PidTimetableCoordinator(DataUpdateCoordinator[TimetableData]):
    """Jízdní řád A (-> B) na N dní dopředu z GTFS dat Golemia.

    Každý provozní den se stahuje jednou a drží v cache; pravidelný update
    jen doplní chybějící dny a zahodí prošlé. Ze stejných dat se počítá
    i zpáteční směr B -> A.
    """

    def __init__(self, hass: HomeAssistant, client: GolemioClient, config: dict) -> None:
        self.origin: str = config[CONF_STOP_NAME]
        dest = (config.get(CONF_DESTINATION_NAME) or "").strip()
        self.destination: str | None = dest or None
        self.both_directions: bool = bool(
            self.destination and config.get(CONF_BOTH_DIRECTIONS, False)
        )
        self.days: int = int(config.get(CONF_TIMETABLE_DAYS, DEFAULT_TIMETABLE_DAYS))
        self._client = client
        self._stops_a: list[GtfsStop] | None = None
        self._stops_b: list[GtfsStop] | None = None
        self._routes: dict[str, dict] = {}
        self._routes_day: date | None = None
        # provozní den -> (A->B, B->A)
        self._cache: dict[date, tuple[list[ScheduledDeparture], list[ScheduledDeparture]]] = {}
        self._fetched_at: datetime | None = None
        # Prvotní stažení běží na pozadí desítky sekund; plánovaný update
        # nesmí mezitím stahovat tytéž dny podruhé.
        self._lock = asyncio.Lock()

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{self.origin}_timetable",
            update_interval=timedelta(seconds=TIMETABLE_REFRESH_S),
        )

    async def _get(self, coro):
        """Jeden GTFS dotaz s pauzou; prázdná data (404) = prázdný seznam."""
        try:
            return await coro
        except GolemioStopNotFound:
            return []
        finally:
            await asyncio.sleep(GTFS_REQUEST_PAUSE_S)

    async def _stoptimes(self, stops: list[GtfsStop], day: str) -> list[dict]:
        out: list[dict] = []
        for stop in stops:
            out.extend(await self._get(self._client.fetch_stoptimes(stop.stop_id, day)))
        return out

    async def _fetch_day(self, service_date: date):
        day = service_date.isoformat()
        assert self._stops_a is not None
        st_a = await self._stoptimes(self._stops_a, day)
        st_b = await self._stoptimes(self._stops_b, day) if self._stops_b else None

        # Linku a cíl stačí brát ze sloupků A: každý spoj A<->B jimi projíždí.
        trips: dict[str, dict] = {}
        relevant = {st.get("trip_id") for st in st_a}
        if st_b is not None:
            relevant &= {st.get("trip_id") for st in st_b}
        a_stop_ids = {st.get("stop_id") for st in st_a if st.get("trip_id") in relevant}
        for stop in self._stops_a:
            if stop.stop_id not in a_stop_ids:
                continue  # sloupek bez relevantního spoje, dotaz ušetříme
            for trip in await self._get(self._client.fetch_trips(stop.stop_id, day)):
                if trip.get("trip_id"):
                    trips[trip["trip_id"]] = trip

        plat_a = {s.stop_id: s.platform for s in self._stops_a}
        there = build_timetable(
            service_date, st_a, st_b, trips, self._routes, plat_a,
            origin_name=self.origin,
        )
        back: list[ScheduledDeparture] = []
        if self.both_directions and st_b is not None and self._stops_b:
            plat_b = {s.stop_id: s.platform for s in self._stops_b}
            back = build_timetable(
                service_date, st_b, st_a, trips, self._routes, plat_b,
            )
        _LOGGER.debug(
            "Jízdní řád %s -> %s, %s: stoptimes A %d, B %s, trips %d, "
            "spojů tam %d, zpět %d",
            self.origin, self.destination, day, len(st_a),
            len(st_b) if st_b is not None else "-", len(trips), len(there), len(back),
        )
        return there, back

    async def _async_update_data(self) -> TimetableData:
        async with self._lock:
            return await self._update_locked()

    async def _update_locked(self) -> TimetableData:
        today = dt_util.now().date()
        # Včerejšek kvůli nočním spojům s časem přes 24:00.
        wanted = [today + timedelta(days=i) for i in range(-1, self.days)]
        try:
            if self._stops_a is None:
                self._stops_a = await self._client.fetch_stops_by_name(self.origin)
            if self.destination and self._stops_b is None:
                self._stops_b = await self._client.fetch_stops_by_name(self.destination)
            _LOGGER.debug(
                "Jízdní řád: sloupky A %s, B %s",
                [x.stop_id for x in self._stops_a],
                [x.stop_id for x in self._stops_b or []],
            )
            missing = [d for d in wanted if d not in self._cache]
            if missing and self._routes_day != today:
                self._routes = {
                    r["route_id"]: r
                    for r in await self._client.fetch_routes()
                    if r.get("route_id")
                }
                self._routes_day = today
            for service_date in missing:
                self._cache[service_date] = await self._fetch_day(service_date)
                self._fetched_at = dt_util.utcnow()
        except GolemioAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except GolemioError as err:
            if not self._cache:
                raise UpdateFailed(str(err)) from err
            # Část týdne už máme — ukaž ji a zkus doplnit příště.
            _LOGGER.warning("Jízdní řád %s: nepodařilo se doplnit dny: %s", self.origin, err)

        for old in [d for d in self._cache if d not in wanted]:
            del self._cache[old]

        start = dt_util.start_of_local_day()
        end = start + timedelta(days=self.days)
        there = sorted(
            (d for v in self._cache.values() for d in v[0] if start <= d.departure < end),
            key=lambda d: d.departure,
        )
        back = sorted(
            (d for v in self._cache.values() for d in v[1] if start <= d.departure < end),
            key=lambda d: d.departure,
        )
        return TimetableData(
            origin=self.origin,
            destination=self.destination,
            there=there,
            back=back,
            first_day=today,
            fetched_at=self._fetched_at,
        )
