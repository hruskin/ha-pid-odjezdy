"""Konstanty integrace PID Odjezdy."""
from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "pid_odjezdy"
PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]

API_URL = "https://api.golemio.cz/v2/pid/departureboards"
STOPS_URL = "https://api.golemio.cz/v2/gtfs/stops"
STOPTIMES_URL = "https://api.golemio.cz/v2/gtfs/stoptimes/{stop_id}"
TRIPS_URL = "https://api.golemio.cz/v2/gtfs/trips"
ROUTES_URL = "https://api.golemio.cz/v2/gtfs/routes"

# Seznam všech zastávek pro hledání v config flow se drží v paměti
STOP_NAMES_CACHE_S = 24 * 3600
SEARCH_MAX_OPTIONS = 40

# Hledání okolních zastávek v config flow
NEARBY_RANGE_M = 3000
NEARBY_MAX_OPTIONS = 30

CONF_API_TOKEN = "api_token"
CONF_STOP_NAME = "stop_name"
CONF_DEPARTURES_COUNT = "departures_count"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_MINUTES_AFTER = "minutes_after"
CONF_CANCELED_MODE = "canceled_mode"
CONF_ROUTE_FILTER = "route_filter"
CONF_PLATFORM_FILTER = "platform_filter"
CONF_ENTRY_TYPE = "entry_type"
ENTRY_TYPE_BOARD = "board"
ENTRY_TYPE_ROUTE = "route"
CONF_SEARCH = "search"
CONF_TIMETABLE = "timetable"
CONF_DESTINATION_NAME = "destination_name"
CONF_BOTH_DIRECTIONS = "both_directions"
CONF_TIMETABLE_DAYS = "timetable_days"

CANCELED_SKIP = "skip"
CANCELED_SHOW = "show"

DEFAULT_DEPARTURES_COUNT = 6
DEFAULT_SCAN_INTERVAL = 60
DEFAULT_MINUTES_AFTER = 1440
DEFAULT_CANCELED_MODE = CANCELED_SKIP
DEFAULT_TIMETABLE_DAYS = 7
MIN_TIMETABLE_DAYS = 1
MAX_TIMETABLE_DAYS = 7

# Jízdní řád: kolik nejbližších spojů v atributu `departures`, strop
# řádků v týdenním atributu `timetable` (velké uzly bez cíle), interval
# přepočtu „dalšího odjezdu“ (API se volá jen pro chybějící dny) a pauza
# mezi GTFS dotazy, ať se nenarazí na limit Golemia.
TIMETABLE_PREVIEW = 20
TIMETABLE_MAX_ROWS = 2500
TIMETABLE_REFRESH_S = 60
# HTTP 429 od Golemia: počet opakování a čekání (s)
RATE_LIMIT_RETRIES = 4
RATE_LIMIT_BACKOFF_S = 5
RATE_LIMIT_MAX_WAIT_S = 60
GTFS_REQUEST_PAUSE_S = 0.4

MIN_DEPARTURES_COUNT = 1
MAX_DEPARTURES_COUNT = 20
MIN_SCAN_INTERVAL = 20
MAX_SCAN_INTERVAL = 600
MIN_MINUTES_AFTER = 30
MAX_MINUTES_AFTER = 1440

# Odjezdy až 10 minut zpět — zpožděný spoj nezmizí z tabule v okamžiku
# plánovaného odjezdu (stejně jako v původním Node-RED flow).
MINUTES_BEFORE = 10

# GTFS route_type -> typ dopravy
ROUTE_TYPES = {
    0: "tram",
    1: "metro",
    2: "train",
    3: "bus",
    4: "ferry",
    7: "funicular",
    11: "trolleybus",
}
