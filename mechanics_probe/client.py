"""Small HTTP client for loopback OpenAI-compatible servers."""

from contextlib import suppress
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from ipaddress import ip_address
import json
import re
from socket import SHUT_RDWR
from threading import Event, Timer
from time import monotonic
from urllib.parse import urlsplit

from .cases import MAX_ANSWER_CHARS, strict_json


PRESETS = {
    "lm-studio": "http://127.0.0.1:1234/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "llama-cpp": "http://127.0.0.1:8080/v1",
}
MAX_BODY = 1024 * 1024
MAX_STREAM = 256 * 1024
FINISH_REASONS = frozenset({"stop", "length", "tool_calls", "content_filter", "function_call"})
STATUSES = frozenset({
    "ok", "timeout", "connection_refused", "connection_error", "http_error",
    "auth_required", "unsupported", "redirect", "wrong_format", "invalid_response",
    "server_error", "response_limit", "incomplete_stream",
})


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int

    def __post_init__(self):
        if (not isinstance(self.host, str) or not ip_address(self.host).is_loopback
                or "%" in self.host or type(self.port) is not int or not 1 <= self.port <= 65535):
            raise ValueError("the HTTP endpoint must be a numerical loopback address and valid port")

    @classmethod
    def parse(cls, url):
        try:
            if not url.isascii() or any(not 32 < ord(char) < 127 for char in url):
                raise ValueError
            parts = urlsplit(url)
            if (
                parts.scheme != "http" or parts.username is not None
                or any(char in url for char in "?#%")
                or parts.path not in ("", "/", "/v1", "/v1/")
                or re.fullmatch(r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.]+)(?::[0-9]+)?",
                                parts.netloc) is None
            ):
                raise ValueError
            host = ip_address("127.0.0.1" if parts.hostname == "localhost" else parts.hostname)
            port = 80 if parts.port is None else parts.port
            if not host.is_loopback or not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise ValueError(
                "use a loopback HTTP URL such as http://127.0.0.1:1234/v1 "
                "or http://[::1]:1234/v1"
            ) from None
        return cls(str(host), port)


@dataclass(frozen=True)
class Observation:
    status: str
    elapsed_ms: float
    http_status: int | None


@dataclass(frozen=True)
class Catalog:
    observation: Observation
    ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class Completion:
    observation: Observation
    text: str = ""
    first_text_ms: float | None = None
    finish: str | None = None
    termination: str | None = None
    reasoning_seen: bool = False
    completion_tokens: int | None = None
    blocked_output: bool = False


class _Failure(Exception):
    pass


def _ms(start):
    return round((monotonic() - start) * 1000, 1)


def _object(raw):
    try:
        value = strict_json(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise _Failure("invalid_response") from None
    if not isinstance(value, dict):
        raise _Failure("invalid_response")
    if value.get("error") is not None:
        raise _Failure("server_error")
    return value


def _expect_type(response, expected):
    media_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
    if media_type != expected:
        raise _Failure("wrong_format")


def _read_json(response, _start):
    _expect_type(response, "application/json")
    raw = response.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise _Failure("response_limit")
    # An explicit end-of-body larger than what arrived is a broken response.
    if response.length:
        raise _Failure("invalid_response")
    return _object(raw)


def _catalog(response, start):
    models = _read_json(response, start).get("data")
    if not isinstance(models, list):
        raise _Failure("invalid_response")
    ids = []
    for model in models:
        if not isinstance(model, dict) or not isinstance(model.get("id"), str) or not model["id"]:
            raise _Failure("invalid_response")
        ids.append(model["id"])
    return tuple(dict.fromkeys(ids))


def _finish_reason(reason):
    if reason is None:
        return None
    return reason if isinstance(reason, str) and reason in FINISH_REASONS else "other"


def _completion_tokens(obj):
    usage = obj.get("usage")
    value = usage.get("completion_tokens") if isinstance(usage, dict) else None
    return value if type(value) is int and 0 <= value <= 1_000_000_000 else None


def _visible_text(message):
    if not isinstance(message, dict):
        raise _Failure("invalid_response")
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise _Failure("invalid_response")
    return content or ""


def _has_reasoning(message):
    return any(isinstance(message.get(key), str) and message[key]
               for key in ("reasoning_content", "reasoning"))


def _has_blocked_output(message):
    return any(message.get(key) for key in ("tool_calls", "function_call", "refusal"))


def _choices(obj):
    value = obj.get("choices")
    if (not isinstance(value, list) or len(value) > 1
            or (value and not isinstance(value[0], dict))):
        raise _Failure("invalid_response")
    return value


def _chat(response, start):
    obj = _read_json(response, start)
    choices = _choices(obj)
    if not choices:
        raise _Failure("invalid_response")
    choice = choices[0]
    message = choice.get("message")
    visible = _visible_text(message)
    return {
        "text": visible[:MAX_ANSWER_CHARS + 1],
        "finish": _finish_reason(choice.get("finish_reason")),
        "reasoning_seen": _has_reasoning(message),
        "completion_tokens": _completion_tokens(obj),
        "blocked_output": _has_blocked_output(message),
    }


def _sse_events(response):
    """Yield LF or CRLF delimited SSE data, discarding comments and metadata."""
    read_bytes = 0
    fields = []
    while True:
        line = response.readline(MAX_STREAM - read_bytes + 1)
        if not line:
            return
        read_bytes += len(line)
        if read_bytes > MAX_STREAM:
            raise _Failure("response_limit")
        line = line.rstrip(b"\r\n")
        if not line:
            if fields:
                yield b"\n".join(fields)
                fields = []
        elif line == b"data" or line.startswith(b"data:"):
            value = line[5:]
            fields.append(value[1:] if value.startswith(b" ") else value)


def _stream(response, start):
    _expect_type(response, "text/event-stream")
    visible = ""
    first_text = finish = tokens = termination = None
    reasoning_seen = saw_choice = blocked_output = False
    for event in _sse_events(response):
        if event.strip() == b"[DONE]":
            termination = "done_marker"
            break
        obj = _object(event)
        count = _completion_tokens(obj)
        if count is not None:
            tokens = count
        choices = _choices(obj)
        if not choices:  # A usage-only event can follow the last choice.
            continue
        if finish is not None:
            raise _Failure("invalid_response")
        saw_choice = True
        choice = choices[0]
        reason = _finish_reason(choice.get("finish_reason"))
        if reason is not None:
            finish = reason
        delta = choice.get("delta", {})
        chunk = _visible_text(delta)
        if chunk.strip() and first_text is None:
            first_text = _ms(start)
        if len(visible) <= MAX_ANSWER_CHARS:
            visible += chunk[:MAX_ANSWER_CHARS + 1 - len(visible)]
        reasoning_seen = reasoning_seen or _has_reasoning(delta)
        blocked_output = blocked_output or _has_blocked_output(delta)
    else:
        if finish is None or response.length:
            raise _Failure("incomplete_stream")
        termination = "finish_then_eof"

    if not saw_choice:
        raise _Failure("invalid_response")
    return {
        "text": visible,
        "first_text_ms": first_text,
        "finish": finish,
        "termination": termination,
        "reasoning_seen": reasoning_seen,
        "completion_tokens": tokens,
        "blocked_output": blocked_output,
    }


class Client:
    def __init__(self, endpoint, timeout, key=None):
        self.endpoint = endpoint
        self.timeout = timeout
        self.key = key

    def models(self):
        observation, ids = self._request("models", None, _catalog)
        return Catalog(observation, ids or ())

    def complete(self, model, prompt, max_tokens, stream):
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        reader = _stream if stream else _chat
        observation, result = self._request("chat/completions", payload, reader)
        return Completion(observation, **(result or {}))

    def _request(self, route, payload, read):
        headers = {
            "Accept": "application/json, text/event-stream",
            "Accept-Encoding": "identity",
            "Connection": "close",
            "User-Agent": "mechanics-probe",
        }
        if self.key is not None:
            headers["Authorization"] = f"Bearer {self.key}"
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"

        status, code, result = "ok", None, None
        start = monotonic()
        conn = HTTPConnection(self.endpoint.host, self.endpoint.port, timeout=self.timeout)
        expired, timer = Event(), None

        def expire(sock):
            expired.set()
            with suppress(OSError):
                sock.shutdown(SHUT_RDWR)

        try:
            conn.connect()
            remaining = self.timeout - (monotonic() - start)
            if remaining <= 0:
                raise TimeoutError
            timer = Timer(remaining, expire, args=(conn.sock,))
            timer.daemon = True
            timer.start()
            conn.request("GET" if body is None else "POST", f"/v1/{route}", body, headers)
            with conn.getresponse() as response:
                code = response.status
                if not 200 <= code < 300:
                    raise _Failure(_http_status(code))
                result = read(response, start)
        except TimeoutError:
            status = "timeout"
        except ConnectionRefusedError:
            status = "connection_refused"
        except _Failure as failure:
            status = failure.args[0]
        except HTTPException:
            status = "invalid_response"
        except OSError:
            status = "connection_error"
        finally:
            if timer is not None:
                timer.cancel()
            conn.close()

        elapsed = _ms(start)
        if expired.is_set() or elapsed >= self.timeout * 1000:
            status = "timeout"
        return Observation(status, elapsed, code), result if status == "ok" else None


def _http_status(code):
    if 300 <= code < 400:
        return "redirect"
    if code in (401, 403):
        return "auth_required"
    if code in (405, 501):
        return "unsupported"
    return "http_error"
