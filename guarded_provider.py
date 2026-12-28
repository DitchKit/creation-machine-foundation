"""Verify the existing host guard and layer a controlled-test cutoff on its client."""
from pathlib import Path
import os
import re
import subprocess
from threading import Event, Thread

from ollama_transport import OllamaTransport
from provider import OllamaProvider, Unavailable

UNIT = "creation-machine-ollama-guard.service"
PROFILE = Path("/sys/firmware/acpi/platform_profile")
CGROUPS = Path("/sys/fs/cgroup")


def command(*args):
    return subprocess.check_output(args, text=True, timeout=4).strip()


def temperature_sensor():
    for name in Path("/sys/class/thermal").glob("thermal_zone*/type"):
        if name.read_text().strip() == "x86_pkg_temp":
            return name.with_name("temp")
    raise Unavailable("CPU package sensor is unavailable.")


def temperature(sensor):
    value = int(sensor.read_text()) / 1000
    if not 0 < value < 130:
        raise Unavailable("CPU package sensor reported an invalid value.")
    return value


def verify_host():
    try:
        if command("systemctl", "--user", "is-active", UNIT) != "active":
            raise Unavailable("The installed Ollama guard is inactive.")
        group = command("systemctl", "--user", "show", UNIT, "-p", "ControlGroup", "--value")
        if not group.startswith("/") or not group.endswith("/" + UNIT):
            raise Unavailable("The installed Ollama guard has no identifiable service cgroup.")
        listeners = command("ss", "-H", "-ltnp", "sport = :11434")
        pid_match = re.search(r'127\.0\.0\.1:11434\s.*\("ollama",pid=(\d+),', listeners)
        if len(listeners.splitlines()) != 1 or not pid_match:
            raise Unavailable("The guarded Ollama listener is unavailable.")
        pid = int(pid_match[1])
        if not any(line.split(":", 2)[-1] == group for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines()):
            raise Unavailable("Ollama is outside the guard cgroup.")
        quota, period = (CGROUPS / group.lstrip("/") / "cpu.max").read_text().split()
        if quota == "max" or int(quota) * 4 != int(period) * 3 or len(os.sched_getaffinity(pid)) != 1:
            raise Unavailable("The qualified CPU restrictions are missing.")
        if PROFILE.read_text().strip() != "low-power" or command("powerprofilesctl", "get") != "power-saver":
            raise Unavailable("The qualified low-power profile is not active.")
        sensor = temperature_sensor()
        if temperature(sensor) >= 70:
            raise Unavailable("CPU package temperature must be below 70 °C before dispatch.")
        return sensor
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise Unavailable("Could not verify the installed Ollama guard, CPU limits and power profile.") from error


def stop_guarded_service():
    subprocess.run(["systemctl", "--user", "kill", "--kill-whom=all", "--signal=KILL", UNIT],
                   check=False, timeout=5)
    subprocess.run(["systemctl", "--user", "stop", UNIT], check=True, timeout=5)


class GuardedProvider:
    name = "ollama"
    capabilities = OllamaProvider.capabilities

    def __init__(self, model="qwen2.5-coder:3b"):
        self.adapter = OllamaProvider(model, OllamaTransport)

    def generate(self, request, cancel=None):
        sensor = verify_host()
        finished, stop = Event(), Event()
        failures = []

        def monitor():
            while not finished.is_set():
                try:
                    if cancel is not None and cancel.is_set():
                        stop.set()
                    if temperature(sensor) >= 80 or PROFILE.read_text().strip() != "low-power":
                        raise Unavailable("Controlled inference stopped at the 80 °C limit or lost its power profile.")
                except (OSError, ValueError, Unavailable) as error:
                    failures.append(error)
                    stop.set()
                    try:
                        stop_guarded_service()
                    except (OSError, subprocess.SubprocessError) as stop_error:
                        failures.append(stop_error)
                    return
                finished.wait(0.1)

        worker = Thread(target=monitor, daemon=True)
        worker.start()
        try:
            result = self.adapter.generate(request, stop)
        finally:
            finished.set()
            worker.join()
            if failures:
                raise Unavailable(f"Controlled safety stop: {failures[0]}") from failures[0]
        return result
