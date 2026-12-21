# PID Odjezdy — odjezdová tabule pro Home Assistant

Vlastní integrace Home Assistantu zobrazující **odjezdy PID** (Pražská integrovaná doprava) pro zvolenou zastávku. Data poskytuje [Golemio API](https://api.golemio.cz/pid/docs/openapi/) (datová platforma hl. m. Prahy).

## Funkce

- **Odjezdová tabule jako jedna entita** — stav senzoru je čas nejbližšího odjezdu, atribut `departures` obsahuje celou tabuli (konfigurovatelný počet spojů, 1–20).
- **Výluky a mimořádnosti** — samostatný senzor s infotexty pro zastávku.
- **Dostupnost API** — diagnostický binary sensor; když Golemio neodpovídá, tabule to pozná.
- **Více zastávek** — každá zastávka je samostatná instance integrace (vlastní zařízení).
- **Filtry** — podle linek (např. jen `332, 339`) a nástupišť/směru (např. jen `A`).
- **Jízdní řád A → B (a zpět)** — plánované odjezdy na až 7 dní dopředu podle jízdního řádu PID (GTFS). S cílovou zastávkou jen spoje, které v ní opravdu zastaví, včetně času příjezdu; A i B mohou být velké uzly s mnoha linkami.
- Zpoždění, plánovaný i predikovaný čas, klimatizace, bezbariérovost, zrušené spoje, cílová/poslední zastávka, číslo vlaku (S-linky).

## Instalace

### HACS (doporučeno)

1. HACS → Integrations → ⋮ → **Custom repositories**
2. Přidej `https://github.com/hruskin/ha-pid-odjezdy` jako *Integration*
3. Nainstaluj **PID Odjezdy** a restartuj Home Assistant

### Ručně

Zkopíruj `custom_components/pid_odjezdy/` do `config/custom_components/` a restartuj HA.

## Nastavení

1. Zařízení a služby → **Přidat integraci** → *PID Odjezdy* (další položky přes **Přidat službu** u integrace)
2. Jen poprvé: vlož **Golemio API token** — zdarma na [api.golemio.cz/api-keys](https://api.golemio.cz/api-keys). Další položky použijí stejný token; obnova tokenu v jedné položce ho přepíše ve všech.
3. Vyber, co přidáváš:
   - **Odjezdová tabule zastávky** — živé odjezdy,
   - **Trasa A → B** — statický jízdní řád mezi dvěma zastávkami (volitelně i zpět), bez živé tabule.
4. Zastávku vyber z **nabídky okolních zastávek** (okruh 3 km od domova v HA), nebo napiš název či jeho **část** (např. `budě`, bez ohledu na diakritiku) a vyber z nalezených zastávek.

V **Možnostech** integrace pak lze měnit: počet spojů (výchozí 6), interval aktualizace (výchozí 60 s), časové okno dopředu, zobrazení zrušených spojů a filtry linek/nástupišť.

## Entity

| Entita | Stav | Atributy |
|---|---|---|
| `sensor.<zastavka>_odjezdy` | čas nejbližšího odjezdu (`timestamp`) | `departures` (pole spojů), `stop_name`, `platforms`, `next_route`, `next_headsign`, `next_display`, `updated_at` |
| `sensor.<zastavka>_vyluky` | počet aktivních výluk | `infotexts` (text, platnost) |
| `binary_sensor.<zastavka>_api` | dostupnost Golemio API | `last_success` |

Každý spoj v poli `departures`:

```yaml
route: "332"             # linka
type: "bus"              # bus / tram / metro / train / trolleybus…
headsign: "Praha, Budějovická"
scheduled: "2026-06-10T15:04:00+02:00"   # jízdní řád
predicted: "2026-06-10T15:06:00+02:00"   # predikce
minutes: 7               # minut do odjezdu
delay_min: 2             # zpoždění v minutách
delay_available: true
platform: "A"            # nástupiště (směr)
air_conditioned: true
wheelchair_accessible: true
canceled: false
at_stop: false           # vůz stojí na zastávce
last_stop: "Křížkový Újezdec"  # poslední zaznamenaná poloha vozidla
train_number: null       # u vlaků např. "S9"
display: "15:06(+2)"     # hotový text pro tabuli
```

## Jízdní řád (statický)

V **Možnostech** integrace zapni *Jízdní řád*, případně vyplň **cílovou zastávku** (přesný název PID, např. `Budějovická` — pražské zastávky jsou bez „Praha,“) a *i zpáteční směr*. Přibudou senzory:

| Entita | Stav | Atributy |
|---|---|---|
| `sensor.<zastavka>_jizdni_rad` | plánovaný čas dalšího odjezdu A → B (bez cíle všechny odjezdy z A) | `from`, `to`, `next_route`, `next_headsign`, `next_arrival`, `departures` (nejbližších 20), `timetable` (po dnech), `departures_count`, `updated_at` |
| `sensor.<zastavka>_jizdni_rad_zpet` | totéž pro směr B → A (jen se zpátečním směrem) | |

Jak to funguje: pro každý provozní den se jednou stáhnou zastavení (`/v2/gtfs/stoptimes`) na všech sloupcích A a B; spoj se započítá, když týž `trip_id` projede A a později B. Dny se drží v paměti, denně se dotahuje jen nový den. Prvotní stažení týdne běží na pozadí a trvá desítky sekund. Atributy `departures` a `timetable` se neukládají do historie (recorder).

```yaml
type: markdown
title: Do Budějovické
content: |
  {% for d in state_attr('sensor.odjezdova_tabule_krizkovy_ujezdec_jizdni_rad', 'departures')[:8] %}
  **{{ d.display }}** {{ d.route }} → {{ d.headsign }} (příjezd {{ as_timestamp(d.arrival) | timestamp_custom('%H:%M') }}, {{ d.travel_min }} min)
  {% endfor %}
```

## Příklad karty (Markdown)

```yaml
type: markdown
title: Odjezdy
content: |
  {% for d in state_attr('sensor.krizkovy_ujezdec_odjezdy', 'departures') %}
  **{{ d.route }}** → {{ d.headsign }} — **{{ d.display }}**
  ({{ d.minutes }} min){{ ' ❄️' if d.air_conditioned }}{{ ' ♿' if d.wheelchair_accessible }}{{ ' ⛔ ZRUŠEN' if d.canceled }}
  {% endfor %}
```

## Poznámky

- Data: © [Golemio](https://golemio.cz) / ROPID. Integrace není oficiálním produktem PID ani Golemia.
- Token se ukládá v konfiguraci HA, do repozitáře nikdy nepatří.
- Integrace vznikla jako náhrada Node-RED flow s šesti `ha-sensor` uzly.

## Licence

Apache 2.0
