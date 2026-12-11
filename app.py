import os
import json
import asyncio
import time
from collections import deque
from typing import List, Dict, Any, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from analytics_engine import PredictiveAnalyticsEngine
from db import DatabaseManager
from nilm_service import nilm_service
from serial_manager import SerialManager

app = FastAPI(title="Industrial Energy Monitor & Predictive Analytics", version="2.0.0")

# Setup components
db = DatabaseManager()
analytics = PredictiveAnalyticsEngine(history_len=200)
serial_mgr = SerialManager(port=analytics.serial_port, baud_rate=analytics.baud_rate)

# Rolling history for frontend charts on connection
history_buffer = deque(maxlen=120)

# Active WebSocket clients
connected_clients: List[WebSocket] = []

def on_serial_packet(em2m, em4m, raw_line):
    analytics.push_data(em2m, em4m)
    now_ms = int(time.time() * 1000)

    # Snapshot for chart histories
    history_buffer.append({
        "timestamp": now_ms,
        "em4m_kw": em4m.get('kw', 0.0),
        "em2m_kw": em2m.get('kw', 0.0),
        "total_kw": round(float(em4m.get('kw', 0.0)) + float(em2m.get('kw', 0.0)), 2),
        "v1": em4m.get('v1', 0.0),
        "v2": em4m.get('v2', 0.0),
        "v3": em4m.get('v3', 0.0),
        "i1": em4m.get('i1', 0.0),
        "i2": em4m.get('i2', 0.0),
        "i3": em4m.get('i3', 0.0),
        "pf4": em4m.get('pf', 1.0),
        "hz4": em4m.get('hz', 50.0)
    })

    # Persist the reading (non-blocking: queued to the DB writer thread)
    if db.is_connected:
        snapshot = analytics.get_full_analytics(em2m, em4m)
        db.save_telemetry(now_ms, em2m, em4m, raw_line, snapshot)

serial_mgr.register_callback(on_serial_packet)

# Background task to broadcast websocket updates
async def websocket_broadcast_worker():
    while True:
        try:
            if connected_clients:
                latest_analytics = analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)
                payload = {
                    "type": "telemetry_update",
                    "timestamp": int(time.time() * 1000),
                    "is_connected": serial_mgr.is_connected,
                    "status_msg": serial_mgr.status_message,
                    "raw_line": serial_mgr.last_raw_line,
                    "rx_count": serial_mgr.rx_count,
                    "last_update_ms": serial_mgr.last_update_ms,
                    "em2m": serial_mgr.latest_em2m,
                    "em4m": serial_mgr.latest_em4m,
                    "analytics": latest_analytics,
                    "thresholds": analytics.get_config()
                }
                
                # Send to all connected clients
                disconnected = []
                for ws in connected_clients:
                    try:
                        await ws.send_json(payload)
                    except Exception:
                        disconnected.append(ws)
                
                for ws in disconnected:
                    if ws in connected_clients:
                        connected_clients.remove(ws)
        except Exception as e:
            print(f"Error in broadcast loop: {e}")

        await asyncio.sleep(0.3) # 3.3 Hz broadcast

@app.on_event("startup")
async def startup_event():
    db.init_db()
    if db.is_connected:
        for item in db.get_recent_history(limit=120):
            history_buffer.append(item)
        seed_rows = db.get_readings(limit=200, descending=True)
        if seed_rows:
            seed_rows.reverse()
            analytics.seed_from_db_rows(seed_rows)
    serial_mgr.start()
    asyncio.create_task(websocket_broadcast_worker())

@app.on_event("shutdown")
def shutdown_event():
    serial_mgr.stop()
    db.close()

# --- REST APIs ---

@app.get("/api/status")
async def get_status():
    return {
        "status": "online",
        "is_connected": serial_mgr.is_connected,
        "port": serial_mgr.port,
        "baud": serial_mgr.baud_rate,
        "message": serial_mgr.status_message,
        "rx_count": serial_mgr.rx_count,
        "last_successful_update_ms": serial_mgr.last_update_ms,
        "models_ready": nilm_service.models_ready,
        "model_loading_status": {
            "nilm": nilm_service._nilm_bundle is not None,
            "forecast": nilm_service._forecast_bundle is not None,
            "anomaly": nilm_service._anomaly_bundle is not None,
            "plugload": nilm_service._plugload_bundle is not None,
        },
        "last_raw_line": serial_mgr.last_raw_line,
        "em2m": serial_mgr.latest_em2m,
        "em4m": serial_mgr.latest_em4m,
        "thresholds": analytics.get_config(),
        "database": db.get_status()
    }

@app.get("/api/db/status")
async def get_db_status():
    return db.get_status()

@app.get("/api/history")
async def get_history(limit: int = 120):
    if db.is_connected:
        return db.get_recent_history(limit=limit)
    return list(history_buffer)

@app.get("/api/db/readings")
async def get_db_readings(
    start: Optional[int] = None,
    end: Optional[int] = None,
    limit: int = 1000,
    offset: int = 0,
    order: str = "asc",
    status: Optional[str] = None,
):
    """Full historical rows (all meter channels) for offline analysis / ML / DB table."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    limit = max(1, min(int(limit), 10000))
    descending = str(order).lower() == "desc"
    status_filter = status.strip() if status and status.strip() else None
    total_count = db.get_readings_count(start_ms=start, end_ms=end, status_filter=status_filter)
    rows = db.get_readings(
        start_ms=start,
        end_ms=end,
        limit=limit,
        offset=max(0, int(offset)),
        descending=descending,
        status_filter=status_filter,
    )
    return {
        "total_count": total_count,
        "count": len(rows),
        "limit": limit,
        "offset": max(0, offset),
        "readings": rows,
    }


@app.get("/api/db/summary")
async def get_db_summary(start: Optional[int] = None, end: Optional[int] = None):
    """Aggregate KPI summary over telemetry_readings."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    return db.get_readings_summary(start_ms=start, end_ms=end)


@app.get("/api/db/series")
async def get_db_series(
    start: Optional[int] = None,
    end: Optional[int] = None,
    max_points: int = 360,
):
    """Downsampled historical series for the Database Readings charts."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    max_points = max(20, min(int(max_points), 1500))
    points = db.get_readings_series(start_ms=start, end_ms=end, max_points=max_points)
    return {"count": len(points), "points": points}


@app.get("/api/db/predict")
async def predict_on_db(
    start: Optional[int] = None,
    end: Optional[int] = None,
    limit: int = 15000,
):
    """Run refined NILM disaggregation, load forecasting, and anomaly detection on DB rows."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    limit = max(10, min(int(limit), 25000))
    rows = db.get_readings(start_ms=start, end_ms=end, limit=limit, offset=0, descending=True)
    rows.reverse()
    return await asyncio.to_thread(nilm_service.predict_on_db_readings, rows)


@app.get("/api/dataset/summary")
async def get_dataset_summary():
    """Summary, appliance metadata, and labelled events from dataset/nilm_*."""
    return await asyncio.to_thread(nilm_service.get_dataset_summary)


@app.get("/api/dataset/series")
async def get_dataset_series(
    day: Optional[int] = None,
    event_id: Optional[int] = None,
    max_points: int = 360,
):
    """Sliced time-series from nilm_full.csv with ground truth and refined model predictions."""
    max_points = max(30, min(int(max_points), 1200))
    return await asyncio.to_thread(nilm_service.get_dataset_series, day, event_id, max_points)


@app.get("/api/model/comparison")
async def get_model_comparison():
    """Side-by-side metrics comparing baseline RandomForest vs refined HGBR models."""
    return await asyncio.to_thread(nilm_service.get_model_comparison)


@app.post("/api/model/reload")
async def reload_models():
    """Reload trained model bundles from models/."""
    await asyncio.to_thread(nilm_service.load_models)
    return {"status": "reloaded", "models_ready": nilm_service.models_ready}

@app.get("/api/db/gaps")
async def get_db_gaps(
    start: Optional[int] = None,
    end: Optional[int] = None,
    expected_interval_ms: int = 1000,
    tolerance_ratio: float = 1.5,
):
    """Detect missing readings by scanning timestamp gaps in the database."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    return db.detect_missing_data(
        expected_interval_ms=max(1, int(expected_interval_ms)),
        tolerance_ratio=tolerance_ratio,
        start_ms=start,
        end_ms=end,
    )

@app.get("/api/db/export.csv")
async def export_db_csv(start: Optional[int] = None, end: Optional[int] = None):
    """Export stored readings to data/aggregate_readings.csv and return the file."""
    if not db.is_connected:
        raise HTTPException(status_code=503, detail="Database not connected")
    result = await asyncio.to_thread(db.export_csv, start, end)
    if result.get("status") != "ok":
        raise HTTPException(status_code=500, detail=result.get("error", "CSV export failed"))
    return FileResponse(
        result["path"],
        media_type="text/csv",
        filename="aggregate_readings.csv",
    )

@app.get("/api/alerts")
async def get_alerts(limit: int = 50):
    return db.get_recent_alerts(limit=limit)

@app.get("/api/analytics")
async def get_analytics():
    return analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)

@app.get("/api/models")
async def get_model_status():
    """Model inventory, loading state, features, dataset, and evaluation reports."""
    status = await asyncio.to_thread(nilm_service.get_model_status)
    status["system"] = {
        "meter_connected": serial_mgr.is_connected,
        "backend": "online",
        "database": db.get_status(),
        "last_successful_update_ms": serial_mgr.last_update_ms if hasattr(serial_mgr, "last_update_ms") else None,
    }
    return status

@app.get("/api/nilm/live")
async def get_live_nilm():
    full = analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)
    refined = full.get("refined_live") or {}
    return {
        "available": refined.get("available", False),
        "reason": refined.get("reason"),
        "appliances": refined.get("appliances", []),
        "units": "watts",
        "timestamp_ms": full.get("timestamp"),
    }

@app.get("/api/forecast/live")
async def get_live_forecast():
    full = analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)
    return full.get("forecast", {})

@app.get("/api/anomaly/live")
async def get_live_anomaly():
    full = analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)
    refined = full.get("refined_live") or {}
    anomaly = refined.get("anomaly")
    return {
        "available": anomaly is not None,
        "status": anomaly.get("status") if anomaly else "unavailable",
        "score": anomaly.get("score") if anomaly else None,
        "timestamp_ms": anomaly.get("timestamp_ms") if anomaly else None,
        "measurement_kw": anomaly.get("measurement_kw") if anomaly else None,
        "power_quality": full.get("anomalies", {}),
    }

@app.get("/api/plugload/live")
async def get_live_plugload():
    full = analytics.get_full_analytics(serial_mgr.latest_em2m, serial_mgr.latest_em4m)
    plug = full.get("nilm_live") or {}
    return {
        "available": bool(plug),
        "model_ready": bool(plug.get("model_ready", False)),
        "detected_device": plug.get("detected_device"),
        "confidence": plug.get("confidence"),
        "active_w": plug.get("active_w"),
        "timestamp_ms": full.get("timestamp"),
    }

@app.get("/api/settings")
async def get_settings():
    return analytics.get_config()

class SettingsRequest(BaseModel):
    serial_port: str = None
    baud_rate: int = None
    nominal_voltage: float = None
    contract_demand_kw: float = None
    baseline_healthy_kw: float = None
    mechanical_wear_pct: float = None
    pf_warning_threshold: float = None
    overload_warn_pct: float = None
    sag_threshold_pct: float = None
    swell_threshold_pct: float = None
    pvur_limit: float = None
    pcur_limit: float = None
    frequency_nominal: float = None
    frequency_tolerance: float = None
    tariff_rate_kwh: float = None
    carbon_factor: float = None

@app.post("/api/settings")
async def update_settings(req: SettingsRequest):
    data = {k: v for k, v in req.dict().items() if v is not None}
    cfg = analytics.set_config(**data)
    
    # If serial port or baud rate changed, apply to serial manager
    if "serial_port" in data or "baud_rate" in data:
        serial_mgr.update_port(port=cfg.get("serial_port"), baud_rate=cfg.get("baud_rate"))

    return {
        "status": "updated",
        "config": cfg
    }

@app.post("/api/settings/reset")
async def reset_settings():
    """Reset all configuration parameters back to factory defaults"""
    cfg = analytics.reset_to_defaults()
    serial_mgr.update_port(port=cfg.get("serial_port"), baud_rate=cfg.get("baud_rate"))
    return {
        "status": "reset",
        "config": cfg
    }

@app.post("/api/calibrate-baseline")
async def calibrate_baseline():
    """Calibrate the healthy baseline live from currently running machine load"""
    result = analytics.calibrate_baseline(serial_mgr.latest_em4m)
    return result

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connected_clients.append(websocket)
    try:
        while True:
            # Drain incoming keep-alives or commands if any
            _ = await websocket.receive_text()
    except WebSocketDisconnect:
        if websocket in connected_clients:
            connected_clients.remove(websocket)
    except Exception:
        if websocket in connected_clients:
            connected_clients.remove(websocket)

# Mount static folder
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
async def serve_index():
    index_file = os.path.join(static_dir, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return JSONResponse({"status": "Frontend loading..."})

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)
