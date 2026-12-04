"""OpenAI Responses streaming transport. A call record owns every billable attempt."""

import asyncio
import json
import random
import re
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from time import time
from urllib.parse import urlsplit

import httpx

from sift_engine.providers import ProviderError

ORIGIN = "https://api.openai.com/v1"
# Nanodollars per text token at standard processing rates. Long contexts, hosted
# tools and priority/regional processing are intentionally outside this tariff.
PRICES = {"gpt-5.4": (2500, 250, 15000), "gpt-5.4-mini": (750, 75, 4500)}
DOLLAR = 1_000_000_000
SECRET = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:sk-[a-z0-9_-]{8,}|bearer\s+[a-z0-9_.-]{8,}|AIza[a-z0-9_-]{20,}|(?:ghp_|github_pat_|xox[baprs]-)[a-z0-9_-]{8,})"
)


def redact(value):
    return SECRET.sub("[redacted]", value)


def clean(value, secret=""):
    text = json.dumps(value, ensure_ascii=False)
    if secret:
        text = text.replace(secret, "[redacted]")
    return json.loads(redact(text))


def official(conn):
    return conn.endpoint.rstrip("/") == ORIGIN and conn.kind in {"openai", "compatible"}


def local(conn):
    url = urlsplit(conn.endpoint)
    return (
        conn.kind == "compatible"
        and url.scheme in {"http", "https"}
        and url.hostname in {"127.0.0.1", "::1", "localhost"}
        and not any((url.username, url.password, url.query, url.fragment))
    )


@dataclass(frozen=True)
class Usage:
    inputs: int
    cached: int
    outputs: int

    def cost(self, model):
        base, discount, output = PRICES[model]
        return (
            (self.inputs - self.cached) * base
            + self.cached * discount
            + self.outputs * output
        )


def usage_of(response):
    try:
        data = response["usage"]
        usage = Usage(
            data["input_tokens"],
            data.get("input_tokens_details", {}).get("cached_tokens", 0),
            data["output_tokens"],
        )
        if (
            any(
                type(n) is not int or n < 0
                for n in (usage.inputs, usage.cached, usage.outputs)
            )
            or usage.cached > usage.inputs
        ):
            raise ValueError()
        return usage
    except (ValueError, KeyError, TypeError):
        raise ProviderError(
            "The provider did not return valid usage; the reservation is retained."
        ) from None


def backoff(header, attempt):
    if header:
        try:
            return max(0, float(header))
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(header).timestamp() - time())
            except (ValueError, TypeError, OverflowError):
                pass
    return (2**attempt) + random.random() / 2


async def error_fields(response):
    # Only known public error codes enter diagnostics. An upstream error message
    # can echo parts of the request and is never included in the local trace.
    known = {
        "invalid_api_key",
        "insufficient_quota",
        "rate_limit_exceeded",
        "model_not_found",
        "invalid_json_schema",
        "unsupported_value",
        "unsupported_parameter",
        "context_length_exceeded",
    }
    data = bytearray()
    async for block in response.aiter_bytes():
        if len(data) + len(block) > 32_768:
            return ""
        data.extend(block)
    try:
        info = json.loads(data)["error"]
        code = info.get("code")
        return f" ({code})" if isinstance(code, str) and code in known else ""
    except (ValueError, TypeError, KeyError, AttributeError):
        return ""


async def test_openai(conn):
    if (
        not official(conn)
        or not conn.key.get_secret_value()
        or conn.model not in PRICES
    ):
        raise ProviderError("Select a supported OpenAI model and enter its API key.")
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=15) as client:
            r = await client.get(
                f"{ORIGIN}/models/{conn.model}",
                headers={"Authorization": "Bearer " + conn.key.get_secret_value()},
            )
            if r.status_code != 200:
                raise ProviderError(
                    f"OpenAI returned HTTP {r.status_code} for this model."
                )
    except httpx.HTTPError:
        raise ProviderError("OpenAI could not be reached.") from None


async def call(
    conn,
    model,
    instruction,
    prompt,
    tool,
    book,
    limit=1200,
    transport=None,
    sleep=asyncio.sleep,
):
    """Force a single app-owned tool; never expose a hosted or remote tool."""
    if local(conn):
        return await local_call(
            conn, model, instruction, prompt, tool, book, limit, transport
        )
    if not official(conn) or model not in PRICES or not conn.key.get_secret_value():
        raise ProviderError(
            "Choose a configured OpenAI profile and a priced role model."
        )
    key = conn.key.get_secret_value()
    body = {
        "model": model,
        "instructions": instruction,
        "input": json.dumps(clean(prompt, key), ensure_ascii=False),
        "tools": [{"type": "function", "strict": True, **tool}],
        "tool_choice": {"type": "function", "name": tool["name"]},
        "parallel_tool_calls": False,
        "max_output_tokens": limit,
        "stream": True,
        "store": False,
        "reasoning": {"effort": "none"},
        "service_tier": "default",
    }
    bound = len(json.dumps(body, ensure_ascii=False).encode()) + 2048
    if bound > 64_000 or not 64 <= limit <= 4096:
        raise ProviderError("The call exceeds the bounded text context.")
    reserve = Usage(bound, 0, limit).cost(model)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60, connect=10),
        trust_env=False,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for attempt in range(3):
            ticket = book.reserve(model, reserve, body)
            settled = False
            delay = None
            try:
                async with client.stream(
                    "POST",
                    ORIGIN + "/responses",
                    headers={"Authorization": "Bearer " + key},
                    json=body,
                ) as response:
                    status = response.status_code
                    if status != 200:
                        rejected = status in (400, 401, 403, 404, 422, 429)
                        book.close(
                            ticket, "rejected" if rejected else "unconfirmed", None, ""
                        )
                        settled = True
                        delay = backoff(response.headers.get("retry-after"), attempt)
                        if (
                            status not in {429, 500, 502, 503, 504}
                            or attempt == 2
                            or delay > 60
                        ):
                            raise ProviderError(
                                f"OpenAI returned HTTP {status}"
                                + await error_fields(response)
                                + "."
                            )
                    else:
                        size = 0
                        async for line in response.aiter_lines():
                            size += len(line)
                            if size > 2_000_000:
                                raise ProviderError(
                                    "The response exceeded the stream limit."
                                )
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw == "[DONE]":
                                break
                            event = json.loads(raw)
                            kind = event.get("type")
                            if kind in {
                                "response.function_call_arguments.delta",
                                "response.output_text.delta",
                            }:
                                book.streaming(ticket, len(event.get("delta", "")))
                            if kind in {
                                "response.completed",
                                "response.incomplete",
                                "response.failed",
                            }:
                                result = event["response"]
                                usage = usage_of(result)
                                book.close(
                                    ticket,
                                    "billed",
                                    usage,
                                    clean(result.get("id", ""), key),
                                )
                                settled = True
                                if kind != "response.completed":
                                    raise ProviderError(
                                        "OpenAI stopped before completing the tool call."
                                    )
                                items = [
                                    i
                                    for i in result.get("output", [])
                                    if i.get("type") == "function_call"
                                ]
                                if (
                                    len(items) != 1
                                    or items[0].get("name") != tool["name"]
                                ):
                                    raise ProviderError(
                                        "The response omitted the requested research tool."
                                    )
                                answer = clean(json.loads(items[0]["arguments"]), key)
                                book.record_response(
                                    ticket,
                                    {
                                        "type": kind,
                                        "response": {
                                            "output": [
                                                {
                                                    "type": "function_call",
                                                    "name": tool["name"],
                                                    "arguments": json.dumps(
                                                        answer, ensure_ascii=False
                                                    ),
                                                }
                                            ],
                                            "usage": {
                                                "input_tokens": usage.inputs,
                                                "input_tokens_details": {
                                                    "cached_tokens": usage.cached
                                                },
                                                "output_tokens": usage.outputs,
                                            },
                                        },
                                    },
                                )
                                return answer
                        raise ProviderError(
                            "The response stream ended before final usage arrived."
                        )
            except (httpx.ConnectError, httpx.ConnectTimeout):
                book.close(ticket, "rejected", None, "")
                settled = True
                if attempt == 2:
                    raise ProviderError("OpenAI could not be reached.") from None
                delay = backoff(None, attempt)
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise ProviderError(
                    "The provider stream could not be verified."
                ) from None
            finally:
                if not settled:
                    book.close(ticket, "unconfirmed", None, "")
            if delay is not None:
                await sleep(delay)
    raise ProviderError("OpenAI retry limit reached.")


async def local_call(conn, model, instruction, prompt, tool, book, limit, transport):
    """Constrain local generation to the same action schema used for a remote call."""
    if model != conn.model or not 64 <= limit <= 4096:
        raise ProviderError("Select the model served by this local connection.")
    key = conn.key.get_secret_value()
    schema = tool["parameters"]
    system = (
        instruction
        + "\nReturn only the arguments for "
        + tool["name"]
        + ". Required format: "
        + json.dumps(schema, separators=(",", ":"))
    )
    payload = clean(prompt, key)
    # Memory repeats earlier turns. Preserve the question, operator directions,
    # tool schema and current evidence when packing a smaller local context.
    if isinstance(payload, dict) and isinstance(payload.get("memory"), list):
        while payload["memory"] and len(json.dumps(payload, ensure_ascii=False)) > 8500:
            payload["memory"].pop()
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(data.encode()) > 64000:
        raise ProviderError("The research context exceeds the bounded local input.")
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": data},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": tool["name"], "strict": True, "schema": schema},
        },
        "temperature": 0,
        "max_tokens": limit,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    ticket = book.reserve(
        model, 0, {"instructions": system, "input": data, "tools": [tool]}
    )
    parts = []
    counts = None
    finished = False
    response_id = ""
    status = "rejected"
    try:
        async with (
            httpx.AsyncClient(
                timeout=httpx.Timeout(180, connect=10),
                trust_env=False,
                follow_redirects=False,
                transport=transport,
            ) as client,
            client.stream(
                "POST",
                conn.endpoint + "/chat/completions",
                json=body,
                headers={"Authorization": "Bearer " + key} if key else {},
            ) as response,
        ):
            if response.status_code != 200:
                raise ProviderError(
                    f"Local model returned HTTP {response.status_code}"
                    + await error_fields(response)
                    + "."
                )
            size = 0
            async for line in response.aiter_lines():
                size += len(line)
                if size > 2_000_000:
                    raise ProviderError("The local stream exceeded the size limit.")
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                event = json.loads(chunk)
                response_id = clean(event.get("id", ""), key)
                if usage := event.get("usage"):
                    counts = usage_of(
                        {
                            "usage": {
                                "input_tokens": usage["prompt_tokens"],
                                "output_tokens": usage["completion_tokens"],
                            }
                        }
                    )
                for choice in event.get("choices", []):
                    content = choice.get("delta", {}).get("content") or ""
                    parts.append(content)
                    book.streaming(ticket, len(content))
                    if choice.get("finish_reason") == "stop":
                        finished = True
            if not finished:
                raise ProviderError(
                    "Local model stopped before completing its research action."
                )
            answer = clean(json.loads("".join(parts)), key)
            if not isinstance(answer, dict):
                raise ProviderError(
                    "The local model returned an invalid research action."
                )
            book.record_response(
                ticket,
                {"type": "local.completed", "tool": tool["name"], "arguments": answer},
            )
            status = "local"
            return answer
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ProviderError("The local model stream could not be verified.") from None
    finally:
        book.close(ticket, status, counts if status == "local" else None, response_id)
