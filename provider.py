"""Provider-neutral contract for local structured generation."""
from dataclasses import dataclass
import json
from threading import Event, Thread
from time import monotonic
from typing import Protocol

CONTRACT_VERSION = 1


class ProviderError(RuntimeError):
    pass


class Cancelled(ProviderError):
    pass


class TimedOut(ProviderError):
    pass


class InvalidResponse(ProviderError):
    pass


class Unavailable(ProviderError):
    pass


@dataclass(frozen=True)
class Generation:
    prompt: str
    schema: dict
    timeout_seconds: float = 90


@dataclass(frozen=True)
class Result:
    provider: str
    model: str
    value: dict
    seconds: float


class Provider(Protocol):
    name: str
    capabilities: frozenset[str]

    def generate(self, request: Generation, cancel: Event | None = None) -> Result: ...


def parse_object(raw):
    try:
        value = json.loads(raw["response"])
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidResponse("Provider did not return valid JSON") from error
    if not isinstance(value, dict):
        raise InvalidResponse("Provider did not return a JSON object")
    return value


class OllamaProvider:
    name = "ollama"
    capabilities = frozenset({"structured-json", "cancellation", "offline"})

    def __init__(self, model, transport):
        self.model = model
        self.transport = transport

    def generate(self, request, cancel=None):
        if not 0 < request.timeout_seconds <= 125:
            raise ValueError("Timeout must be above zero and at most 125 seconds")
        if cancel is not None and cancel.is_set():
            raise Cancelled("Generation cancelled")
        started = monotonic()
        job = self.transport(request.prompt, self.model)
        finished = Event()
        expired = Event()
        def supervise():
            while not finished.is_set():
                left = request.timeout_seconds - (monotonic() - started)
                if left <= 0:
                    expired.set()
                    job.abort()
                    return
                if cancel is not None and cancel.is_set():
                    job.abort()
                    return
                finished.wait(min(0.1, left) if cancel is not None else left)

        supervisor = Thread(target=supervise, daemon=True)
        supervisor.start()
        try:
            try:
                raw = job.generate(request.prompt, request.schema)
            except Exception as error:
                if expired.is_set():
                    raise TimedOut("Provider deadline elapsed") from error
                if cancel is not None and cancel.is_set():
                    raise Cancelled("Generation cancelled") from error
                raise Unavailable("Ollama request could not complete") from error
            if expired.is_set() or monotonic() - started >= request.timeout_seconds:
                raise TimedOut("Provider deadline elapsed")
            if cancel is not None and cancel.is_set():
                raise Cancelled("Generation cancelled")
            return Result(self.name, self.model, parse_object(raw), monotonic() - started)
        finally:
            finished.set()
            supervisor.join()
            job.connection.close()


class FixtureProvider:
    name = "fixture"
    capabilities = frozenset({"structured-json", "offline"})

    def __init__(self, raw):
        self.raw = raw

    def generate(self, request, cancel=None):
        if cancel is not None and cancel.is_set():
            raise Cancelled("Generation cancelled")
        return Result(self.name, "fixture-v1", parse_object(self.raw), 0)
