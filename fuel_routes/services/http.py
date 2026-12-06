"""Shared bits for calls to free external services."""

from collections import Counter


class ExternalServiceError(Exception):
    """A free map/routing/geocoding service failed or timed out."""


class CallCounter:
    """Counts external API calls made while answering one request (reported in the response)."""

    def __init__(self):
        self.calls: Counter[str] = Counter()

    def increment(self, service: str) -> None:
        self.calls[service] += 1

    @property
    def total(self) -> int:
        return sum(self.calls.values())

    def as_dict(self) -> dict[str, int]:
        return dict(self.calls)
