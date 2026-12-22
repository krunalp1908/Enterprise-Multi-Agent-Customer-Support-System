import unittest
from unittest.mock import Mock, patch

from app.config import settings
from app.services.llm import generate_response


class GenerateResponseTests(unittest.TestCase):
    def test_calls_bedrock_converse_and_returns_text(self) -> None:
        client = Mock()
        client.converse.return_value = {
            "output": {
                "message": {
                    "content": [{"text": "The order is delayed."}],
                }
            }
        }

        with (
            patch.object(settings, "bedrock_chat_model", "amazon.nova-lite-v1:0"),
            patch.object(settings, "enable_nemo", False),
            patch("app.services.llm.get_bedrock_client", return_value=client),
        ):
            result = generate_response("Where is my order?")

        self.assertEqual(result, "The order is delayed.")
        client.converse.assert_called_once_with(
            modelId="amazon.nova-lite-v1:0",
            messages=[
                {"role": "user", "content": [{"text": "Where is my order?"}]}
            ],
            inferenceConfig={"maxTokens": 512, "temperature": 0.2},
        )

    def test_rejects_an_empty_prompt(self) -> None:
        with patch("app.services.llm.get_bedrock_client") as get_client:
            with self.assertRaisesRegex(ValueError, "Prompt must not be empty"):
                generate_response("  ")

        get_client.assert_not_called()

    def test_raises_when_response_has_no_text(self) -> None:
        client = Mock()
        client.converse.return_value = {
            "output": {"message": {"content": [{"toolUse": {}}]}}
        }

        with (
            patch.object(settings, "bedrock_chat_model", "amazon.nova-lite-v1:0"),
            patch.object(settings, "enable_nemo", False),
            patch("app.services.llm.get_bedrock_client", return_value=client),
        ):
            with self.assertRaisesRegex(RuntimeError, "no text content"):
                generate_response("Please help.")

    def test_uses_guardrails_when_enabled(self) -> None:
        with (
            patch.object(settings, "bedrock_chat_model", "amazon.nova-lite-v1:0"),
            patch.object(settings, "enable_nemo", True),
            patch(
                "app.services.llm.generate_guarded_response",
                return_value="Safe reply.",
            ) as generate_guarded_response,
            patch("app.services.llm.get_bedrock_client") as get_client,
        ):
            result = generate_response("Where is my order?")

        self.assertEqual(result, "Safe reply.")
        generate_guarded_response.assert_called_once_with("Where is my order?")
        get_client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
