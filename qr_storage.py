from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3


DATABASE_PATH = Path(__file__).with_name("qr_codes.sqlite3")


def initialize_database():
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS qr_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                qr_type TEXT NOT NULL,
                payload TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                png BLOB NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.commit()


def save_qr(qr_data):
    initialize_database()
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        cursor = connection.execute(
            """
            INSERT INTO qr_codes (name, qr_type, payload, notes, png, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                qr_data["name"],
                qr_data["qr_type"],
                qr_data["payload"],
                qr_data["notes"],
                qr_data["png"],
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        connection.commit()
        return cursor.lastrowid


def load_saved_qrs():
    initialize_database()
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        connection.row_factory = sqlite3.Row
        return connection.execute(
            """
            SELECT id, name, qr_type, notes, png, created_at
            FROM qr_codes
            ORDER BY id DESC
            """
        ).fetchall()


def delete_qr(qr_id):
    initialize_database()
    with closing(sqlite3.connect(DATABASE_PATH)) as connection:
        cursor = connection.execute("DELETE FROM qr_codes WHERE id = ?", (qr_id,))
        if cursor.rowcount != 1:
            raise LookupError(f"Il QR code #{qr_id} non esiste più nella galleria.")
        connection.commit()
