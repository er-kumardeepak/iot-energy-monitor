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

Database settings can be configured through environment variables:

```bash
export VOLTIX_DB_PATH=/absolute/path/to/voltix_energy.db
export VOLTIX_CSV_DIR=/absolute/path/to/export/directory
```

The default database is `data/voltix_energy.db`.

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

## Validation

Use:

```bash
python3 -m py_compile app.py analytics_engine.py db.py database/db_manager.py nilm_features.py nilm_service.py serial_manager.py
node --check static/app.js
node --check static/dashboards.js
python3 app.py
```
