import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from app import db


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(
    TEST_DATABASE_URL,
    "Set TEST_DATABASE_URL to run PostgreSQL integration tests",
)
class DatabaseIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if TEST_DATABASE_URL is None:
            raise RuntimeError("TEST_DATABASE_URL is required")

        cls.database_url = TEST_DATABASE_URL
        cls.original_database_url = db.settings.database_url
        db.settings.database_url = cls.database_url
        db.init(database_url=cls.database_url)

    @classmethod
    def tearDownClass(cls) -> None:
        db.settings.database_url = cls.original_database_url

    def setUp(self) -> None:
        suffix = uuid4().hex
        self.thread_id = f"db-integration-{suffix}"
        self.thread_ids = [self.thread_id]
        self.order_ids: list[str] = []

    def tearDown(self) -> None:
        with db.connect(self.database_url) as connection:
            for thread_id in self.thread_ids:
                connection.execute(
                    "DELETE FROM refund_requests WHERE thread_id = %s",
                    (thread_id,),
                )
                connection.execute(
                    "DELETE FROM events WHERE thread_id = %s",
                    (thread_id,),
                )
                connection.execute(
                    "DELETE FROM messages WHERE thread_id = %s",
                    (thread_id,),
                )
                connection.execute(
                    "DELETE FROM memory_facts WHERE thread_id = %s",
                    (thread_id,),
                )

            for order_id in self.order_ids:
                connection.execute("DELETE FROM orders WHERE id = %s", (order_id,))

    def _insert_order(self, delivered: bool = False) -> str:
        order_id = f"DB-TEST-{uuid4().hex}"
        self.order_ids.append(order_id)
        with db.connect(self.database_url) as connection:
            connection.execute(
                """
                INSERT INTO orders (
                    id, customer, status, amount, delivered,
                    days_since_delivery, category, refunded
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, FALSE)
                """,
                (
                    order_id,
                    "Integration Test",
                    "Delivered" if delivered else "Delayed",
                    Decimal("25.00"),
                    delivered,
                    1 if delivered else 0,
                    "Test",
                ),
            )
        return order_id

    def test_seed_data_is_present_and_idempotent(self) -> None:
        orders = db._load_records(db.DATA_DIR / "orders.json")
        policies = db._load_records(db.DATA_DIR / "policies.json")

        db.init(database_url=self.database_url)

        with db.connect(self.database_url) as connection:
            for table, records in (("orders", orders), ("policies", policies)):
                ids = [record["id"] for record in records]
                count = connection.execute(
                    f"SELECT COUNT(*) AS count FROM {table} WHERE id = ANY(%s)",
                    (ids,),
                ).fetchone()["count"]
                self.assertEqual(count, len(ids))

        db.init(database_url=self.database_url)
        with db.connect(self.database_url) as connection:
            for table, records in (("orders", orders), ("policies", policies)):
                ids = [record["id"] for record in records]
                count = connection.execute(
                    f"SELECT COUNT(*) AS count FROM {table} WHERE id = ANY(%s)",
                    (ids,),
                ).fetchone()["count"]
                self.assertEqual(count, len(ids))

    def test_messages_events_and_facts_persist(self) -> None:
        for role, content in (
            ("user", "First message"),
            ("assistant", "Second message"),
            ("user", "Third message"),
        ):
            db.message(self.thread_id, role, content)
            time.sleep(0.002)
        db.event(self.thread_id, "test_event", {"source": "integration"})
        db.save_fact(self.thread_id, "language", "English")
        db.save_fact(self.thread_id, "language", "French")

        self.assertEqual(
            db.history(self.thread_id, limit=2),
            [
                {"role": "assistant", "content": "Second message"},
                {"role": "user", "content": "Third message"},
            ],
        )
        self.assertEqual(db.facts(self.thread_id), {"language": "French"})

        with db.connect(self.database_url) as connection:
            event = connection.execute(
                "SELECT kind, detail FROM events WHERE thread_id = %s",
                (self.thread_id,),
            ).fetchone()
        self.assertEqual(
            event,
            {
                "kind": "test_event",
                "detail": {"source": "integration"},
            },
        )

    def test_pending_refund_is_idempotent_and_decision_updates_order(self) -> None:
        order_id = self._insert_order()

        first_request = db.record_refund_request(
            self.thread_id, order_id, Decimal("25.00")
        )
        repeated_request = db.record_refund_request(
            self.thread_id, order_id, Decimal("25.00")
        )

        self.assertEqual(first_request, repeated_request)
        self.assertEqual(
            db.decide_refund_request(first_request, approved=True),
            "approved",
        )
        self.assertEqual(
            db.decide_refund_request(first_request, approved=False),
            "approved",
        )

        order = db.get_order(order_id)
        self.assertIsNotNone(order)
        self.assertTrue(order["refunded"])
        self.assertEqual(order["status"], "Refund approved")

    def test_simultaneous_pending_requests_return_the_same_request(self) -> None:
        order_id = self._insert_order()
        barrier = Barrier(2)

        def create_request() -> str:
            barrier.wait()
            return db.record_refund_request(
                self.thread_id, order_id, Decimal("25.00")
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            request_ids = list(executor.map(lambda _: create_request(), range(2)))

        self.assertEqual(request_ids[0], request_ids[1])

    def test_delivered_order_is_sent_for_return_review(self) -> None:
        order_id = self._insert_order(delivered=True)
        request_id = db.record_refund_request(
            self.thread_id, order_id, Decimal("25.00")
        )

        self.assertEqual(
            db.decide_refund_request(request_id, approved=True),
            "needs_return_review",
        )
        order = db.get_order(order_id)
        self.assertIsNotNone(order)
        self.assertFalse(order["refunded"])


if __name__ == "__main__":
    unittest.main()
