# metiundo for Home Assistant

Custom integration (HACS) that reads smart meter data from the
[metiundo API](https://api.metiundo.de/docs/) and makes it available in
Home Assistant, including the Energy dashboard.

> Community project, not affiliated with or endorsed by metiundo.
> Requires Home Assistant 2025.2 or newer.

![Energy dashboard with a metiundo meter (grid consumption and return to grid) and a balcony solar system](https://raw.githubusercontent.com/stefferber/metiundo/main/docs/images/energy-dashboard.png)

## Features

- Login with your metiundo account (email + password), token refresh handled automatically
- One device per electricity meter the account can access (new meters show up automatically)
- Sensors per meter (kWh, latest meter reading):
  - **Energy consumption (1.8.0)** – grid import / consumption register
  - **Energy production (2.8.0)** – export / production register
  - **Last reading** – timestamp of the newest reading (diagnostic)
- **Long-term statistics with history**: hourly statistics are imported from a chosen start
  date, placed in the hour the energy was actually *measured* (metiundo delivers
  15-minute readings ~20 minutes late)
- Polls every 15 minutes, read-only

## Installation (HACS)

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/stefferber/metiundo`, type *Integration*
2. Install **metiundo**, restart Home Assistant
3. *Settings → Devices & services → Add integration → metiundo*
4. Enter your metiundo email and password, then pick the date from which history should be imported

Manual install: copy `custom_components/metiundo` into `<config>/custom_components/`.

## Energy dashboard

The integration creates two kinds of data per meter:

| | Sensors (entities) | Long-term statistics |
| --- | --- | --- |
| Shown on the device page | yes | **no** (statistics are not entities) |
| Content | latest meter reading | hourly values from the chosen start date |
| Where to find | *Settings → Devices & services → metiundo* | *Developer tools → Statistics*, search "metiundo" |
| Name / id | `sensor.<meter>_energy_consumption_1_8_0` | `metiundo:<meter_number>_consumption` / `_production` |

In the Energy dashboard (*Settings → Dashboards → Energy*), always pick the **statistics**:
in the selection list they are called `metiundo <meter> … consumption (1.8.0)` /
`… production (2.8.0)` and show "metiundo" as their source. They contain the full history,
with every kWh in the hour it was measured.

The sensor entities only show the latest meter reading. They have no `state_class` on purpose:
metiundo delivers readings 1–6 hours late, so statistics built from those states would put
energy into the wrong hours. Don't use the sensors in the Energy dashboard.

Example: flat with a plug-in solar system (Balkonkraftwerk):

| Energy dashboard field | Statistic |
| --- | --- |
| Grid → Grid consumption | `metiundo:<flat meter>_consumption` (1.8.0) |
| Grid → Return to grid | `metiundo:<flat meter>_production` (2.8.0) |
| Solar panels | lifetime production of the inverter, e.g. APsystems `sensor.…_total_lifetime_production` |

Home Assistant then calculates the real consumption itself:
*consumption = grid consumption (1.8.0) + solar production − return to grid (2.8.0)*.

Other meters (e.g. shared solar, common-area electricity) are added the same way. A meter
that several configured metiundo accounts can see is handled only by the account added first.

## Development

Home Assistant 2026.x needs Python 3.14 (Python 3.15 is not supported yet: the recorder
silently stores nothing).

```bash
python3.14 -m venv .venv314 && source .venv314/bin/activate
pip install -r requirements_test.txt
pytest
```

Tested with Home Assistant 2025.4 (Python 3.13) and 2026.10 (Python 3.14).

Helper scripts in `tools/` (local test instance, delivery-delay analysis) read
`METIUNDO_USERNAME`, `METIUNDO_PASSWORD` and `METIUNDO_METER` from a local `.env` file,
which is never committed.

API rate limits: `/meteringpoints` 20 requests / 15 min per user;
`/readings` 100 requests / 15 min per meter.

## Credits

The integration icon is [`mdi:meter-electric`](https://pictogrammers.com/library/mdi/icon/meter-electric/)
from Material Design Icons by Pictogrammers (coloured in metiundo blue `#3B1BBF` and green `#AEF236`),
licensed under
[Apache-2.0](https://github.com/Templarian/MaterialDesign/blob/master/LICENSE).
Home Assistant 2026.x shows it from `custom_components/metiundo/brand/`.
