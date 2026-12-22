from functools import lru_cache

import boto3
from botocore.client import BaseClient

from app.config import settings


@lru_cache(maxsize=1)
def get_bedrock_client() -> BaseClient:
    region = settings.aws_region.strip()
    if not region:
        raise ValueError("AWS_REGION must not be empty")

    access_key = settings.aws_access_key_id.strip()
    secret_key = settings.aws_secret_access_key.strip()
    session_token = settings.aws_session_token.strip()

    if bool(access_key) != bool(secret_key):
        raise ValueError(
            "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY must be set together"
        )
    if session_token and not access_key:
        raise ValueError("AWS_SESSION_TOKEN requires AWS credentials")

    options: dict[str, str] = {"region_name": region}
    if access_key:
        options["aws_access_key_id"] = access_key
        options["aws_secret_access_key"] = secret_key
        if session_token:
            options["aws_session_token"] = session_token

    return boto3.client("bedrock-runtime", **options)
