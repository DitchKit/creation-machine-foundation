"""Portable subset of the verified Local AI Assistant streaming transport."""
from http.client import HTTPConnection
import json
import socket
from threading import Event


class OllamaTransport:
    def __init__(self, assignment, model):
        self.model = model
        self.connection = HTTPConnection("127.0.0.1", 11434, timeout=125)
        self.cancelled = Event()
        self.sock = None

    def abort(self):
        self.cancelled.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def generate(self, prompt, schema):
        size = len(prompt.encode())
        tokens = 128 if size <= 850 else 256
        context = max(512, min(16384, size + tokens + 64))
        self.connection.connect()
        self.sock = self.connection.sock
        if self.cancelled.is_set():
            raise InterruptedError
        self.connection.request(
            "POST", "/api/generate",
            body=json.dumps({
                "model": self.model, "prompt": prompt, "format": schema,
                "stream": True, "keep_alive": 0,
                "options": {"temperature": 0, "num_thread": 1,
                            "num_ctx": context, "num_predict": tokens},
            }),
            headers={"Content-Type": "application/json"},
        )
        with self.connection.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"Local model request failed (HTTP {response.status}).")
            chunks = []
            for line in response:
                if self.cancelled.is_set():
                    raise InterruptedError
                event = json.loads(line)
                if "error" in event:
                    raise RuntimeError("Local model could not finish the draft.")
                self.stage = "Generating draft"
                chunks.append(event.get("response", ""))
                if event.get("done"):
                    self.stage = "Checking draft"
                    return {"response": "".join(chunks)}
        raise RuntimeError("Local model disconnected before finishing the draft.")
