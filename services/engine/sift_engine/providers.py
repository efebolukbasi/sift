"""Model transports. Secrets are supplied per call by the desktop keychain."""

import json
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, Field, SecretStr, field_validator


class Connection(BaseModel):
    kind: Literal["compatible", "anthropic", "gemini", "openai"]
    endpoint: str = Field(max_length=500)
    model: str = Field(min_length=1, max_length=160)
    key: SecretStr = SecretStr("")

    @field_validator("endpoint")
    @classmethod
    def public_url(cls, value: str) -> str:
        url = urlsplit(value)
        local = url.hostname in {"127.0.0.1", "::1", "localhost"}
        if (
            not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.scheme not in ({"http", "https"} if local else {"https"})
        ):
            raise ValueError("Use HTTPS, or a loopback URL for local inference.")
        return value.rstrip("/")


class ProviderError(Exception):
    pass


async def complete(
    connection: Connection, system: str, prompt: str, limit: int
) -> tuple[str, int]:
    from sift_engine.responses import official

    if official(connection) or connection.kind == "openai":
        raise ProviderError("Start a budgeted research run to use OpenAI.")
    key = connection.key.get_secret_value()
    headers = {}
    base, model = connection.endpoint, connection.model
    if connection.kind == "compatible":
        url = base + "/chat/completions"
        if key:
            headers["Authorization"] = f"Bearer {key}"
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_tokens": limit,
        }
    elif connection.kind == "anthropic":
        url = base + "/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        body = {
            "model": model,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": limit,
        }
    else:
        url = base + "/models/" + quote(model, safe="") + ":generateContent"
        headers = {"x-goog-api-key": key}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": limit},
        }
    try:
        async with httpx.AsyncClient(
            timeout=90, trust_env=False, follow_redirects=False
        ) as client:
            async with client.stream(
                "POST", url, headers=headers, json=body
            ) as response:
                if response.status_code != 200:
                    raise ProviderError(
                        f"Provider returned HTTP {response.status_code}. Check the model, endpoint and credential."
                    )
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 1_000_000:
                        raise ProviderError(
                            "Provider response exceeded the size limit."
                        )
        data = json.loads(raw)
        if connection.kind == "compatible":
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {}).get("total_tokens", 0)
        elif connection.kind == "anthropic":
            text = "".join(t["text"] for t in data["content"] if t["type"] == "text")
            usage = sum(
                data.get("usage", {}).get(k, 0)
                for k in ("input_tokens", "output_tokens")
            )
        else:
            text = "".join(
                t.get("text", "")
                for t in data["candidates"][0]["content"]["parts"]
                if not t.get("thought")
            )
            usage = data.get("usageMetadata", {}).get("totalTokenCount", 0)
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("The model returned no text.")
        return text.strip(), int(usage or 0)
    except httpx.RequestError:
        raise ProviderError(
            "The model endpoint could not be reached. Check its address and availability."
        ) from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderError("The endpoint returned an unsupported response.") from None
