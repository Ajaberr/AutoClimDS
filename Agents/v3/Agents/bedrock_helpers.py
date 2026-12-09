"""Shared AWS Bedrock Claude invocation helper for AutoClimDS v3 agents."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_BEDROCK_MODEL_ID = "us.anthropic.claude-sonnet-5"
DEFAULT_FALLBACK_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"


def is_no_temperature_model(model_id: str) -> bool:
    low = (model_id or "").lower()
    return any(tag in low for tag in ("claude-5", "sonnet-5", "opus-5", "opus-4-7"))


def extract_bedrock_text(response_body: Dict[str, Any]) -> str:
    text_blocks = [
        b.get("text", "")
        for b in response_body.get("content", [])
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    if text_blocks:
        return "\n".join(text_blocks).strip()
    content = response_body.get("content") or []
    if content and isinstance(content[0], dict):
        return str(content[0].get("text", "")).strip()
    return ""


def invoke_bedrock_claude(
    client: Any,
    model_id: str,
    messages: List[Dict[str, Any]],
    *,
    max_tokens: int = 16384,
    temperature: Optional[float] = 0.1,
    stop_sequences: Optional[List[str]] = None,
) -> Tuple[str, Dict[str, Any], str]:
    """
    Invoke an Anthropic Claude model on AWS Bedrock cleanly:
    - Omits `temperature` on Claude 4.7/5 models where it is deprecated.
    - Falls back to `BEDROCK_FALLBACK_MODEL_ID` if `model_id` is marked Legacy.
    - Returns `(text, raw_response_body, effective_model_id)`.
    """
    active_model = model_id or os.getenv("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL_ID)
    payload: Dict[str, Any] = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if stop_sequences:
        payload["stop_sequences"] = stop_sequences
    if temperature is not None and not is_no_temperature_model(active_model):
        payload["temperature"] = temperature

    try:
        resp = client.invoke_model(modelId=active_model, body=json.dumps(payload))
    except Exception as exc:
        err_str = str(exc)
        if "temperature" in payload and ("temperature" in err_str.lower() or "deprecated" in err_str.lower()):
            payload.pop("temperature", None)
            resp = client.invoke_model(modelId=active_model, body=json.dumps(payload))
        elif "Legacy" in err_str or "ResourceNotFoundException" in type(exc).__name__:
            fallback = os.getenv("BEDROCK_FALLBACK_MODEL_ID", DEFAULT_FALLBACK_MODEL_ID)
            if active_model == fallback:
                raise
            active_model = fallback
            if is_no_temperature_model(active_model):
                payload.pop("temperature", None)
            resp = client.invoke_model(modelId=active_model, body=json.dumps(payload))
        else:
            raise

    body = json.loads(resp["body"].read())
    return extract_bedrock_text(body), body, active_model
