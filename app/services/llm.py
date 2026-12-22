from app.config import settings
from app.services.aws_client import get_bedrock_client


def generate_response(prompt: str) -> str:
    if not prompt.strip():
        raise ValueError("Prompt must not be empty")

    model_id = settings.bedrock_chat_model.strip()
    if not model_id:
        raise ValueError("BEDROCK_CHAT_MODEL must not be empty")

    response = get_bedrock_client().converse(
        modelId=model_id,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 512, "temperature": 0.2},
    )
    content = response["output"]["message"]["content"]
    text = "\n".join(block["text"] for block in content if "text" in block).strip()
    if not text:
        raise RuntimeError("Bedrock returned no text content")

    return text
