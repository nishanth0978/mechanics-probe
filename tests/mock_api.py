"""Loopback fixtures for the CLI tests and synthetic demo."""

from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread


MODEL = "/private/mock/model.gguf"
SECRET = "mock-secret-fixture"
RESPONSES = {
    "3.5 m apart": (420, "N"),
    "350 cm apart": (420, "N"),
    "1200 revolutions": (2262, "W"),
    "20 revolutions": (2262, "W"),
    "0.75 kg": (24233, "J"),
    "750 g": (24233, "J"),
    "60 mm": (5.29, "m/s"),
    "6.0 cm": (5.29, "m/s"),
}


def json_reply(handler, data, status=200):
    body = json.dumps(data).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def sse_reply(handler, parts, *, separator=b"\r\n"):
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.end_headers()
    handler.wfile.write(separator.join([*parts, b""]))
    handler.wfile.flush()


def event(data):
    return b"data: " + json.dumps(data).encode()


def chunk(content=None, finish=None, **delta):
    if content is not None:
        delta["content"] = content
    return event({"choices": [{"delta": delta, "finish_reason": finish}]})


def completion(text, finish="stop"):
    return {
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": finish}],
        "usage": {"completion_tokens": 24},
    }


def replay(handler, payload, *, unit_slip=False):
    prompt = payload["messages"][0]["content"]
    value, unit = next(answer for marker, answer in RESPONSES.items() if marker in prompt)
    if unit_slip and "350 cm apart" in prompt:
        value = 0.42
    text = json.dumps({"value": value, "unit": unit})
    if not payload["stream"]:
        json_reply(handler, completion(text))
        return
    sse_reply(handler, [
        b": keep-alive", b"",
        chunk(role="assistant"), b"",
        chunk(reasoning_content="private mock reasoning"), b"",
        chunk(text[:10]), b"", chunk(text[10:]), b"",
        chunk(finish="stop"), b"",
        event({"choices": [], "usage": {"completion_tokens": 24}}), b"",
        b"data: [DONE]", b"",
    ])


@contextmanager
def serve(chat=replay, *, discover=None):
    catalog = discover or (lambda handler: json_reply(handler, {"data": [{"id": MODEL}]}))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.requests.append((self.path, None, self.headers.get("Authorization")))
            if self.path == "/v1/models":
                catalog(self)
            else:
                json_reply(self, {}, 404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            payload = json.loads(body)
            self.server.requests.append((self.path, payload, self.headers.get("Authorization")))
            if self.path == "/v1/chat/completions":
                with suppress(BrokenPipeError, ConnectionResetError):
                    chat(self, payload)
            else:
                json_reply(self, {}, 404)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        requests: list

    with Server(("127.0.0.1", 0), Handler) as server:
        server.requests = []
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", server.requests
        finally:
            server.shutdown()
            thread.join()
