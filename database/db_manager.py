"""Persistent SQLite storage for VOLTIX.AI telemetry.

Design notes
------------
* The serial reader thread never touches the database directly. ``save_telemetry``
  validates the packet, enqueues it, and returns immediately; a dedicated writer
  thread commits batches so a slow disk cannot stall UART reception.
* ``timestamp_ms`` is UNIQUE, so a packet with a timestamp that is already stored
  is reported as a duplicate instead of corrupting the series.
* Invalid packets (non-numeric, NaN/inf, out-of-range electrical values, absurd
  timestamps) are rejected at enqueue time and counted in the status report.
* The schema stores raw meter values only. Aggregate derived quantities
  (total kW/kVAr/kVA, combined PF) are computed on CSV export for ML use.
"""

import math
import os
import queue
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Integer,
    JSON,
    String,
    Text,
    create_engine,
    desc,
    event,
    func,
    select,
    text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "voltix_energy.db"
DEFAULT_CSV_DIR = PROJECT_ROOT / "data"
EXPECTED_SAMPLE_INTERVAL_MS = 1000

# Sanity limits used to reject obviously corrupt packets. They are deliberately
# generous so unusual but real installations are not rejected.
_EM2M_RANGES: Dict[str, Tuple[float, float]] = {
    "v": (0.0, 1000.0),
    "i": (0.0, 10000.0),
    "pf": (-1.0, 1.0),
    "hz": (0.0, 100.0),
    "kw": (-1.0e6, 1.0e6),
    "kvar": (-1.0e6, 1.0e6),
    "kva": (0.0, 1.0e6),
    "kwh": (0.0, 1.0e9),
    "kvarh": (0.0, 1.0e9),
    "kvah": (0.0, 1.0e9),
}

_EM4M_RANGES: Dict[str, Tuple[float, float]] = {
    "v1": (0.0, 1000.0),
    "v2": (0.0, 1000.0),
    "v3": (0.0, 1000.0),
    "i1": (0.0, 10000.0),
    "i2": (0.0, 10000.0),
    "i3": (0.0, 10000.0),
    "pf": (-1.0, 1.0),
    "hz": (0.0, 100.0),
    "kw": (-1.0e6, 1.0e6),
    "kvar": (-1.0e6, 1.0e6),
    "kva": (0.0, 1.0e6),
    "kwh": (0.0, 1.0e9),
    "kvarh": (0.0, 1.0e9),
}

_MIN_VALID_TIMESTAMP_MS = 1_577_836_800_000  # 2020-01-01T00:00:00Z
_MAX_FUTURE_SKEW_MS = 5 * 60 * 1000  # allow small clock skew, reject bogus future stamps

TELEMETRY_COLUMNS = [
    "id",
    "timestamp_ms",
    "recorded_at",
    "raw_line",
    "em2m_v",
    "em2m_i",
    "em2m_pf",
    "em2m_hz",
    "em2m_kw",
    "em2m_kvar",
    "em2m_kva",
    "em2m_kwh",
    "em2m_kvarh",
    "em2m_kvah",
    "em4m_v1",
    "em4m_v2",
    "em4m_v3",
    "em4m_i1",
    "em4m_i2",
    "em4m_i3",
    "em4m_pf",
    "em4m_hz",
    "em4m_kw",
    "em4m_kvar",
    "em4m_kva",
    "em4m_kwh",
    "em4m_kvarh",
    "total_kw",
    "health_score",
    "machine_status",
    "pvur",
    "pcur",
    "hourly_cost",
    "carbon_emitted_kg",
]


def _load_dotenv_file(path: Path = ENV_PATH) -> None:
    """Load key=value pairs from a local .env file without overriding real env vars."""
    if not path.exists():
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception as e:
        print(f"[DB] Failed reading .env file: {e}")


def sanitize_db_url(url: str) -> str:
    """Mask password in a database URL for safe logging."""
    return re.sub(r"(://[^:/@]+:)([^@]+)(@)", r"\1***\3", url)


class Base(DeclarativeBase):
    pass


class TelemetryRecord(Base):
    __tablename__ = "telemetry_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
    # One row per sampling instant; UNIQUE also acts as the duplicate guard.
    timestamp_ms: Mapped[int] = mapped_column(BigInteger, index=True, unique=True)
    raw_line: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # EM2M (single-phase)
    em2m_v: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_i: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_pf: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_hz: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kw: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kvar: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kva: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kvarh: Mapped[float] = mapped_column(Float, default=0.0)
    em2m_kvah: Mapped[float] = mapped_column(Float, default=0.0)

    # EM4M (three-phase)
    em4m_v1: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_v2: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_v3: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_i1: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_i2: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_i3: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_pf: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_hz: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_kw: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_kvar: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_kva: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    em4m_kvarh: Mapped[float] = mapped_column(Float, default=0.0)

    # Computed summary fields (stored for fast dashboard/analytics queries)
    total_kw: Mapped[float] = mapped_column(Float, default=0.0)
    health_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    machine_status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    pvur: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pcur: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    hourly_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    carbon_emitted_kg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class PowerQualityAlert(Base):
    __tablename__ = "power_quality_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True
    )
    level: Mapped[str] = mapped_column(String(32), index=True)
    alert_type: Mapped[str] = mapped_column(String(128))
    message: Mapped[str] = mapped_column(Text)
    total_kw: Mapped[float] = mapped_column(Float, default=0.0)
    pvur: Mapped[float] = mapped_column(Float, default=0.0)
    pcur: Mapped[float] = mapped_column(Float, default=0.0)
    pf: Mapped[float] = mapped_column(Float, default=0.0)
    hz: Mapped[float] = mapped_column(Float, default=0.0)


class AppSetting(Base):
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    config_json: Mapped[Dict[str, Any]] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class DatabaseManager:
    def __init__(
        self,
        db_path: Optional[str] = None,
        csv_dir: Optional[str] = None,
        max_queue: int = 1000,
    ):
        _load_dotenv_file()
        env_path = os.environ.get("VOLTIX_DB_PATH")
        self.db_path = Path(db_path or env_path or DEFAULT_DB_PATH).expanduser()
        self.csv_dir = Path(
            csv_dir or os.environ.get("VOLTIX_CSV_DIR") or DEFAULT_CSV_DIR
        ).expanduser()
        self.max_queue = max_queue
        self.database_url = f"sqlite:///{self.db_path.as_posix()}"

        self.engine = None
        self.SessionLocal = None
        self.is_connected = False
        self.last_error: Optional[str] = None
        self._last_alert_signature: Optional[str] = None

        # Ingestion counters (visible through /api/db/status)
        self.inserted_count = 0
        self.duplicate_count = 0
        self.invalid_count = 0
        self.failed_count = 0
        self.dropped_count = 0
        self.last_write_ms: Optional[int] = None
        self.last_write_at: Optional[float] = None

        self._queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue(
            maxsize=max_queue
        )
        self._writer_thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ setup
    def init_db(self) -> bool:
        """Create the SQLite file/tables, enable WAL, and start the writer thread."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.csv_dir.mkdir(parents=True, exist_ok=True)

            engine = create_engine(
                self.database_url,
                connect_args={"check_same_thread": False, "timeout": 15},
                pool_pre_ping=True,
            )

            @event.listens_for(engine, "connect")
            def _set_sqlite_pragmas(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                try:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
                    cursor.execute("PRAGMA busy_timeout=15000")
                finally:
                    cursor.close()

            Base.metadata.create_all(bind=engine)

            self.engine = engine
            self.SessionLocal = sessionmaker(
                bind=engine, autoflush=False, expire_on_commit=False
            )
            self.is_connected = True
            self.last_error = None

            if self._writer_thread is None or not self._writer_thread.is_alive():
                self._writer_thread = threading.Thread(
                    target=self._writer_loop,
                    name="voltix-db-writer",
                    daemon=True,
                )
                self._writer_thread.start()

            print(f"[DB] SQLite ready: {self.db_path}")
            return True
        except Exception as e:
            self.is_connected = False
            self.last_error = str(e)
            print(f"[DB] SQLite initialization failed ({self.db_path}): {e}")
            return False

    def close(self) -> None:
        """Flush queued writes, stop the writer thread, and dispose the engine."""
        self.is_connected = False
        writer = self._writer_thread
        if writer is not None and writer.is_alive():
            try:
                self._queue.put(None, timeout=2)
            except queue.Full:
                self.last_error = "Write queue full during shutdown"
            writer.join(timeout=10)
        self._writer_thread = None
        if self.engine is not None:
            self.engine.dispose()
            self.engine = None
        self.SessionLocal = None

    # -------------------------------------------------------------- ingestion
    def save_telemetry(
        self,
        timestamp_ms: int,
        em2m: Dict[str, Any],
        em4m: Dict[str, Any],
        raw_line: str,
        analytics_snapshot: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Validate and enqueue one reading. Never blocks the serial reader."""
        if not self.is_connected:
            return False

        try:
            item = self._build_queue_item(
                timestamp_ms, em2m, em4m, raw_line, analytics_snapshot
            )
        except ValueError as e:
            self.invalid_count += 1
            self.last_error = f"Invalid telemetry rejected: {e}"
            return False

        try:
            self._queue.put_nowait(item)
            return True
        except queue.Full:
            self.dropped_count += 1
            self.last_error = "Write queue full: telemetry packet dropped"
            return False

    def _build_queue_item(
        self,
        timestamp_ms: Any,
        em2m: Dict[str, Any],
        em4m: Dict[str, Any],
        raw_line: Any,
        analytics_snapshot: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        now_ms = int(time.time() * 1000)
        try:
            ts = int(timestamp_ms)
        except (TypeError, ValueError):
            raise ValueError(f"timestamp_ms is not an integer ({timestamp_ms!r})")
        if ts < _MIN_VALID_TIMESTAMP_MS:
            raise ValueError(f"timestamp_ms {ts} predates 2020-01-01")
        if ts > now_ms + _MAX_FUTURE_SKEW_MS:
            raise ValueError(f"timestamp_ms {ts} is in the future")

        normalized_em2m = self._normalize_meter(em2m, _EM2M_RANGES, "EM2M")
        normalized_em4m = self._normalize_meter(em4m, _EM4M_RANGES, "EM4M")

        snapshot = analytics_snapshot or {}
        health_data = snapshot.get("health") or {}
        diag_data = snapshot.get("machine_diagnostics") or {}
        anom_data = snapshot.get("anomalies") or {}
        cost_data = snapshot.get("cost_carbon") or {}
        alerts = anom_data.get("alerts") or []

        return {
            "timestamp_ms": ts,
            "raw_line": str(raw_line or "")[:4096],
            "em2m": normalized_em2m,
            "em4m": normalized_em4m,
            "total_kw": round(
                normalized_em4m.get("kw", 0.0) + normalized_em2m.get("kw", 0.0), 2
            ),
            "health_score": _safe_float(health_data.get("score")),
            "machine_status": _safe_str(diag_data.get("machine_status")),
            "pvur": _safe_float(anom_data.get("pvur")),
            "pcur": _safe_float(anom_data.get("pcur")),
            "hourly_cost": _safe_float(cost_data.get("hourly_cost")),
            "carbon_emitted_kg": _safe_float(cost_data.get("carbon_emitted_kg")),
            "alerts": [
                {
                    "level": str(a.get("level", "warning")),
                    "type": str(a.get("type", "Unknown")),
                    "message": str(a.get("message", "")),
                }
                for a in alerts
                if isinstance(a, dict)
            ],
        }

    @staticmethod
    def _normalize_meter(
        payload: Dict[str, Any],
        ranges: Dict[str, Tuple[float, float]],
        label: str,
    ) -> Dict[str, float]:
        if not isinstance(payload, dict):
            raise ValueError(f"{label} payload is not an object")
        out: Dict[str, float] = {}
        for key, (low, high) in ranges.items():
            raw = payload.get(key, 0.0)
            try:
                value = float(raw)
            except (TypeError, ValueError):
                raise ValueError(f"{label}.{key} is not numeric ({raw!r})")
            if not math.isfinite(value):
                raise ValueError(f"{label}.{key} is not finite ({value!r})")
            if value < low or value > high:
                raise ValueError(
                    f"{label}.{key}={value} outside plausible range [{low}, {high}]"
                )
            out[key] = value
        return out

    # ----------------------------------------------------------------- writer
    def _writer_loop(self) -> None:
        while True:
            try:
                first = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if first is None:
                # Shutdown: drain whatever is already queued, then exit.
                self._queue.task_done()
                batch: List[Dict[str, Any]] = []
                while True:
                    try:
                        item = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    self._queue.task_done()
                    if item is not None:
                        batch.append(item)
                if batch:
                    self._write_batch(batch)
                return

            batch = [first]
            sentinel_seen = False
            deadline = time.time() + 0.2
            while len(batch) < 50 and time.time() < deadline:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    self._queue.task_done()
                    sentinel_seen = True
                    break
                batch.append(item)

            self._write_batch(batch)
            for _ in batch:
                self._queue.task_done()
            if sentinel_seen:
                return

    def _write_batch(self, items: List[Dict[str, Any]]) -> None:
        if not items or self.SessionLocal is None:
            return

        inserted = duplicates = 0
        inserted_timestamps: List[int] = []
        try:
            with self.SessionLocal() as session:
                timestamps = [item["timestamp_ms"] for item in items]
                existing = set(
                    session.scalars(
                        select(TelemetryRecord.timestamp_ms).where(
                            TelemetryRecord.timestamp_ms.in_(timestamps)
                        )
                    ).all()
                )
                seen = set(existing)
                for item in items:
                    ts = item["timestamp_ms"]
                    if ts in seen:
                        duplicates += 1
                        continue
                    seen.add(ts)
                    session.add(self._build_record(item))
                    self._add_alerts(session, item)
                    inserted += 1
                    inserted_timestamps.append(ts)
                session.commit()
        except Exception as e:
            self.last_error = f"Batch write failed, retrying individually: {e}"
            self._retry_individually(items)
            return

        self._record_write_result(inserted, duplicates, 0, inserted_timestamps)

    def _retry_individually(self, items: List[Dict[str, Any]]) -> None:
        if self.SessionLocal is None:
            return
        inserted = duplicates = failed = 0
        inserted_timestamps: List[int] = []
        for item in items:
            ts = item["timestamp_ms"]
            try:
                with self.SessionLocal() as session:
                    already = session.scalar(
                        select(func.count(TelemetryRecord.id)).where(
                            TelemetryRecord.timestamp_ms == ts
                        )
                    )
                    if already:
                        duplicates += 1
                        continue
                    session.add(self._build_record(item))
                    self._add_alerts(session, item)
                    session.commit()
                inserted += 1
                inserted_timestamps.append(ts)
            except IntegrityError:
                duplicates += 1
            except Exception as e:
                failed += 1
                self.last_error = f"Failed saving telemetry at {ts}: {e}"
                print(f"[DB] Failed saving telemetry at {ts}: {e}")
        self._record_write_result(inserted, duplicates, failed, inserted_timestamps)

    def _build_record(self, item: Dict[str, Any]) -> TelemetryRecord:
        em2m = item["em2m"]
        em4m = item["em4m"]
        return TelemetryRecord(
            recorded_at=datetime.now(timezone.utc),
            timestamp_ms=item["timestamp_ms"],
            raw_line=item["raw_line"],
            em2m_v=em2m["v"],
            em2m_i=em2m["i"],
            em2m_pf=em2m["pf"],
            em2m_hz=em2m["hz"],
            em2m_kw=em2m["kw"],
            em2m_kvar=em2m["kvar"],
            em2m_kva=em2m["kva"],
            em2m_kwh=em2m["kwh"],
            em2m_kvarh=em2m["kvarh"],
            em2m_kvah=em2m["kvah"],
            em4m_v1=em4m["v1"],
            em4m_v2=em4m["v2"],
            em4m_v3=em4m["v3"],
            em4m_i1=em4m["i1"],
            em4m_i2=em4m["i2"],
            em4m_i3=em4m["i3"],
            em4m_pf=em4m["pf"],
            em4m_hz=em4m["hz"],
            em4m_kw=em4m["kw"],
            em4m_kvar=em4m["kvar"],
            em4m_kva=em4m["kva"],
            em4m_kwh=em4m["kwh"],
            em4m_kvarh=em4m["kvarh"],
            total_kw=item["total_kw"],
            health_score=item["health_score"],
            machine_status=item["machine_status"],
            pvur=item["pvur"],
            pcur=item["pcur"],
            hourly_cost=item["hourly_cost"],
            carbon_emitted_kg=item["carbon_emitted_kg"],
        )

    def _add_alerts(self, session, item: Dict[str, Any]) -> None:
        alerts = item.get("alerts") or []
        signature = "|".join(f"{a.get('level')}:{a.get('type')}" for a in alerts)
        # Persist a new alert row only when the set of active alerts changes.
        if alerts and signature != self._last_alert_signature:
            for alert in alerts:
                session.add(
                    PowerQualityAlert(
                        level=alert["level"],
                        alert_type=alert["type"],
                        message=alert["message"],
                        total_kw=item["total_kw"],
                        pvur=item["pvur"] or 0.0,
                        pcur=item["pcur"] or 0.0,
                        pf=item["em4m"]["pf"],
                        hz=item["em4m"]["hz"],
                    )
                )
        self._last_alert_signature = signature if alerts else None

    def _record_write_result(
        self,
        inserted: int,
        duplicates: int,
        failed: int,
        inserted_timestamps: List[int],
    ) -> None:
        self.inserted_count += inserted
        self.duplicate_count += duplicates
        self.failed_count += failed
        if inserted_timestamps:
            self.last_write_ms = max(inserted_timestamps)
            self.last_write_at = time.time()

    # ------------------------------------------------------------------ reads
    def get_status(self) -> Dict[str, Any]:
        telemetry_count = 0
        alert_count = 0
        first_ts: Optional[int] = None
        last_ts: Optional[int] = None
        if self.is_connected and self.SessionLocal is not None:
            try:
                with self.SessionLocal() as session:
                    telemetry_count = (
                        session.scalar(select(func.count(TelemetryRecord.id))) or 0
                    )
                    alert_count = (
                        session.scalar(select(func.count(PowerQualityAlert.id))) or 0
                    )
                    first_ts = session.scalar(
                        select(func.min(TelemetryRecord.timestamp_ms))
                    )
                    last_ts = session.scalar(
                        select(func.max(TelemetryRecord.timestamp_ms))
                    )
            except Exception as e:
                self.last_error = str(e)

        # Count the WAL/SHM sidecars too: in WAL mode most recently committed
        # rows live in the -wal file until the next checkpoint.
        size_bytes = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                candidate = Path(str(self.db_path) + suffix)
                if candidate.exists():
                    size_bytes += candidate.stat().st_size
            except OSError:
                pass

        return {
            "backend": "sqlite",
            "connected": self.is_connected,
            "path": str(self.db_path),
            "size_bytes": int(size_bytes),
            "telemetry_count": int(telemetry_count),
            "alert_count": int(alert_count),
            "first_timestamp_ms": first_ts,
            "last_timestamp_ms": last_ts,
            "queue_depth": self._queue.qsize(),
            "inserted_count": self.inserted_count,
            "duplicate_count": self.duplicate_count,
            "invalid_count": self.invalid_count,
            "failed_count": self.failed_count,
            "dropped_count": self.dropped_count,
            "last_write_ms": self.last_write_ms,
            "last_write_at": self.last_write_at,
            "error": self.last_error,
        }

    def get_readings_count(
        self,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        status_filter: Optional[str] = None,
    ) -> int:
        if not self.is_connected or self.SessionLocal is None:
            return 0
        try:
            query = select(func.count(TelemetryRecord.id))
            if start_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms >= int(start_ms))
            if end_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms <= int(end_ms))
            if status_filter:
                query = query.where(TelemetryRecord.machine_status == status_filter)
            with self.SessionLocal() as session:
                return int(session.scalar(query) or 0)
        except Exception as e:
            self.last_error = str(e)
            return 0

    def get_readings(
        self,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        limit: int = 1000,
        offset: int = 0,
        descending: bool = False,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return full rows (all meter channels) in timestamp order."""
        if not self.is_connected or self.SessionLocal is None:
            return []
        try:
            query = select(TelemetryRecord)
            if start_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms >= int(start_ms))
            if end_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms <= int(end_ms))
            if status_filter:
                query = query.where(TelemetryRecord.machine_status == status_filter)
            order_col = desc(TelemetryRecord.timestamp_ms) if descending else TelemetryRecord.timestamp_ms
            query = (
                query.order_by(order_col)
                .offset(max(0, int(offset)))
                .limit(max(1, int(limit)))
            )
            with self.SessionLocal() as session:
                rows = session.scalars(query).all()
            return [self._record_to_dict(r) for r in rows]
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading readings: {e}")
            return []

    def get_readings_summary(
        self,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return aggregate statistics over the requested database time range."""
        empty = {
            "count": 0,
            "first_timestamp_ms": None,
            "last_timestamp_ms": None,
            "avg_kw": 0.0,
            "peak_kw": 0.0,
            "min_kw": 0.0,
            "avg_voltage_v": 0.0,
            "min_voltage_v": 0.0,
            "max_voltage_v": 0.0,
            "avg_pf": 0.0,
            "avg_hz": 0.0,
            "avg_health_score": 0.0,
            "energy_kwh_span": 0.0,
            "status_counts": {},
        }
        if not self.is_connected or self.SessionLocal is None:
            return empty
        try:
            with self.SessionLocal() as session:
                row = session.execute(
                    text(
                        """
                        SELECT
                            COUNT(*) AS cnt,
                            MIN(timestamp_ms) AS first_ts,
                            MAX(timestamp_ms) AS last_ts,
                            AVG(total_kw) AS avg_kw,
                            MAX(total_kw) AS peak_kw,
                            MIN(total_kw) AS min_kw,
                            AVG(CASE WHEN em4m_v1 > 10 THEN em4m_v1 ELSE em2m_v END) AS avg_v,
                            MIN(CASE WHEN em4m_v1 > 10 THEN em4m_v1 ELSE em2m_v END) AS min_v,
                            MAX(CASE WHEN em4m_v1 > 10 THEN em4m_v1 ELSE em2m_v END) AS max_v,
                            AVG(CASE WHEN em4m_pf > 0 THEN em4m_pf ELSE em2m_pf END) AS avg_pf,
                            AVG(CASE WHEN em4m_hz > 10 THEN em4m_hz ELSE em2m_hz END) AS avg_hz,
                            AVG(health_score) AS avg_health,
                            (MAX(em4m_kwh) - MIN(em4m_kwh)) + (MAX(em2m_kwh) - MIN(em2m_kwh)) AS kwh_span
                        FROM telemetry_readings
                        WHERE (:start_ms IS NULL OR timestamp_ms >= :start_ms)
                          AND (:end_ms IS NULL OR timestamp_ms <= :end_ms)
                        """
                    ),
                    {"start_ms": start_ms, "end_ms": end_ms},
                ).mappings().first()

                status_rows = session.execute(
                    text(
                        """
                        SELECT COALESCE(machine_status, 'UNKNOWN') AS st, COUNT(*) AS c
                        FROM telemetry_readings
                        WHERE (:start_ms IS NULL OR timestamp_ms >= :start_ms)
                          AND (:end_ms IS NULL OR timestamp_ms <= :end_ms)
                        GROUP BY COALESCE(machine_status, 'UNKNOWN')
                        """
                    ),
                    {"start_ms": start_ms, "end_ms": end_ms},
                ).all()

                integrated_row = session.execute(
                    text(
                        """
                        WITH ordered AS (
                            SELECT timestamp_ms,
                                   total_kw,
                                   LAG(timestamp_ms) OVER (ORDER BY timestamp_ms) AS prev_ts,
                                   LAG(total_kw) OVER (ORDER BY timestamp_ms) AS prev_kw
                            FROM telemetry_readings
                            WHERE (:start_ms IS NULL OR timestamp_ms >= :start_ms)
                              AND (:end_ms IS NULL OR timestamp_ms <= :end_ms)
                        )
                        SELECT COALESCE(SUM(
                            ((prev_kw + total_kw) / 2.0)
                            * (MAX(timestamp_ms - prev_ts, 0) / 3600000.0)
                        ), 0.0) AS integrated_kwh
                        FROM ordered
                        WHERE prev_ts IS NOT NULL
                          AND timestamp_ms > prev_ts
                          AND timestamp_ms - prev_ts <= 300000
                        """
                    ),
                    {"start_ms": start_ms, "end_ms": end_ms},
                ).mappings().first()

            if not row or not row["cnt"]:
                return empty

            return {
                "count": int(row["cnt"]),
                "first_timestamp_ms": int(row["first_ts"]) if row["first_ts"] is not None else None,
                "last_timestamp_ms": int(row["last_ts"]) if row["last_ts"] is not None else None,
                "avg_kw": round(float(row["avg_kw"] or 0.0), 4),
                "peak_kw": round(float(row["peak_kw"] or 0.0), 4),
                "min_kw": round(float(row["min_kw"] or 0.0), 4),
                "avg_voltage_v": round(float(row["avg_v"] or 0.0), 2),
                "min_voltage_v": round(float(row["min_v"] or 0.0), 2),
                "max_voltage_v": round(float(row["max_v"] or 0.0), 2),
                "avg_pf": round(float(row["avg_pf"] or 0.0), 3),
                "avg_hz": round(float(row["avg_hz"] or 0.0), 2),
                "avg_health_score": round(float(row["avg_health"] or 0.0), 1),
                "energy_kwh_span": round(float(row["kwh_span"] or 0.0), 3),
                "energy_kwh_integrated": round(float(integrated_row["integrated_kwh"] or 0.0), 3) if integrated_row else 0.0,
                "status_counts": {str(st): int(c) for st, c in status_rows},
            }
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading summary: {e}")
            return empty

    def get_readings_series(
        self,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        max_points: int = 360,
    ) -> List[Dict[str, Any]]:
        """Return a uniformly downsampled historical series for charts."""
        if not self.is_connected or self.SessionLocal is None:
            return []
        try:
            query = select(TelemetryRecord)
            if start_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms >= int(start_ms))
            if end_ms is not None:
                query = query.where(TelemetryRecord.timestamp_ms <= int(end_ms))
            query = query.order_by(TelemetryRecord.timestamp_ms)
            with self.SessionLocal() as session:
                rows = session.scalars(query).all()
            if not rows:
                return []
            step = max(1, (len(rows) + max_points - 1) // max(10, int(max_points)))
            sampled = rows[::step]
            return [
                {
                    "timestamp_ms": r.timestamp_ms,
                    "total_kw": r.total_kw,
                    "em4m_kw": r.em4m_kw,
                    "em2m_kw": r.em2m_kw,
                    "v1": r.em4m_v1,
                    "em2m_v": r.em2m_v,
                    "i1": r.em4m_i1,
                    "pf": r.em4m_pf,
                    "hz": r.em4m_hz,
                    "health_score": r.health_score,
                    "machine_status": r.machine_status,
                }
                for r in sampled
            ]
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading series: {e}")
            return []

    def get_recent_history(self, limit: int = 120) -> List[Dict[str, Any]]:
        """Compact series used by the dashboard chart (shape preserved)."""
        if not self.is_connected or self.SessionLocal is None:
            return []
        try:
            with self.SessionLocal() as session:
                rows = session.scalars(
                    select(TelemetryRecord)
                    .order_by(desc(TelemetryRecord.timestamp_ms))
                    .limit(max(1, int(limit)))
                ).all()
            rows.reverse()
            return [
                {
                    "timestamp": r.timestamp_ms,
                    "em4m_kw": r.em4m_kw,
                    "em2m_kw": r.em2m_kw,
                    "total_kw": r.total_kw,
                    "v1": r.em4m_v1,
                    "v2": r.em4m_v2,
                    "v3": r.em4m_v3,
                    "i1": r.em4m_i1,
                    "i2": r.em4m_i2,
                    "i3": r.em4m_i3,
                    "pf4": r.em4m_pf,
                    "hz4": r.em4m_hz,
                }
                for r in rows
            ]
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading history: {e}")
            return []

    def get_recent_alerts(self, limit: int = 50) -> List[Dict[str, Any]]:
        if not self.is_connected or self.SessionLocal is None:
            return []
        try:
            with self.SessionLocal() as session:
                rows = session.scalars(
                    select(PowerQualityAlert)
                    .order_by(desc(PowerQualityAlert.id))
                    .limit(max(1, int(limit)))
                ).all()
            return [
                {
                    "id": r.id,
                    "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
                    "level": r.level,
                    "type": r.alert_type,
                    "message": r.message,
                    "total_kw": r.total_kw,
                    "pvur": r.pvur,
                    "pcur": r.pcur,
                    "pf": r.pf,
                    "hz": r.hz,
                }
                for r in rows
            ]
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading alerts: {e}")
            return []

    # ---------------------------------------------------------- data quality
    def detect_missing_data(
        self,
        expected_interval_ms: int = EXPECTED_SAMPLE_INTERVAL_MS,
        tolerance_ratio: float = 1.5,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        max_gaps: int = 1000,
    ) -> Dict[str, Any]:
        """Find sampling gaps by comparing consecutive timestamps to the expected interval."""
        result: Dict[str, Any] = {
            "expected_interval_ms": int(expected_interval_ms),
            "tolerance_ratio": float(tolerance_ratio),
            "threshold_ms": None,
            "readings": 0,
            "gap_count": 0,
            "total_missing": 0,
            "largest_gap_ms": 0,
            "gaps": [],
        }
        if not self.is_connected or self.SessionLocal is None or expected_interval_ms <= 0:
            result["error"] = self.last_error or "Database not connected"
            return result

        threshold = int(expected_interval_ms * float(tolerance_ratio))
        result["threshold_ms"] = threshold
        try:
            with self.SessionLocal() as session:
                result["readings"] = int(
                    session.scalar(
                        select(func.count(TelemetryRecord.id)).where(
                            *(
                                []
                                if start_ms is None
                                else [TelemetryRecord.timestamp_ms >= int(start_ms)]
                            ),
                            *(
                                []
                                if end_ms is None
                                else [TelemetryRecord.timestamp_ms <= int(end_ms)]
                            ),
                        )
                    )
                    or 0
                )
                rows = session.execute(
                    text(
                        """
                        WITH ordered AS (
                            SELECT timestamp_ms,
                                   LAG(timestamp_ms) OVER (ORDER BY timestamp_ms) AS prev_ms
                            FROM telemetry_readings
                            WHERE (:start_ms IS NULL OR timestamp_ms >= :start_ms)
                              AND (:end_ms IS NULL OR timestamp_ms <= :end_ms)
                        )
                        SELECT prev_ms, timestamp_ms
                        FROM ordered
                        WHERE prev_ms IS NOT NULL
                          AND (timestamp_ms - prev_ms) > :threshold
                        ORDER BY prev_ms
                        LIMIT :max_gaps
                        """
                    ),
                    {
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "threshold": threshold,
                        "max_gaps": max(1, int(max_gaps)),
                    },
                ).all()
        except Exception as e:
            self.last_error = str(e)
            result["error"] = str(e)
            return result

        for prev_ms, ts in rows:
            duration = int(ts) - int(prev_ms)
            missing = max(0, round(duration / expected_interval_ms) - 1)
            result["gaps"].append(
                {
                    "previous_ms": int(prev_ms),
                    "resumed_ms": int(ts),
                    "duration_ms": duration,
                    "missing_count": int(missing),
                }
            )
            result["total_missing"] += int(missing)
            result["largest_gap_ms"] = max(result["largest_gap_ms"], duration)
        result["gap_count"] = len(result["gaps"])
        return result

    # ------------------------------------------------------------ CSV export
    def export_csv(
        self,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        output_path: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Export stored readings to CSV, including derived aggregate channels."""
        if not self.is_connected:
            return {"status": "error", "error": "Database not connected"}

        path = Path(output_path) if output_path else self.csv_dir / "aggregate_readings.csv"
        path.parent.mkdir(parents=True, exist_ok=True)

        try:
            fetch_limit = limit if limit and limit > 0 else 1_000_000
            rows = self.get_readings(
                start_ms=start_ms, end_ms=end_ms, limit=fetch_limit, offset=0
            )
            if not rows:
                header = TELEMETRY_COLUMNS + [
                    "timestamp_iso",
                    "aggregate_kw",
                    "aggregate_kvar",
                    "aggregate_kva",
                    "aggregate_pf",
                    "aggregate_hz",
                ]
                pd.DataFrame(columns=header).to_csv(path, index=False)
                return {
                    "status": "ok",
                    "path": str(path),
                    "rows": 0,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "columns": header,
                }

            df = pd.DataFrame(rows)

            # Readable UTC timestamp alongside the epoch milliseconds.
            if "timestamp_ms" in df.columns:
                df["timestamp_iso"] = pd.to_datetime(
                    df["timestamp_ms"], unit="ms", utc=True
                ).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

            # Aggregate (whole-site) electrical quantities for NILM training.
            for col in ("em2m_kw", "em4m_kw"):
                if col not in df.columns:
                    df[col] = 0.0
            for col in ("em2m_kvar", "em4m_kvar", "em2m_kva", "em4m_kva"):
                if col not in df.columns:
                    df[col] = 0.0

            df["aggregate_kw"] = (df["em2m_kw"] + df["em4m_kw"]).round(4)
            df["aggregate_kvar"] = (df["em2m_kvar"] + df["em4m_kvar"]).round(4)
            df["aggregate_kva"] = (df["em2m_kva"] + df["em4m_kva"]).round(4)
            df["aggregate_pf"] = (
                df["aggregate_kw"] / df["aggregate_kva"].where(df["aggregate_kva"] > 0)
            ).round(4)
            df["aggregate_pf"] = df["aggregate_pf"].fillna(0.0)
            df["aggregate_voltage_v"] = df["em4m_v1"].where(
                df["em4m_v1"] > 10.0, df.get("em2m_v", 0.0)
            )
            df["aggregate_hz"] = df["em4m_hz"].where(
                df["em4m_hz"] > 0, df.get("em2m_hz", 0.0)
            )

            ordered = [c for c in TELEMETRY_COLUMNS if c in df.columns]
            ordered += [c for c in df.columns if c not in ordered]
            df = df[ordered]

            df.to_csv(path, index=False)
            return {
                "status": "ok",
                "path": str(path),
                "rows": int(len(df)),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "columns": list(df.columns),
            }
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] CSV export failed: {e}")
            return {"status": "error", "error": str(e)}

    # -------------------------------------------------------------- settings
    def load_settings(self) -> Optional[Dict[str, Any]]:
        if not self.is_connected or self.SessionLocal is None:
            return None
        try:
            with self.SessionLocal() as session:
                row = session.get(AppSetting, 1)
                if row and isinstance(row.config_json, dict):
                    return dict(row.config_json)
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed loading settings: {e}")
        return None

    def save_settings(self, config: Dict[str, Any]) -> bool:
        if not self.is_connected or self.SessionLocal is None:
            return False
        try:
            with self.SessionLocal() as session:
                row = session.get(AppSetting, 1)
                if row is None:
                    row = AppSetting(id=1, config_json=dict(config))
                    session.add(row)
                else:
                    row.config_json = dict(config)
                    row.updated_at = datetime.now(timezone.utc)
                session.commit()
            return True
        except Exception as e:
            self.last_error = str(e)
            print(f"[DB] Failed saving settings: {e}")
            return False

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _record_to_dict(r: TelemetryRecord) -> Dict[str, Any]:
        return {
            "id": r.id,
            "timestamp_ms": r.timestamp_ms,
            "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
            "raw_line": r.raw_line,
            "em2m_v": r.em2m_v,
            "em2m_i": r.em2m_i,
            "em2m_pf": r.em2m_pf,
            "em2m_hz": r.em2m_hz,
            "em2m_kw": r.em2m_kw,
            "em2m_kvar": r.em2m_kvar,
            "em2m_kva": r.em2m_kva,
            "em2m_kwh": r.em2m_kwh,
            "em2m_kvarh": r.em2m_kvarh,
            "em2m_kvah": r.em2m_kvah,
            "em4m_v1": r.em4m_v1,
            "em4m_v2": r.em4m_v2,
            "em4m_v3": r.em4m_v3,
            "em4m_i1": r.em4m_i1,
            "em4m_i2": r.em4m_i2,
            "em4m_i3": r.em4m_i3,
            "em4m_pf": r.em4m_pf,
            "em4m_hz": r.em4m_hz,
            "em4m_kw": r.em4m_kw,
            "em4m_kvar": r.em4m_kvar,
            "em4m_kva": r.em4m_kva,
            "em4m_kwh": r.em4m_kwh,
            "em4m_kvarh": r.em4m_kvarh,
            "total_kw": r.total_kw,
            "health_score": r.health_score,
            "machine_status": r.machine_status,
            "pvur": r.pvur,
            "pcur": r.pcur,
            "hourly_cost": r.hourly_cost,
            "carbon_emitted_kg": r.carbon_emitted_kg,
        }


def _safe_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _safe_str(value: Any) -> Optional[str]:
    return None if value is None else str(value)[:64]
