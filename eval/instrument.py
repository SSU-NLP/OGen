"""Speed/cost instrumentation: wrap an OpenAI-compatible client so every
chat.completions.create call records latency + token usage + call count.

`reason()` and the catalog runner both go through `client.chat.completions.create`,
so monkeypatching that one bound method captures the whole condition's cost.
"""
from __future__ import annotations

import time


class Recorder:
    def __init__(self) -> None:
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.latency_s = 0.0

    def add(self, usage, dt: float) -> None:
        self.calls += 1
        self.latency_s += dt
        if usage is not None:
            self.prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
            self.completion_tokens += getattr(usage, "completion_tokens", 0) or 0

    def as_dict(self) -> dict:
        return {
            "llm_calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "latency_s": round(self.latency_s, 3),
        }


def instrument_client(client, recorder: Recorder):
    """Monkeypatch client.chat.completions.create to record into `recorder`."""
    original = client.chat.completions.create

    def create(*args, **kwargs):
        t = time.perf_counter()
        resp = original(*args, **kwargs)
        recorder.add(getattr(resp, "usage", None), time.perf_counter() - t)
        return resp

    client.chat.completions.create = create
    return client
