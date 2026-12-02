"""Provider wire formats. The operator supplies every endpoint and model ID."""
from urllib.parse import quote

from .ai_provider import SYSTEM_MESSAGE


def build(profile, model, key, action, message):
    protocol = profile["protocol"]
    base = profile["base"].rstrip("/")
    headers = {}
    if protocol == "anthropic":
        headers = {"anthropic-version": "2023-06-01", "x-api-key": key}
    elif protocol == "gemini":
        headers = {"x-goog-api-key": key}
    elif key:
        headers = {"Authorization": "Bearer " + key}

    if action == "models":
        return base + ("/api/tags" if protocol == "ollama" else "/models"), headers, None

    params = dict(profile["params"])
    tokens = int(params.pop("max_tokens", 1000))
    messages = [{"role": "user", "content": message}]
    if protocol == "anthropic":
        return base + "/messages", headers, {
            "model": model, "system": SYSTEM_MESSAGE, "messages": messages, "max_tokens": tokens, **params,
        }
    if protocol == "gemini":
        if "top_p" in params:
            params["topP"] = params.pop("top_p")
        model_id = quote(model.removeprefix("models/"), safe="")
        return f"{base}/models/{model_id}:generateContent", headers, {
            "systemInstruction": {"parts": [{"text": SYSTEM_MESSAGE}]},
            "contents": [{"role": "user", "parts": [{"text": message}]}],
            "generationConfig": {"maxOutputTokens": tokens, **params},
        }
    if protocol == "custom":
        return base + "/generate", headers, {
            "model": model, "prompt": message, "system": SYSTEM_MESSAGE,
            "parameters": {"max_tokens": tokens, **params},
        }
    messages.insert(0, {"role": "system", "content": SYSTEM_MESSAGE})
    if protocol == "ollama":
        return base + "/api/chat", headers, {
            "model": model, "messages": messages, "stream": False, "options": {"num_predict": tokens, **params},
        }
    return base + "/chat/completions", headers, {
        "model": model, "messages": messages, "max_tokens": tokens, "stream": False, **params,
    }


def extract(protocol, action, result):
    if action == "models":
        items_key = "models" if protocol in ("ollama", "gemini", "custom") else "data"
        models = []
        for item in result[items_key][:200]:
            name = item if isinstance(item, str) else item.get("id") or item.get("name")
            if isinstance(name, str) and 0 < len(name) <= 160:
                models.append(name)
        return models
    if protocol == "anthropic":
        value = "".join(x["text"] for x in result["content"] if x.get("type") == "text")
    elif protocol == "gemini":
        parts = result["candidates"][0]["content"]["parts"]
        value = "".join(x["text"] for x in parts if "text" in x and not x.get("thought"))
    elif protocol == "ollama":
        value = result["message"]["content"]
    elif protocol == "custom":
        value = result["text"]
    else:
        value = result["choices"][0]["message"]["content"]
    if not isinstance(value, str) or not value.strip() or len(value) > 12000:
        raise ValueError("Invalid response")
    return value
