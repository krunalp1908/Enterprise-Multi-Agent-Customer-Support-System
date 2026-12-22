import unittest
from unittest.mock import call, patch

from app.services.facts import extract_customer_facts


class ExtractCustomerFactsTests(unittest.TestCase):
    def test_extracts_and_saves_only_supported_customer_facts(self) -> None:
        with (
            patch(
                "app.services.facts.db.history",
                return_value=[
                    {"role": "assistant", "content": "The customer may be named Alex."},
                    {
                        "role": "user",
                        "content": "I'm Sam. I prefer email and concise updates.",
                    },
                ],
            ),
            patch(
                "app.services.facts.generate_response",
                return_value=(
                    '{"customer_name":" Sam ","preferred_language":null,'
                    '"preferences":["email","concise updates","email"]}'
                ),
            ) as generate_response,
            patch("app.services.facts.save_memory") as save_memory,
        ):
            result = extract_customer_facts("thread-1")

        self.assertEqual(
            result,
            {
                "customer_name": "Sam",
                "preferences": "email; concise updates",
            },
        )
        prompt = generate_response.call_args.args[0]
        self.assertIn("I'm Sam.", prompt)
        self.assertNotIn("may be named Alex", prompt)
        self.assertEqual(
            save_memory.call_args_list,
            [
                call("thread-1", "customer_name", "Sam"),
                call("thread-1", "preferences", "email; concise updates"),
            ],
        )

    def test_returns_without_calling_model_when_no_customer_messages_exist(self) -> None:
        with (
            patch("app.services.facts.db.history", return_value=[]),
            patch("app.services.facts.generate_response") as generate_response,
            patch("app.services.facts.save_memory") as save_memory,
        ):
            result = extract_customer_facts("thread-1")

        self.assertEqual(result, {})
        generate_response.assert_not_called()
        save_memory.assert_not_called()

    def test_rejects_invalid_model_json(self) -> None:
        with (
            patch(
                "app.services.facts.db.history",
                return_value=[{"role": "user", "content": "My name is Sam."}],
            ),
            patch(
                "app.services.facts.generate_response",
                return_value="not JSON",
            ),
            patch("app.services.facts.save_memory") as save_memory,
        ):
            with self.assertRaisesRegex(ValueError, "invalid JSON"):
                extract_customer_facts("thread-1")

        save_memory.assert_not_called()

    def test_rejects_invalid_preferences_shape(self) -> None:
        with (
            patch(
                "app.services.facts.db.history",
                return_value=[{"role": "user", "content": "I prefer email."}],
            ),
            patch(
                "app.services.facts.generate_response",
                return_value='{"preferences":"email"}',
            ),
        ):
            with self.assertRaisesRegex(ValueError, "list of strings"):
                extract_customer_facts("thread-1")


if __name__ == "__main__":
    unittest.main()
