import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.config import settings


DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _load_records(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as data_file:
        records = json.load(data_file)

    if not isinstance(records, list) or not all(
        isinstance(record, dict) for record in records
    ):
        raise ValueError(f"{path} must contain a JSON array of objects")

    return records


def connect(
    database_url: str | None = None,
) -> psycopg.Connection[dict[str, Any]]:
    connection_string = database_url or settings.database_url
    if not connection_string:
        raise ValueError(
            "DATABASE_URL is not set. Add your PostgreSQL URL to the environment."
        )

    return psycopg.connect(
        connection_string,
        sslmode="require",
        row_factory=dict_row,
    )


def init(data_dir: Path = DATA_DIR, database_url: str | None = None) -> None:
    """Create application tables and seed orders and policies idempotently."""
    orders = _load_records(data_dir / "orders.json")
    policies = _load_records(data_dir / "policies.json")

    with connect(database_url) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    customer TEXT NOT NULL,
                    status TEXT NOT NULL,
                    amount NUMERIC(12, 2) NOT NULL,
                    delivered BOOLEAN NOT NULL,
                    days_since_delivery INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    refunded BOOLEAN NOT NULL DEFAULT FALSE
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS policies (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    text TEXT NOT NULL
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id UUID PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    detail JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS events_thread_created_idx
                ON events (thread_id, created_at DESC, id DESC)
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id UUID PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS messages_thread_created_idx
                ON messages (thread_id, created_at DESC, id DESC)
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_facts (
                    thread_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (thread_id, key)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS refund_requests (
                    id UUID PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
                    decision TEXT NOT NULL CHECK (
                        decision IN (
                            'pending',
                            'approved',
                            'rejected',
                            'already_refunded',
                            'needs_return_review'
                        )
                    ),
                    amount NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    decided_at TIMESTAMPTZ
                )
                """
            )
            cursor.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS refund_requests_one_pending_idx
                ON refund_requests (thread_id, order_id)
                WHERE decision = 'pending'
                """
            )

            cursor.executemany(
                """
                INSERT INTO orders (
                    id, customer, status, amount, delivered,
                    days_since_delivery, category, refunded
                )
                VALUES (
                    %(id)s, %(customer)s, %(status)s, %(amount)s, %(delivered)s,
                    %(days_since_delivery)s, %(category)s, %(refunded)s
                )
                ON CONFLICT (id) DO NOTHING
                """,
                [
                    {**order, "amount": Decimal(str(order["amount"]))}
                    for order in orders
                ],
            )
            cursor.executemany(
                """
                INSERT INTO policies (id, title, text)
                VALUES (%(id)s, %(title)s, %(text)s)
                ON CONFLICT (id) DO NOTHING
                """,
                policies,
            )


def ingest_data(
    data_dir: Path = DATA_DIR, database_url: str | None = None
) -> None:
    """Keep the existing ingestion entry point for callers and scripts."""
    init(data_dir=data_dir, database_url=database_url)


def event(thread: str, kind: str, detail: Any) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO events (id, thread_id, kind, detail)
            VALUES (%s, %s, %s, %s::jsonb)
            """,
            (uuid.uuid4(), thread, kind, json.dumps(detail, default=str)),
        )


def message(thread: str, role: str, content: str) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO messages (id, thread_id, role, content)
            VALUES (%s, %s, %s, %s)
            """,
            (uuid.uuid4(), thread, role, content),
        )


def history(thread: str, limit: int = 12) -> list[dict[str, str]]:
    if limit < 1:
        raise ValueError("limit must be at least 1")

    with connect() as connection:
        rows = connection.execute(
            """
            SELECT role, content
            FROM (
                SELECT role, content, created_at, id
                FROM messages
                WHERE thread_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT %s
            ) AS recent_messages
            ORDER BY created_at ASC, id ASC
            """,
            (thread, limit),
        ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in rows]


def policies() -> list[dict[str, Any]]:
    with connect() as connection:
        return connection.execute(
            "SELECT id, title, text FROM policies ORDER BY id"
        ).fetchall()


def get_order(order_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM orders WHERE id = %s",
            (order_id,),
        ).fetchone()


def refund(order_id: str) -> bool:
    """Approve an eligible, undelivered order once; delivered orders need review."""
    with connect() as connection:
        row = connection.execute(
            """
            UPDATE orders
            SET refunded = TRUE, status = 'Refund approved'
            WHERE id = %s AND refunded = FALSE AND delivered = FALSE
            RETURNING id
            """,
            (order_id,),
        ).fetchone()
        return row is not None


def save_fact(thread_id: str, key: str, value: str) -> None:
    with connect() as connection:
        connection.execute(
            """
            INSERT INTO memory_facts (thread_id, key, value)
            VALUES (%s, %s, %s)
            ON CONFLICT (thread_id, key)
            DO UPDATE SET value = EXCLUDED.value, updated_at = now()
            """,
            (thread_id, key, value),
        )


def facts(thread_id: str) -> dict[str, str]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT key, value FROM memory_facts WHERE thread_id = %s",
            (thread_id,),
        ).fetchall()
        return {row["key"]: row["value"] for row in rows}


def record_refund_request(
    thread_id: str, order_id: str, amount: Decimal
) -> str:
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Refund amount must be a finite positive number")

    request_id = uuid.uuid4()
    with connect() as connection:
        inserted = connection.execute(
            """
            INSERT INTO refund_requests (id, thread_id, order_id, decision, amount)
            VALUES (%s, %s, %s, 'pending', %s)
            ON CONFLICT (thread_id, order_id) WHERE decision = 'pending'
            DO NOTHING
            RETURNING id
            """,
            (request_id, thread_id, order_id, amount),
        ).fetchone()
        if inserted:
            return str(inserted["id"])

        existing = connection.execute(
            """
            SELECT id FROM refund_requests
            WHERE thread_id = %s AND order_id = %s AND decision = 'pending'
            """,
            (thread_id, order_id),
        ).fetchone()
        if existing is None:
            raise RuntimeError("Pending refund request conflict could not be resolved")
        return str(existing["id"])


def decide_refund_request(request_id: str, approved: bool) -> str:
    with connect() as connection:
        request = connection.execute(
            "SELECT * FROM refund_requests WHERE id = %s FOR UPDATE",
            (request_id,),
        ).fetchone()
        if request is None:
            raise ValueError("Unknown refund request")
        if request["decision"] != "pending":
            return request["decision"]

        order = connection.execute(
            "SELECT * FROM orders WHERE id = %s FOR UPDATE",
            (request["order_id"],),
        ).fetchone()
        if order is None:
            raise ValueError("Order not found")

        if not approved:
            outcome = "rejected"
        elif order["refunded"]:
            outcome = "already_refunded"
        elif order["delivered"]:
            outcome = "needs_return_review"
        else:
            connection.execute(
                """
                UPDATE orders
                SET refunded = TRUE, status = 'Refund approved'
                WHERE id = %s
                """,
                (request["order_id"],),
            )
            outcome = "approved"

        connection.execute(
            """
            UPDATE refund_requests
            SET decision = %s, decided_at = now()
            WHERE id = %s
            """,
            (outcome, request_id),
        )
        return outcome


if __name__ == "__main__":
    ingest_data()
    print("Order and policy data ingestion completed.")
