"""Config flow — jeden Golemio token; odjezdová tabule nebo trasa A -> B."""
from __future__ import annotations

import time
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import slugify

from .const import (
    CANCELED_SHOW,
    CANCELED_SKIP,
    CONF_API_TOKEN,
    CONF_BOTH_DIRECTIONS,
    CONF_CANCELED_MODE,
    CONF_DESTINATION_NAME,
    CONF_DEPARTURES_COUNT,
    CONF_ENTRY_TYPE,
    CONF_MINUTES_AFTER,
    CONF_PLATFORM_FILTER,
    CONF_ROUTE_FILTER,
    CONF_SCAN_INTERVAL,
    CONF_STOP_NAME,
    CONF_TIMETABLE,
    CONF_TIMETABLE_DAYS,
    DEFAULT_CANCELED_MODE,
    DEFAULT_DEPARTURES_COUNT,
    DEFAULT_MINUTES_AFTER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMETABLE_DAYS,
    DOMAIN,
    ENTRY_TYPE_BOARD,
    ENTRY_TYPE_ROUTE,
    MAX_DEPARTURES_COUNT,
    MAX_MINUTES_AFTER,
    MAX_SCAN_INTERVAL,
    MAX_TIMETABLE_DAYS,
    MIN_DEPARTURES_COUNT,
    MIN_MINUTES_AFTER,
    MIN_SCAN_INTERVAL,
    MIN_TIMETABLE_DAYS,
    NEARBY_MAX_OPTIONS,
    NEARBY_RANGE_M,
    SEARCH_MAX_OPTIONS,
    STOP_NAMES_CACHE_S,
)
from .golemio_client import (
    GolemioAuthError,
    GolemioClient,
    GolemioError,
    GolemioStopNotFound,
    NearbyStop,
)
from .stop_search import search_stops


def _canceled_selector() -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=CANCELED_SKIP, label="skip"),
                SelectOptionDict(value=CANCELED_SHOW, label="show"),
            ],
            mode=SelectSelectorMode.LIST,
            translation_key=CONF_CANCELED_MODE,
        )
    )


def _options_schema(current: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_DEPARTURES_COUNT,
                default=current.get(CONF_DEPARTURES_COUNT, DEFAULT_DEPARTURES_COUNT),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_DEPARTURES_COUNT,
                    max=MAX_DEPARTURES_COUNT,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_SCAN_INTERVAL,
                default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=1,
                    unit_of_measurement="s",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_MINUTES_AFTER,
                default=current.get(CONF_MINUTES_AFTER, DEFAULT_MINUTES_AFTER),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_MINUTES_AFTER,
                    max=MAX_MINUTES_AFTER,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_CANCELED_MODE,
                default=current.get(CONF_CANCELED_MODE, DEFAULT_CANCELED_MODE),
            ): _canceled_selector(),
            vol.Optional(
                CONF_ROUTE_FILTER,
                description={
                    "suggested_value": current.get(CONF_ROUTE_FILTER, "")
                },
            ): str,
            vol.Optional(
                CONF_PLATFORM_FILTER,
                description={
                    "suggested_value": current.get(CONF_PLATFORM_FILTER, "")
                },
            ): str,
            vol.Required(
                CONF_TIMETABLE, default=current.get(CONF_TIMETABLE, False)
            ): BooleanSelector(),
            vol.Optional(
                CONF_DESTINATION_NAME,
                description={
                    "suggested_value": current.get(CONF_DESTINATION_NAME, "")
                },
            ): str,
            vol.Required(
                CONF_BOTH_DIRECTIONS,
                default=current.get(CONF_BOTH_DIRECTIONS, False),
            ): BooleanSelector(),
            vol.Required(
                CONF_TIMETABLE_DAYS,
                default=current.get(CONF_TIMETABLE_DAYS, DEFAULT_TIMETABLE_DAYS),
            ): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_TIMETABLE_DAYS,
                    max=MAX_TIMETABLE_DAYS,
                    step=1,
                    unit_of_measurement="d",
                    mode=NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _timetable_fields(current: dict[str, Any]) -> dict:
    return {
        vol.Required(
            CONF_BOTH_DIRECTIONS,
            default=current.get(CONF_BOTH_DIRECTIONS, True),
        ): BooleanSelector(),
        vol.Required(
            CONF_TIMETABLE_DAYS,
            default=current.get(CONF_TIMETABLE_DAYS, DEFAULT_TIMETABLE_DAYS),
        ): NumberSelector(
            NumberSelectorConfig(
                min=MIN_TIMETABLE_DAYS,
                max=MAX_TIMETABLE_DAYS,
                step=1,
                unit_of_measurement="d",
                mode=NumberSelectorMode.BOX,
            )
        ),
    }


def _stop_selector(options: list[SelectOptionDict]) -> SelectSelector:
    """Nabídka zastávek s možností napsat vlastní text (název nebo jeho část)."""
    return SelectSelector(
        SelectSelectorConfig(
            options=options,
            mode=SelectSelectorMode.DROPDOWN,
            custom_value=True,
            sort=False,
        )
    )


def _existing_token(hass) -> str | None:
    """Golemio token stačí jeden — vezmi ho z už nastavené položky."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        token = entry.data.get(CONF_API_TOKEN)
        if token:
            return token
    return None


async def async_stop_names(hass, client: GolemioClient) -> list[str]:
    """Seznam všech zastávek PID, v paměti na 24 h (sdílený všemi flow)."""
    cache = hass.data.setdefault(DOMAIN, {}).setdefault("_stop_names", {})
    now = time.monotonic()
    if not cache.get("names") or now - cache.get("at", 0) > STOP_NAMES_CACHE_S:
        cache["names"] = await client.fetch_all_stop_names()
        cache["at"] = now
    return cache["names"]


def _suggestions(names: list[str], query: str) -> str:
    found = search_stops(names, query, limit=5)
    return ", ".join(found) if found else "—"


class PidConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._token: str = ""
        self._nearby: list[NearbyStop] | None = None
        self._matches: list[str] = []
        self._origin: str | None = None
        self._route_opts: dict[str, Any] = {}

    def _client(self) -> GolemioClient:
        return GolemioClient(async_get_clientsession(self.hass), self._token)

    async def _resolve(self, value: str) -> tuple[str | None, list[str]]:
        """Přesný název zastávky -> (název, []); jinak (None, nalezené)."""
        value = (value or "").strip()
        names = await async_stop_names(self.hass, self._client())
        if value in names:
            return value, []
        return None, search_stops(names, value, limit=SEARCH_MAX_OPTIONS)

    async def _nearby_options(self) -> list[SelectOptionDict]:
        if self._nearby is None:
            try:
                self._nearby = await self._client().find_nearby_stops(
                    self.hass.config.latitude,
                    self.hass.config.longitude,
                    range_m=NEARBY_RANGE_M,
                    max_results=NEARBY_MAX_OPTIONS,
                )
            except GolemioError:
                self._nearby = []
        return [
            SelectOptionDict(value=s.name, label=f"{s.name} ({s.distance_m} m)")
            for s in self._nearby
        ]

    def _pick_form(self, step_id: str, errors: dict[str, str] | None = None):
        schema = vol.Schema(
            {
                vol.Required(CONF_STOP_NAME): SelectSelector(
                    SelectSelectorConfig(
                        options=self._matches,
                        mode=SelectSelectorMode.LIST
                        if len(self._matches) <= 8
                        else SelectSelectorMode.DROPDOWN,
                        sort=False,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=schema,
            errors=errors or {},
            description_placeholders={"count": str(len(self._matches))},
        )

    # --- 1. token (jen poprvé) a volba typu ------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is None and (token := _existing_token(self.hass)):
            self._token = token
            return await self.async_step_kind()

        if user_input is not None:
            self._token = user_input[CONF_API_TOKEN].strip()
            try:
                self._nearby = await self._client().find_nearby_stops(
                    self.hass.config.latitude,
                    self.hass.config.longitude,
                    range_m=NEARBY_RANGE_M,
                    max_results=NEARBY_MAX_OPTIONS,
                )
            except GolemioAuthError:
                errors[CONF_API_TOKEN] = "invalid_auth"
            except GolemioError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_kind()

        schema = vol.Schema(
            {
                vol.Required(CONF_API_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_kind(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="kind", menu_options=["stop", "route_from"]
        )

    # --- 2a. odjezdová tabule --------------------------------------------

    async def _create_board(self, stop_name: str) -> ConfigFlowResult:
        await self.async_set_unique_id(slugify(stop_name))
        self._abort_if_unique_id_configured()
        board = await self._client().fetch_board(
            stop_name, limit=1, minutes_after=60, skip_canceled=True
        )
        return self.async_create_entry(
            title=board.stop_name or stop_name,
            data={
                CONF_API_TOKEN: self._token,
                CONF_STOP_NAME: stop_name,
                CONF_ENTRY_TYPE: ENTRY_TYPE_BOARD,
            },
        )

    async def async_step_stop(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                name, matches = await self._resolve(user_input[CONF_STOP_NAME])
                if name:
                    return await self._create_board(name)
                if matches:
                    self._matches = matches
                    return self._pick_form("stop_pick")
                errors[CONF_STOP_NAME] = "stop_not_found"
            except GolemioStopNotFound:
                errors[CONF_STOP_NAME] = "stop_not_found"
            except GolemioAuthError:
                errors["base"] = "invalid_auth"
            except GolemioError:
                errors["base"] = "cannot_connect"

        options = await self._nearby_options()
        return self.async_show_form(
            step_id="stop",
            data_schema=vol.Schema({vol.Required(CONF_STOP_NAME): _stop_selector(options)}),
            errors=errors,
            description_placeholders={"count": str(len(options))},
        )

    async def async_step_stop_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self._pick_form("stop_pick")
        try:
            return await self._create_board(user_input[CONF_STOP_NAME])
        except GolemioError:
            return self._pick_form("stop_pick", {"base": "cannot_connect"})

    # --- 2b. trasa A -> B ------------------------------------------------

    async def async_step_route_from(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                name, matches = await self._resolve(user_input[CONF_STOP_NAME])
                if name:
                    self._origin = name
                    return await self.async_step_route_to()
                if matches:
                    self._matches = matches
                    return self._pick_form("route_from_pick")
                errors[CONF_STOP_NAME] = "stop_not_found"
            except GolemioAuthError:
                errors["base"] = "invalid_auth"
            except GolemioError:
                errors["base"] = "cannot_connect"

        options = await self._nearby_options()
        return self.async_show_form(
            step_id="route_from",
            data_schema=vol.Schema({vol.Required(CONF_STOP_NAME): _stop_selector(options)}),
            errors=errors,
        )

    async def async_step_route_from_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self._pick_form("route_from_pick")
        self._origin = user_input[CONF_STOP_NAME]
        return await self.async_step_route_to()

    async def _create_route(self, destination: str | None) -> ConfigFlowResult:
        origin = self._origin or ""
        both = bool(destination and self._route_opts.get(CONF_BOTH_DIRECTIONS))
        await self.async_set_unique_id(
            f"route_{slugify(origin)}_{slugify(destination or '')}"
        )
        self._abort_if_unique_id_configured()
        if destination:
            title = f"{origin} {'↔' if both else '→'} {destination}"
        else:
            title = f"Jízdní řád {origin}"
        return self.async_create_entry(
            title=title,
            data={
                CONF_API_TOKEN: self._token,
                CONF_ENTRY_TYPE: ENTRY_TYPE_ROUTE,
                CONF_STOP_NAME: origin,
                CONF_DESTINATION_NAME: destination or "",
            },
            options={
                CONF_BOTH_DIRECTIONS: both,
                CONF_TIMETABLE_DAYS: int(
                    self._route_opts.get(CONF_TIMETABLE_DAYS, DEFAULT_TIMETABLE_DAYS)
                ),
            },
        )

    async def async_step_route_to(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            self._route_opts = {
                CONF_BOTH_DIRECTIONS: user_input.get(CONF_BOTH_DIRECTIONS, True),
                CONF_TIMETABLE_DAYS: user_input.get(
                    CONF_TIMETABLE_DAYS, DEFAULT_TIMETABLE_DAYS
                ),
            }
            dest = (user_input.get(CONF_DESTINATION_NAME) or "").strip()
            if not dest:
                return await self._create_route(None)
            try:
                name, matches = await self._resolve(dest)
                if name:
                    return await self._create_route(name)
                if matches:
                    self._matches = matches
                    return self._pick_form("route_to_pick")
                errors[CONF_DESTINATION_NAME] = "stop_not_found"
            except GolemioError:
                errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Optional(CONF_DESTINATION_NAME): str,
                **_timetable_fields(self._route_opts),
            }
        )
        return self.async_show_form(
            step_id="route_to",
            data_schema=schema,
            errors=errors,
            description_placeholders={"origin": self._origin or ""},
        )

    async def async_step_route_to_pick(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is None:
            return self._pick_form("route_to_pick")
        return await self._create_route(user_input[CONF_STOP_NAME])

    # --- reauth ----------------------------------------------------------

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            client = GolemioClient(async_get_clientsession(self.hass), token)
            try:
                await client.fetch_stops_by_name(entry.data[CONF_STOP_NAME])
            except GolemioAuthError:
                errors[CONF_API_TOKEN] = "invalid_auth"
            except GolemioError:
                errors["base"] = "cannot_connect"
            else:
                # Token je jeden pro všechny položky — obnov ho všude.
                for other in self.hass.config_entries.async_entries(DOMAIN):
                    if other.entry_id != entry.entry_id:
                        self.hass.config_entries.async_update_entry(
                            other, data={**other.data, CONF_API_TOKEN: token}
                        )
                        self.hass.config_entries.async_schedule_reload(other.entry_id)
                return self.async_update_reload_and_abort(
                    entry, data={**entry.data, CONF_API_TOKEN: token}
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_API_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=schema, errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return PidOptionsFlow()


class PidOptionsFlow(OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if self.config_entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_ROUTE:
            return await self.async_step_route(user_input)
        return await self.async_step_board(user_input)

    async def async_step_route(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_TIMETABLE_DAYS] = int(user_input[CONF_TIMETABLE_DAYS])
            return self.async_create_entry(title="", data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="route",
            data_schema=vol.Schema(_timetable_fields(current)),
            description_placeholders={
                "origin": current.get(CONF_STOP_NAME, ""),
                "destination": current.get(CONF_DESTINATION_NAME) or "—",
            },
        )

    async def async_step_board(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"suggestions": "—"}
        current = {**self.config_entry.data, **self.config_entry.options}

        if user_input is not None:
            user_input[CONF_DEPARTURES_COUNT] = int(
                user_input[CONF_DEPARTURES_COUNT]
            )
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            user_input[CONF_MINUTES_AFTER] = int(user_input[CONF_MINUTES_AFTER])
            user_input[CONF_TIMETABLE_DAYS] = int(user_input[CONF_TIMETABLE_DAYS])
            dest = (user_input.get(CONF_DESTINATION_NAME) or "").strip()
            user_input[CONF_DESTINATION_NAME] = dest
            if dest:
                client = GolemioClient(
                    async_get_clientsession(self.hass), current[CONF_API_TOKEN]
                )
                try:
                    names = await async_stop_names(self.hass, client)
                    if dest not in names:
                        errors[CONF_DESTINATION_NAME] = "destination_not_found"
                        placeholders["suggestions"] = _suggestions(names, dest)
                except GolemioError:
                    errors["base"] = "cannot_connect"
            if not errors:
                return self.async_create_entry(title="", data=user_input)
            current = {**current, **user_input}

        return self.async_show_form(
            step_id="board",
            data_schema=_options_schema(current),
            errors=errors,
            description_placeholders=placeholders,
        )
