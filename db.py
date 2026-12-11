"""Backwards-compatible import shim for the storage layer.

The implementation now lives in ``database/db_manager.py`` and persists to
SQLite (``data/voltix_energy.db`` by default). Existing imports
(``from db import DatabaseManager``) keep working unchanged.
"""

from database.db_manager import (
    AppSetting,
    Base,
    DatabaseManager,
    PowerQualityAlert,
    TelemetryRecord,
    sanitize_db_url,
)

__all__ = [
    "AppSetting",
    "Base",
    "DatabaseManager",
    "PowerQualityAlert",
    "TelemetryRecord",
    "sanitize_db_url",
]
