import unittest
from decimal import Decimal
from unittest.mock import Mock, patch
from uuid import uuid4

from app import db


class DatabaseFunctionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.connection = Mock()
        self.connection.__enter__ = Mock(return_value=self.connection)
        self.connection.__exit__ = Mock(return_value=False)

    def test_history_returns_rows_in_database_order(self) -> None:
        self.connection.execute.return_value.fetchall.return_value = [
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello"},
        ]

        with patch("app.db.connect", return_value=self.connection):
            result = db.history("thread-1", limit=2)

        self.assertEqual(
            result,
            [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello"},
            ],
        )
        query = self.connection.execute.call_args.args[0]
        self.assertIn("ORDER BY created_at DESC, id DESC", query)
        self.assertIn("ORDER BY created_at ASC, id ASC", query)

    def test_record_refund_request_reuses_existing_pending_request(self) -> None:
        existing_id = uuid4()
        self.connection.execute.side_effect = [
            Mock(fetchone=Mock(return_value=None)),
            Mock(fetchone=Mock(return_value={"id": existing_id})),
        ]

        with patch("app.db.connect", return_value=self.connection):
            result = db.record_refund_request(
                "thread-1", "ORD-1001", Decimal("49.99")
            )

        self.assertEqual(result, str(existing_id))
        self.assertEqual(self.connection.execute.call_count, 2)

    def test_save_fact_upserts_with_thread_and_key_scope(self) -> None:
        with patch("app.db.connect", return_value=self.connection):
            db.save_fact("thread-1", "language", "English")

        query, parameters = self.connection.execute.call_args.args
        self.assertIn("ON CONFLICT (thread_id, key)", query)
        self.assertEqual(parameters, ("thread-1", "language", "English"))

    def test_refund_decision_is_idempotent_after_first_decision(self) -> None:
        request_id = uuid4()
        self.connection.execute.return_value.fetchone.return_value = {
            "decision": "rejected"
        }

        with patch("app.db.connect", return_value=self.connection):
            result = db.decide_refund_request(str(request_id), approved=True)

        self.assertEqual(result, "rejected")
        self.assertEqual(self.connection.execute.call_count, 1)

    def test_approved_request_updates_only_an_eligible_order(self) -> None:
        self.connection.execute.side_effect = [
            Mock(
                fetchone=Mock(
                    return_value={"decision": "pending", "order_id": "ORD-1001"}
                )
            ),
            Mock(fetchone=Mock(return_value={"refunded": False, "delivered": False})),
            Mock(),
            Mock(),
        ]

        with patch("app.db.connect", return_value=self.connection):
            result = db.decide_refund_request(str(uuid4()), approved=True)

        self.assertEqual(result, "approved")
        order_update = self.connection.execute.call_args_list[2].args[0]
        self.assertIn("UPDATE orders", order_update)

    def test_delivered_order_requires_return_review(self) -> None:
        self.connection.execute.side_effect = [
            Mock(
                fetchone=Mock(
                    return_value={"decision": "pending", "order_id": "ORD-1001"}
                )
            ),
            Mock(fetchone=Mock(return_value={"refunded": False, "delivered": True})),
            Mock(),
        ]

        with patch("app.db.connect", return_value=self.connection):
            result = db.decide_refund_request(str(uuid4()), approved=True)

        self.assertEqual(result, "needs_return_review")
        self.assertNotIn(
            "UPDATE orders",
            [call.args[0] for call in self.connection.execute.call_args_list],
        )

    def test_non_positive_refund_amount_is_rejected_before_database_access(self) -> None:
        with patch("app.db.connect") as connect:
            with self.assertRaises(ValueError):
                db.record_refund_request(
                    "thread-1", "ORD-1001", Decimal("0")
                )

        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
