"""Statický jízdní řád z GTFS dat Golemia — čisté funkce bez závislosti na HA.

Spoj jede z A do B, když týž `trip_id` projíždí zastávkou A (s možností
nástupu) a později, s vyšším `stop_sequence`, zastávkou B (s možností
výstupu). A i B jsou uzly s libovolným počtem sloupků (stop_id).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Prague")

# GTFS route_type -> typ dopravy (shodné s const.ROUTE_TYPES, tady kvůli
# nezávislosti modulu na HA)
ROUTE_TYPES = {
    0: "tram",
    1: "metro",
    2: "train",
    3: "bus",
    4: "ferry",
    7: "funicular",
    11: "trolleybus",
}

# GTFS pickup_type / drop_off_type: 1 = nástup / výstup není možný
NOT_AVAILABLE = "1"


@dataclass(frozen=True)
class ScheduledDeparture:
    trip_id: str
    route: str | None
    route_type: str | None
    headsign: str | None
    departure: datetime          # odjezd ze zastávky A (aware, UTC)
    arrival: datetime | None     # příjezd do B (aware, UTC), bez cíle None
    platform: str | None

    @property
    def travel_min(self) -> int | None:
        if self.arrival is None:
            return None
        return round((self.arrival - self.departure).total_seconds() / 60)


def gtfs_time_to_datetime(service_date: date, value: str) -> datetime | None:
    """GTFS čas 'H:MM:SS' (i přes 24:00) k provoznímu dni -> aware UTC.

    GTFS počítá čas od „poledne minus 12 h“, takže to sedí i ve dnech
    přechodu letního času.
    """
    try:
        h, m, s = (int(x) for x in value.split(":"))
    except (ValueError, AttributeError):
        return None
    base = datetime.combine(service_date, time(12), TZ).astimezone(timezone.utc)
    return base - timedelta(hours=12) + timedelta(hours=h, minutes=m, seconds=s)


def _route_info(
    trip: dict[str, Any] | None, routes: dict[str, dict[str, Any]]
) -> tuple[str | None, str | None]:
    if not trip:
        return None, None
    route = routes.get(trip.get("route_id") or "") or {}
    raw_type = route.get("route_type")
    try:
        raw_type = int(raw_type) if raw_type is not None else None
    except (TypeError, ValueError):
        pass
    route_type = (
        ROUTE_TYPES.get(raw_type, str(raw_type)) if raw_type is not None else None
    )
    return route.get("route_short_name"), route_type


def _index(stoptimes: Iterable[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by_trip: dict[str, list[dict[str, Any]]] = {}
    for st in stoptimes:
        trip_id = st.get("trip_id")
        if trip_id and st.get("stop_sequence") is not None:
            by_trip.setdefault(trip_id, []).append(st)
    for items in by_trip.values():
        items.sort(key=lambda x: int(x["stop_sequence"]))
    return by_trip


def build_timetable(
    service_date: date,
    stoptimes_a: Iterable[dict[str, Any]],
    stoptimes_b: Iterable[dict[str, Any]] | None,
    trips: dict[str, dict[str, Any]],
    routes: dict[str, dict[str, Any]],
    platforms: dict[str, str | None],
    origin_name: str | None = None,
) -> list[ScheduledDeparture]:
    """Spoje z A (do B) jednoho provozního dne, seřazené podle odjezdu.

    `trips`: trip_id -> GTFS trip (route_id, trip_headsign),
    `routes`: route_id -> GTFS route (route_short_name, route_type),
    `platforms`: stop_id -> platform_code pro sloupky zastávky A.
    Bez `stoptimes_b` vrací všechny odjezdy z A (kromě spojů, které v A končí).
    """
    a_by_trip = _index(stoptimes_a)
    b_by_trip = _index(stoptimes_b) if stoptimes_b is not None else None
    out: list[ScheduledDeparture] = []

    for trip_id, a_items in a_by_trip.items():
        trip = trips.get(trip_id)
        headsign = (trip or {}).get("trip_headsign")
        a_ok = [x for x in a_items if str(x.get("pickup_type", "0")) != NOT_AVAILABLE]
        if not a_ok:
            continue

        pair: tuple[dict[str, Any], dict[str, Any] | None] | None = None
        if b_by_trip is None:
            if origin_name and headsign == origin_name:
                continue  # spoj v A končí
            pair = (a_ok[0], None)
        else:
            b_ok = [
                x for x in b_by_trip.get(trip_id, [])
                if str(x.get("drop_off_type", "0")) != NOT_AVAILABLE
            ]
            best_gap = None
            for a in a_ok:
                a_seq = int(a["stop_sequence"])
                later = [b for b in b_ok if int(b["stop_sequence"]) > a_seq]
                if not later:
                    continue
                b = later[0]
                gap = int(b["stop_sequence"]) - a_seq
                if best_gap is None or gap < best_gap:
                    best_gap, pair = gap, (a, b)
        if pair is None:
            continue

        a, b = pair
        dep = gtfs_time_to_datetime(service_date, a.get("departure_time"))
        if dep is None:
            continue
        arr = gtfs_time_to_datetime(service_date, b.get("arrival_time")) if b else None
        route, route_type = _route_info(trip, routes)
        out.append(
            ScheduledDeparture(
                trip_id=trip_id,
                route=route,
                route_type=route_type,
                headsign=headsign,
                departure=dep,
                arrival=arr,
                platform=platforms.get(a.get("stop_id")),
            )
        )

    out.sort(key=lambda d: (d.departure, d.route or ""))
    return out


def compact_week(
    departures: Iterable[ScheduledDeparture], with_arrival: bool
) -> dict[str, list[dict[str, Any]]]:
    """Týdenní jízdní řád po kalendářních dnech (místní čas), kompaktně."""
    week: dict[str, list[dict[str, Any]]] = {}
    for d in departures:
        local = d.departure.astimezone(TZ)
        row: dict[str, Any] = {
            "time": local.strftime("%H:%M"),
            "route": d.route,
            "headsign": d.headsign,
        }
        if with_arrival and d.arrival is not None:
            row["arrival"] = d.arrival.astimezone(TZ).strftime("%H:%M")
        week.setdefault(local.date().isoformat(), []).append(row)
    return week
