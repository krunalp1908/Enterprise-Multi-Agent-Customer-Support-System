import unittest
from unittest.mock import patch

from app.config import settings
from app.services.aws_client import get_bedrock_client


class AwsClientTests(unittest.TestCase):
    def setUp(self) -> None:
        get_bedrock_client.cache_clear()

    def tearDown(self) -> None:
        get_bedrock_client.cache_clear()

    def test_uses_default_aws_credential_chain(self) -> None:
        with (
            patch.multiple(
                settings,
                aws_region="us-west-2",
                aws_access_key_id="",
                aws_secret_access_key="",
                aws_session_token="",
            ),
            patch("app.services.aws_client.boto3.client") as client_factory,
        ):
            client = get_bedrock_client()

        self.assertIs(client, client_factory.return_value)
        client_factory.assert_called_once_with(
            "bedrock-runtime",
            region_name="us-west-2",
        )

    def test_passes_explicit_session_credentials(self) -> None:
        with (
            patch.multiple(
                settings,
                aws_region="us-west-2",
                aws_access_key_id="access",
                aws_secret_access_key="secret",
                aws_session_token="token",
            ),
            patch("app.services.aws_client.boto3.client") as client_factory,
        ):
            get_bedrock_client()

        client_factory.assert_called_once_with(
            "bedrock-runtime",
            region_name="us-west-2",
            aws_access_key_id="access",
            aws_secret_access_key="secret",
            aws_session_token="token",
        )

    def test_reuses_the_bedrock_client(self) -> None:
        with (
            patch.multiple(
                settings,
                aws_region="us-west-2",
                aws_access_key_id="",
                aws_secret_access_key="",
                aws_session_token="",
            ),
            patch("app.services.aws_client.boto3.client") as client_factory,
        ):
            first_client = get_bedrock_client()
            second_client = get_bedrock_client()

        self.assertIs(first_client, second_client)
        client_factory.assert_called_once()

    def test_rejects_incomplete_credentials(self) -> None:
        with (
            patch.multiple(
                settings,
                aws_region="us-west-2",
                aws_access_key_id="access",
                aws_secret_access_key="",
                aws_session_token="",
            ),
            patch("app.services.aws_client.boto3.client") as client_factory,
        ):
            with self.assertRaisesRegex(ValueError, "must be set together"):
                get_bedrock_client()

        client_factory.assert_not_called()

    def test_rejects_empty_region(self) -> None:
        with (
            patch.multiple(
                settings,
                aws_region=" ",
                aws_access_key_id="",
                aws_secret_access_key="",
                aws_session_token="",
            ),
            patch("app.services.aws_client.boto3.client") as client_factory,
        ):
            with self.assertRaisesRegex(ValueError, "AWS_REGION"):
                get_bedrock_client()

        client_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
