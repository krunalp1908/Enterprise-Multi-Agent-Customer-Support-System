from functools import lru_cache
from pathlib import Path

from langchain_aws import ChatBedrockConverse
from nemoguardrails import Guardrails, RailsConfig
from nemoguardrails.integrations.langchain.llm_adapter import LangChainLLMAdapter

from app.config import settings
from app.services.aws_client import get_bedrock_client


RAILS_CONFIG_DIR = Path(__file__).resolve().parents[2] / "rails"


@lru_cache(maxsize=1)
def _get_rails() -> Guardrails:
    model_id = settings.bedrock_chat_model.strip()
    if not model_id:
        raise ValueError("BEDROCK_CHAT_MODEL must not be empty")

    config = RailsConfig.from_path(str(RAILS_CONFIG_DIR))
    model = ChatBedrockConverse(
        model=model_id,
        client=get_bedrock_client(),
        max_tokens=512,
        temperature=0.2,
    )
    return Guardrails(
        config,
        llm=LangChainLLMAdapter(model),
        use_iorails=False,
    )


def generate_guarded_response(prompt: str) -> str:
    if not prompt.strip():
        raise ValueError("Prompt must not be empty")

    response = _get_rails().generate(
        messages=[{"role": "user", "content": prompt}]
    )
    if isinstance(response, str):
        content = response
    elif isinstance(response, dict):
        content = response.get("content")
    else:
        content = None

    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("NeMo Guardrails returned no response text")

    return content.strip()
