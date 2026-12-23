import os

import requests

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"


def groq_chat(prompt, *, system_prompt=None, json_mode=False, max_tokens=400):
    """Send a prompt to Groq and return the assistant's text response."""
    api_key = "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"  # Replace this value with your new Groq API key.

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload = {
        "model": os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        "messages": messages,
        # GPT-OSS may spend a small token cap on reasoning and return no
        # user-visible content. Give it a reasonable completion budget.
        "max_completion_tokens": max(1024, max_tokens),
        "stream": False,
    }
    if payload["model"].startswith("openai/gpt-oss-"):
        payload["reasoning_effort"] = "low"
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
        if payload["model"].startswith("openai/gpt-oss-"):
            payload["reasoning_format"] = "hidden"

    try:
        response = requests.post(
            GROQ_API_URL,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=60,
        )
    except requests.RequestException as error:
        raise RuntimeError("Could not reach Groq. Check the server's internet connection.") from error

    if not response.ok:
        try:
            detail = response.json().get("error", {}).get("message")
        except (ValueError, AttributeError):
            detail = None
        message = detail or "The request was rejected. Check the model and API key."
        raise RuntimeError(f"Groq returned HTTP {response.status_code}: {message}")

    try:
        result = response.json()
        choice = result["choices"][0]
        message = choice["message"]
        content = message.get("content")
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise RuntimeError("Groq returned an unexpected response format.") from error

    if not isinstance(content, str) or not content.strip():
        finish_reason = choice.get("finish_reason", "unknown")
        raise RuntimeError(
            f"Groq returned no answer text (finish reason: {finish_reason}). "
            "Try again; the model may have used its output limit."
        )
    return content.strip()
