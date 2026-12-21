"""Testy čistého výpočtu jízdního řádu (bez Home Assistanta)."""
import importlib.util
import sys
from datetime import date, datetime, timezone
from pathlib import Path

_PATH = Path(__file__).parents[1] / "custom_components/pid_odjezdy/timetable.py"
_spec = importlib.util.spec_from_file_location("timetable", _PATH)
tt = importlib.util.module_from_spec(_spec)
sys.modules["timetable"] = tt
_spec.loader.exec_module(tt)

D = date(2026, 12, 22)
ROUTES = {"L332": {"route_id": "L332", "route_short_name": "332", "route_type": 3}}
TRIPS = {
    "t1": {"trip_id": "t1", "route_id": "L332", "trip_headsign": "Budějovická"},
    "t2": {"trip_id": "t2", "route_id": "L332", "trip_headsign": "Křížkový Újezdec"},
    "t3": {"trip_id": "t3", "route_id": "L332", "trip_headsign": "Jinam"},
}


def st(trip, stop, seq, t, pickup="0", drop="0"):
    return {"trip_id": trip, "stop_id": stop, "stop_sequence": seq,
            "departure_time": t, "arrival_time": t,
            "pickup_type": pickup, "drop_off_type": drop}


A = [st("t1", "A1", 3, "07:10:00"), st("t2", "A2", 20, "07:50:00"),
     st("t3", "A1", 3, "25:05:00")]
B = [st("t1", "B1", 15, "07:40:00"), st("t2", "B2", 2, "07:20:00"),
     st("t3", "B9", 1, "24:30:00")]
PLAT = {"A1": "A", "A2": "B"}


def test_a_to_b_only_trips_reaching_b_later():
    out = tt.build_timetable(D, A, B, TRIPS, ROUTES, PLAT)
    assert [d.trip_id for d in out] == ["t1"]
    d = out[0]
    assert d.route == "332" and d.route_type == "bus" and d.platform == "A"
    assert d.departure == datetime(2026, 12, 22, 6, 10, tzinfo=timezone.utc)
    assert d.travel_min == 30


def test_b_to_a_from_same_data():
    out = tt.build_timetable(D, B, A, TRIPS, ROUTES, {})
    assert [d.trip_id for d in out] == ["t2", "t3"]


def test_gtfs_time_over_midnight():
    dt = tt.gtfs_time_to_datetime(D, "25:05:00")
    assert dt == datetime(2026, 12, 23, 0, 5, tzinfo=timezone.utc)  # 01:05 SEČ


def test_dst_day_uses_noon_minus_12h():
    # 2027-03-28 přechod na letní čas: 08:00 místního = 06:00 UTC
    dt = tt.gtfs_time_to_datetime(date(2027, 3, 28), "08:00:00")
    assert dt == datetime(2027, 3, 28, 6, 0, tzinfo=timezone.utc)


def test_no_destination_skips_terminating_and_no_pickup():
    a = A + [st("t9", "A1", 9, "08:00:00", pickup="1")]
    out = tt.build_timetable(D, a, None, TRIPS, ROUTES, PLAT,
                             origin_name="Křížkový Újezdec")
    assert [d.trip_id for d in out] == ["t1", "t3"]
    assert out[0].arrival is None


def test_drop_off_not_allowed_at_b():
    b = [st("t1", "B1", 15, "07:40:00", drop="1")]
    assert tt.build_timetable(D, A, b, TRIPS, ROUTES, PLAT) == []


def test_compact_week_groups_by_local_day():
    out = tt.build_timetable(D, B, A, TRIPS, ROUTES, {})
    week = tt.compact_week(out, with_arrival=True)
    assert list(week) == ["2026-12-22", "2026-12-23"]
    assert week["2026-12-23"][0] == {"time": "00:30", "route": "332",
                                     "headsign": "Jinam", "arrival": "01:05"}
