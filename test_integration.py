"""Exercise the new guard binding without a live model or hardware changes."""
import unittest
from unittest.mock import patch

from guarded_provider import GuardedProvider
from provider import Cancelled, Generation, Result, Unavailable


class GuardBindingTests(unittest.TestCase):
    def test_unqualified_host_never_reaches_provider(self):
        provider = GuardedProvider()
        with (
            patch("guarded_provider.verify_host", side_effect=Unavailable("Guard unavailable")),
            patch.object(provider.adapter, "generate") as upstream,
        ):
            with self.assertRaisesRegex(Unavailable, "Guard unavailable"):
                provider.generate(Generation("Test", {}))
        upstream.assert_not_called()

    def test_sample_at_cutoff_stops_guard_and_transport(self):
        provider = GuardedProvider()

        def upstream(_request, stop):
            if not stop.wait(1):
                self.fail("Controlled stop did not reach transport")
            raise Cancelled("Fixture interrupted")

        with (
            patch("guarded_provider.verify_host"),
            patch("guarded_provider.temperature", return_value=80),
            patch("guarded_provider.stop_guarded_service") as shutdown,
            patch.object(provider.adapter, "generate", side_effect=upstream),
        ):
            with self.assertRaisesRegex(Unavailable, "80 °C"):
                provider.generate(Generation("Test", {}))
        shutdown.assert_called_once()

    def test_normal_completion_returns_provider_result(self):
        provider = GuardedProvider()
        expected = Result("ollama", "fixture", {"value": "ok"}, 0)
        with (
            patch("guarded_provider.verify_host"),
            patch("guarded_provider.temperature", return_value=45),
            patch("guarded_provider.PROFILE") as profile,
            patch("guarded_provider.stop_guarded_service") as shutdown,
            patch.object(provider.adapter, "generate", return_value=expected),
        ):
            profile.read_text.return_value = "low-power"
            self.assertIs(provider.generate(Generation("Test", {})), expected)
        shutdown.assert_not_called()


if __name__ == "__main__":
    unittest.main()
