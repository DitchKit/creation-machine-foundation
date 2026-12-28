"""Offline observation-note example using the shared fixture adapter."""
from foundation import encode
from provider import FixtureProvider


def observation_fixture(original):
    title, *observations = [line.strip() for line in original.splitlines() if line.strip()]
    return FixtureProvider({"response": encode({"title": title, "observations": observations})})
