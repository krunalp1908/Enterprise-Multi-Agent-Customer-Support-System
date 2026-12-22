import unittest
from decimal import Decimal
from unittest.mock import patch

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents import workflow


class WorkflowTests(unittest.TestCase):
    def test_order_request_retrieves_order_and_generates_answer(self) -> None:
        order = {
            "id": "ORD-1001",
            "customer": "Alex",
            "status": "Processing",
            "amount": Decimal("49.99"),
            "delivered": False,
            "refunded": False,
        }
        with (
            patch.object(workflow.db, "get_order", return_value=order) as get_order,
            patch.object(
                workflow, "generate_response", return_value="Your order is processing."
            ) as generate_response,
        ):
            graph = workflow.build_workflow(InMemorySaver())
            result = graph.invoke(
                {
                    "thread_id": "thread-order",
                    "user_message": "Where is order ORD-1001?",
                },
                config={"configurable": {"thread_id": "thread-order"}},
            )

        get_order.assert_called_once_with("ORD-1001")
        self.assertEqual(result["route"], "order")
        self.assertEqual(result["response"], "Your order is processing.")
        generate_response.assert_called_once()

    def test_refund_waits_for_human_approval_and_resumes(self) -> None:
        order = {
            "id": "ORD-1001",
            "customer": "Alex",
            "status": "Processing",
            "amount": Decimal("49.99"),
            "delivered": False,
            "refunded": False,
        }
        config = {"configurable": {"thread_id": "thread-refund"}}
        with (
            patch.object(workflow, "_index_policies_once"),
            patch.object(workflow, "retrieve_policies", return_value=[]),
            patch.object(workflow.db, "get_order", return_value=order),
            patch.object(
                workflow.db, "record_refund_request", return_value="request-1"
            ) as record_request,
            patch.object(
                workflow.db, "decide_refund_request", return_value="approved"
            ) as decide_request,
            patch.object(workflow, "generate_response") as generate_response,
        ):
            graph = workflow.build_workflow(InMemorySaver())
            paused = graph.invoke(
                {
                    "thread_id": "thread-refund",
                    "user_message": "Please refund order ORD-1001.",
                },
                config=config,
            )

            self.assertIn("__interrupt__", paused)
            interrupt_value = paused["__interrupt__"][0].value
            self.assertEqual(interrupt_value["request_id"], "request-1")
            self.assertEqual(interrupt_value["amount"], "49.99")
            checkpoint_interrupt = graph.get_state(config).interrupts[0]
            self.assertEqual(checkpoint_interrupt.value["request_id"], "request-1")

            result = graph.invoke(Command(resume={"approved": True}), config=config)

        self.assertEqual(record_request.call_count, 2)
        decide_request.assert_called_once_with("request-1", approved=True)
        self.assertEqual(result["refund_decision"], "approved")
        self.assertEqual(
            result["response"],
            "Your refund request for order ORD-1001 has been approved. "
            "This demo records the approval but does not transfer money.",
        )
        generate_response.assert_not_called()

    def test_refund_decision_responses_are_deterministic(self) -> None:
        cases = (
            (
                "rejected",
                "Your refund request for order ORD-1001 was not approved.",
            ),
            ("already_refunded", "Order ORD-1001 has already been refunded."),
            (
                "needs_return_review",
                "Order ORD-1001 is marked as delivered. Your request needs "
                "a return review before a refund can be approved.",
            ),
            (
                "missing_order_id",
                "Please provide your order ID (for example, ORD-1001) so I can "
                "check refund eligibility.",
            ),
            (
                "order_not_found",
                "I couldn't find order ORD-1001. Please check the order ID "
                "and try again.",
            ),
        )
        with patch.object(workflow, "generate_response") as generate_response:
            for decision, expected_response in cases:
                with self.subTest(decision=decision):
                    result = workflow.answer_agent(
                        {
                            "route": "refund",
                            "order_id": (
                                None if decision == "missing_order_id" else "ORD-1001"
                            ),
                            "refund_decision": decision,
                        }
                    )
                    self.assertEqual(result["response"], expected_response)

        generate_response.assert_not_called()

    def test_policy_question_retrieves_policy_without_order_lookup(self) -> None:
        policies = [{"id": "returns", "title": "Returns", "text": "Return policy"}]
        with (
            patch.object(workflow, "_index_policies_once"),
            patch.object(workflow, "retrieve_policies", return_value=policies),
            patch.object(workflow.db, "get_order") as get_order,
            patch.object(workflow, "generate_response", return_value="See our policy."),
        ):
            graph = workflow.build_workflow(InMemorySaver())
            result = graph.invoke(
                {
                    "thread_id": "thread-policy",
                    "user_message": "What is the refund policy?",
                },
                config={"configurable": {"thread_id": "thread-policy"}},
            )

        get_order.assert_not_called()
        self.assertEqual(result["route"], "policy")
        self.assertEqual(result["policies"], policies)
        self.assertEqual(result["response"], "See our policy.")


if __name__ == "__main__":
    unittest.main()
