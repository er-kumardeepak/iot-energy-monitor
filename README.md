# Voltix AI Energy Monitor

Voltix AI is a FastAPI and browser-based industrial energy monitoring system for EM2M single-phase and EM4M three-phase meters. It combines live Modbus/RS485 telemetry, SQLite persistence, NILM/appliance estimates, load forecasting, anomaly detection, PlugLoad classification, and power-quality diagnostics.

## Architecture

```text
Modbus energy meters
  -> serial_manager.py (UART/RS485 packets)
  -> analytics_engine.py (rolling metrics and diagnostics)
  -> nilm_service.py (saved joblib model bundles)
  -> FastAPI app.py (REST and WebSocket APIs)
  -> SQLite data/voltix_energy.db
  -> static/ browser dashboard
```

The database writer is asynchronous: `serial_manager.py` sends packets to `DatabaseManager`, which queues and validates readings before SQLite commits.

## Technology Stack

- Python 3 / FastAPI / Uvicorn
- pandas / NumPy / scikit-learn / joblib
- SQLite / SQLAlchemy
- PySerial
- JavaScript / Chart.js / WebSocket
- Local static assets for Raspberry Pi/offline operation

## Prerequisites

- Python 3.11 or newer
- An EM2M single-phase meter and/or EM4M three-phase meter
- UART or USB-RS485 serial hardware
- Read/write access to the serial device and project directory
- Linux/Raspberry Pi OS is recommended for live hardware operation

## Hardware Serial Protocol

The serial reader accepts newline-delimited `DATA:` packets using this format:

```text
DATA:<10 EM2M values>|<13 EM4M values>
```

The EM2M section contains voltage, current, power factor, frequency, kW, kVAr, kVA, kWh, kVArh, and kVAh. The EM4M section contains phase voltages V1-V3, currents I1-I3, power factor, frequency, kW, kVAr, kVA, kWh, and kVArh.

Example:

```text
DATA:230.1,2.40,0.98,50.02,0.53,0.11,0.54,12.40,2.10,13.20|230.2,231.0,229.8,4.10,3.95,4.20,0.96,50.01,2.80,0.62,2.91,38.20,8.40
```

The serial baud rate and port are stored in `config.json` and can be changed from the dashboard Settings panel. Each packet must arrive on a single line, followed by `\n`.

## Installation

```bash
cd /home/energy/energymonitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Runtime settings are stored in `config.json`. The serial defaults are:

- Port: `/dev/ttyS0`
- Baud: `115200`

Database settings can be configured through environment variables or a local `.env` file in the project root:

```bash
VOLTIX_DB_PATH=/absolute/path/to/voltix_energy.db
VOLTIX_CSV_DIR=/absolute/path/to/export/directory
```

Environment variables take precedence over the local `.env` file. The default database is `data/voltix_energy.db`, and the default CSV export directory is `data/`.

Do not commit `.env`, because it may contain machine-specific or private configuration.

## Start the Application

```bash
./run.sh
```

Direct startup:

```bash
python3 app.py
```

Open `http://localhost:8000`.

## Raspberry Pi Deployment

- Python 3.11 or newer is recommended.
- Use a Pi 4 or newer for reliable concurrent SQLite, model inference, and WebSocket updates.
- Raspberry Pi OS 64-bit is recommended.
- Grant serial access to the configured UART/USB device.
- For a USB serial adapter, set the actual device in Settings, for example `/dev/ttyUSB0`.
- Typical startup for a kiosk:

```bash
cd /home/energy/energymonitor
source .venv/bin/activate
python3 app.py
```

The included Chart.js and Lucide assets are local, so the dashboard does not require external CDNs.

## Model Artifacts

Saved bundles are located in `models/`:

- `nilm_refined_bundle.joblib`: appliance power/state estimates
- `forecast_refined_bundle.joblib`: 1, 3, 5, 10, and 15 minute horizons
- `anomaly_refined_bundle.joblib`: Isolation Forest anomaly scoring
- `plugload_classifier_bundle.joblib`: PlugLoad device classification
- `refined_report.json`: evaluation metrics for saved refined models

The stored NILM bundle exposes iAWE appliances (`fridge`, `air_conditioner`, `air_conditioner_m5`, `laptop_computer`, `water_filter`, `television`, `washing_machine`, `kitchen_outlets`, `iron`). The stored PlugLoad bundle exposes CPU, Kettle, Laptop, Monitor, Network switch, Printer, Projector, and Dell G15 Laptop classes.

The project does not map or invent Fan, Light, Heater, AC, or Motor predictions when those classes are absent from a trained bundle.

## Dataset Format

The unified NILM dataset is `dataset/nilm_full.csv`. Required aggregate columns are:

- `timestamp_ms`
- `timestamp_iso`
- `aggregate_kw`
- `aggregate_kvar`
- `aggregate_kva`
- `aggregate_pf`
- `aggregate_voltage_v`
- `aggregate_hz`

Appliance columns use `<slug>_kw` and `<slug>_state`.

Dataset metadata is in `dataset/nilm_manifest.json`.

## API Reference

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/status` | GET | Meter, backend, model, and database status |
| `/api/analytics` | GET | Live forecast, anomaly, health, PlugLoad, and refined NILM |
| `/api/history` | GET | Recent readings |
| `/api/nilm/live` | GET | Latest appliance estimates in watts |
| `/api/forecast/live` | GET | Timestamped future load estimates |
| `/api/anomaly/live` | GET | Refined anomaly status and power-quality signals |
| `/api/plugload/live` | GET | Live device classification |
| `/api/models` | GET | Bundle inventory, features, outputs, file update time, dataset, and evaluation metadata |
| `/api/model/reload` | POST | Reload saved model bundles |
| `/api/db/status` | GET | SQLite connection and ingestion counters |
| `/api/db/readings` | GET | Paginated telemetry records |
| `/api/db/summary` | GET | KPI and energy summaries |
| `/api/db/series` | GET | Downsampled historical series |
| `/api/db/predict` | GET | Run saved bundles over database readings |
| `/api/db/gaps` | GET | Missing timestamp-gap analysis |
| `/api/db/export.csv` | GET | Export readings as CSV |
| `/api/dataset/summary` | GET | Dataset metadata and appliance summaries |
| `/api/dataset/series` | GET | Dataset window with ground truth and predictions |
| `/api/model/comparison` | GET | Baseline versus refined evaluation metrics |
| `/api/alerts` | GET | Recent power-quality alerts |
| `/ws` | WS | Real-time telemetry updates |

The `/api/db/readings` endpoint accepts `start`, `end`, `limit`, `offset`, `order`, and `status`.

## Energy Calculation

Voltix validates timestamp-based energy using:

```text
Energy (kWh) = Sum(Power (W) x elapsed time (seconds)) / 3,600,000
```

Database summaries use actual neighboring timestamps, ignore invalid gaps longer than five minutes, and provide both:

- meter cumulative span: `energy_kwh_span`
- timestamp-integrated aggregate power: `energy_kwh_integrated`

When a meter cumulative reading is available, compare it against these calculated values. The cumulative meter reading should be treated as the primary hardware reference.

## Known Limitations

- Saved bundles use historical iAWE/PlugLoad feature distributions; results may not generalize to every physical installation.
- An Isolation Forest anomaly is not a confirmed electrical fault diagnosis.
- NILM estimates are probabilistic and should not replace certified power measurement.
- Live feature inference needs sufficient rolling history before the refined services warm up.
- Missing serial data is shown as unavailable or warming up, not as zero consumption.
- Serial hardware availability depends on OS permissions and the configured device path.

## Model Preparation and Retraining

Prepare the unified NILM dataset and retrain all supported model bundles:

```bash
python3 prepare_and_train_models.py
```

Reuse an existing `dataset/nilm_full.csv` and retrain without rebuilding the source dataset:

```bash
python3 prepare_and_train_models.py --train-only
```

After retraining, reload the running backend from the dashboard or call:

```bash
curl -X POST http://localhost:8000/api/model/reload
```

Training requires the bundled `VOLTEX_NILM/VOLTEX_NILM/dataset/` sources. The script updates:

- `dataset/nilm_full.csv` and related reports
- `models/nilm_refined_bundle.joblib`
- `models/forecast_refined_bundle.joblib`
- `models/anomaly_refined_bundle.joblib`
- `models/plugload_classifier_bundle.joblib`
- `models/refined_report.json`

## Project Structure

```text
app.py                      FastAPI application and REST/WebSocket routes
analytics_engine.py         Forecasting, power-quality, and anomaly analytics
serial_manager.py           Serial transport and DATA packet parsing
nilm_features.py            Shared feature construction for ML inference
nilm_service.py             Dataset, bundle loading, and prediction services
prepare_and_train_models.py Dataset preparation and model retraining
config.json                 Runtime serial and threshold settings
database/db_manager.py      SQLite schema, ingestion queue, exports, and summaries
data/                       Runtime database and CSV exports
dataset/                    Unified NILM dataset and reports
models/                     Runtime-trained model bundles
static/                     Browser dashboard assets
VOLTEX_NILM/                Source datasets, training artifacts, scripts, and reports
```

## Troubleshooting

- **Serial device is unavailable:** verify `/dev/ttyS0` or `/dev/ttyUSB0`, run `ls -l /dev/tty*`, and ensure the application user belongs to the `dialout` group.
- **No live readings:** confirm the hardware sends one valid newline-terminated `DATA:` packet per sample and that the EM2M/EM4M value counts are correct.
- **Database is offline:** verify the project directory is writable and the `VOLTIX_DB_PATH` parent directory exists.
- **Models are unavailable:** confirm all `.joblib` files exist under `models/`, then call `/api/model/reload`.
- **The dashboard cannot load assets:** serve the app through FastAPI; opening `static/index.html` directly may prevent API and WebSocket connections.

## Validation

Use:

```bash
python3 -m py_compile app.py analytics_engine.py db.py database/db_manager.py nilm_features.py nilm_service.py serial_manager.py
node --check static/app.js
node --check static/dashboards.js
python3 app.py
```

Open `http://localhost:8000/docs` for the interactive FastAPI documentation.

## License and Disclaimer

Add the repository license before distributing the project as an installed or commercial product. NILM and anomaly predictions are decision-support estimates, not certified electrical measurements or fault diagnoses.
