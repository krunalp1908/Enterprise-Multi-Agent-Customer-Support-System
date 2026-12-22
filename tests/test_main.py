import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from fastapi.testclient import TestClient

from app import main


@contextmanager
def _checkpointer_context():
    yield object()


class MainApiTests(unittest.TestCase):
    def _client(self, graph: Mock):
        stack = patch.multiple(
            main.db,
            init=Mock(),
        )
        stack.start()
        self.addCleanup(stack.stop)
        checkpointer = patch.object(
            main,
            "postgres_checkpointer",
            return_value=_checkpointer_context(),
        )
        checkpointer.start()
        self.addCleanup(checkpointer.stop)
        builder = patch.object(main, "build_workflow", return_value=graph)
        builder.start()
        self.addCleanup(builder.stop)
        policy_index = patch.object(main, "ensure_policy_indexed", return_value=8)
        policy_index.start()
        self.addCleanup(policy_index.stop)
        chat_key = patch.object(main.settings, "chat_api_key", "chat-secret")
        chat_key.start()
        self.addCleanup(chat_key.stop)
        client = TestClient(main.create_app())
        client.headers.update({"X-API-Key": "chat-secret"})
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    def test_frontend_and_static_assets_are_served(self) -> None:
        client = self._client(Mock())

        page = client.get("/")
        script = client.get("/static/app.js")
        stylesheet = client.get("/static/style.css")

        self.assertEqual(page.status_code, 200)
        self.assertIn('id="chatForm"', page.text)
        self.assertEqual(script.status_code, 200)
        self.assertIn('requestJson("/chat"', script.text)
        self.assertEqual(stylesheet.status_code, 200)
        self.assertIn(".chat-panel", stylesheet.text)

    def test_chat_history_endpoint_returns_persisted_messages(self) -> None:
        client = self._client(Mock())
        messages = [
            {"role": "user", "content": "Where is my order?"},
            {"role": "assistant", "content": "It is on the way."},
        ]

        with patch.object(main.db, "history", return_value=messages) as load_history:
            response = client.get("/chat/thread-1/history?limit=2")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"thread_id": "thread-1", "messages": messages})
        load_history.assert_called_once_with("thread-1", limit=2)

    def test_chat_persists_messages_and_invokes_graph_with_history(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(interrupts=())
        graph.invoke.return_value = {
            "response": "Hello.",
            "route": "general",
        }
        client = self._client(graph)

        with (
            patch.object(
                main.db,
                "history",
                return_value=[{"role": "user", "content": "Previous question"}],
            ),
            patch.object(main.db, "message") as save_message,
        ):
            response = client.post("/chat", json={"message": "  Hello  "})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["response"], "Hello.")
        thread_id = payload["thread_id"]
        self.assertEqual(
            save_message.call_args_list,
            [
                call(thread_id, "user", "Hello"),
                call(thread_id, "assistant", "Hello."),
            ],
        )
        graph.invoke.assert_called_once()
        state = graph.invoke.call_args.args[0]
        config = graph.invoke.call_args.kwargs["config"]
        self.assertEqual(state["conversation_history"][0]["content"], "Previous question")
        self.assertEqual(config["configurable"]["thread_id"], thread_id)

    def test_chat_returns_safe_review_acknowledgment_for_graph_interrupt(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(interrupts=())
        graph.invoke.return_value = {
            "route": "refund",
            "__interrupt__": (
                SimpleNamespace(
                    value={
                        "kind": "refund_review",
                        "request_id": "request-1",
                        "customer": "Private Customer",
                        "amount": "49.99",
                    }
                ),
            ),
        }
        client = self._client(graph)

        with (
            patch.object(main.db, "history", return_value=[]),
            patch.object(main.db, "message") as save_message,
            patch.object(main.db, "event") as save_event,
        ):
            response = client.post(
                "/chat",
                json={
                    "thread_id": "thread-1",
                    "message": "Please refund ORD-1001",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "awaiting_human_review")
        self.assertEqual(payload["review_request_id"], "request-1")
        self.assertNotIn("Private Customer", response.text)
        self.assertNotIn("49.99", response.text)
        save_message.assert_has_calls(
            [
                call("thread-1", "user", "Please refund ORD-1001"),
                call(
                    "thread-1",
                    "assistant",
                    "Your refund request has been submitted for human review.",
                ),
            ]
        )
        save_event.assert_called_once()

    def test_refund_decision_requires_key_and_resumes_matching_interrupt(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(
            interrupts=(
                SimpleNamespace(
                    value={
                        "kind": "refund_review",
                        "request_id": "request-1",
                    }
                ),
            )
        )
        graph.invoke.return_value = {
            "response": "Refund approved.",
            "route": "refund",
            "refund_decision": "approved",
        }
        client = self._client(graph)

        with (
            patch.object(main.settings, "reviewer_api_key", "review-secret"),
            patch.object(main.db, "message") as save_message,
            patch.object(main.db, "event") as save_event,
        ):
            unauthorized = client.post(
                "/chat/thread-1/refunds/request-1/decision",
                json={"approved": True},
            )
            self.assertEqual(unauthorized.status_code, 401)
            graph.invoke.assert_not_called()

            response = client.post(
                "/chat/thread-1/refunds/request-1/decision",
                json={"approved": True},
                headers={"X-Reviewer-Key": "review-secret"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["response"], "Refund approved.")
        command = graph.invoke.call_args.args[0]
        config = graph.invoke.call_args.kwargs["config"]
        self.assertEqual(command.resume, {"approved": True})
        self.assertEqual(config["configurable"]["thread_id"], "thread-1")
        save_message.assert_called_once_with(
            "thread-1",
            "assistant",
            "Refund approved.",
        )
        save_event.assert_called_once()

    def test_reviewer_can_fetch_pending_details_without_exposing_them_to_chat(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(
            interrupts=(
                SimpleNamespace(
                    value={
                        "kind": "refund_review",
                        "request_id": "request-1",
                        "review_type": "refund_approval",
                        "order_id": "ORD-1001",
                        "customer": "Alex",
                        "amount": "49.99",
                        "order_status": "Processing",
                        "delivered": False,
                    }
                ),
            )
        )
        client = self._client(graph)

        with patch.object(main.settings, "reviewer_api_key", "review-secret"):
            response = client.get(
                "/chat/thread-1/refunds/request-1",
                headers={"X-Reviewer-Key": "review-secret"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "thread_id": "thread-1",
                "request_id": "request-1",
                "review_type": "refund_approval",
                "order_id": "ORD-1001",
                "customer": "Alex",
                "amount": "49.99",
                "order_status": "Processing",
                "delivered": False,
            },
        )
        graph.invoke.assert_not_called()

    def test_refund_decision_rejects_a_request_without_matching_interrupt(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(interrupts=())
        client = self._client(graph)

        with patch.object(main.settings, "reviewer_api_key", "review-secret"):
            response = client.post(
                "/chat/thread-1/refunds/request-1/decision",
                json={"approved": True},
                headers={"X-Reviewer-Key": "review-secret"},
            )

        self.assertEqual(response.status_code, 409)
        graph.invoke.assert_not_called()

    def test_chat_does_not_replace_an_unresolved_refund_interrupt(self) -> None:
        graph = Mock()
        graph.get_state.return_value = SimpleNamespace(
            interrupts=(
                SimpleNamespace(
                    value={
                        "kind": "refund_review",
                        "request_id": "request-1",
                    }
                ),
            )
        )
        client = self._client(graph)

        with patch.object(main.db, "history") as load_history:
            response = client.post(
                "/chat",
                json={
                    "thread_id": "thread-1",
                    "message": "Another question",
                },
            )

        self.assertEqual(response.status_code, 409)
        load_history.assert_not_called()
        graph.invoke.assert_not_called()

    def test_refund_decision_is_unavailable_without_reviewer_secret(self) -> None:
        graph = Mock()
        client = self._client(graph)

        with patch.object(main.settings, "reviewer_api_key", ""):
            response = client.post(
                "/chat/thread-1/refunds/request-1/decision",
                json={"approved": True},
                headers={"X-Reviewer-Key": "any-key"},
            )

        self.assertEqual(response.status_code, 503)
        graph.get_state.assert_not_called()

    def test_chat_is_unavailable_without_api_secret(self) -> None:
        graph = Mock()
        client = self._client(graph)

        with patch.object(main.settings, "chat_api_key", ""):
            response = client.post("/chat", json={"message": "hello"})

        self.assertEqual(response.status_code, 503)
        graph.get_state.assert_not_called()


if __name__ == "__main__":
    unittest.main()
