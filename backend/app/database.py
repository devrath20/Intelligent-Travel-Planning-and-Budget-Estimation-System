import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import get_settings


def connect() -> sqlite3.Connection:
    database_path = Path(get_settings().database_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database() -> None:
    with connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                destination TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                travelers INTEGER NOT NULL,
                currency TEXT NOT NULL,
                total_estimate REAL NOT NULL,
                plan_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def save_trip(plan: dict[str, Any]) -> int:
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO trips
                (destination, start_date, end_date, travelers, currency, total_estimate, plan_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan["destination"],
                plan["start_date"],
                plan["end_date"],
                plan["travelers"],
                plan["currency"],
                plan["budget"]["total"],
                json.dumps(plan),
            ),
        )
        return int(cursor.lastrowid)


def recent_trips(limit: int = 8) -> list[dict[str, Any]]:
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT id, destination, start_date, end_date, travelers, currency,
                   total_estimate, created_at
            FROM trips ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]
