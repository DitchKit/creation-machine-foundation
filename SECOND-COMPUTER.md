# Second-computer qualification

Compatibility remains pending until these checks run on a separate physical computer.

## Offline baseline

Use a compatible Linux computer with Python 3.11 or later including sqlite3 and a browser. A writable location and a free loopback port are required. No Python packages, network service, accounts or model are needed for this baseline.

1. Copy the public source checkout to a new writable path containing spaces. Leave the original development workspace unavailable. Verify the checkout matches its recorded commit before testing.
2. Disconnect the test computer from external networks using an operator-approved method while retaining loopback. From the extraction, run `sh start.sh --data-dir ./second-host-data`, then open the printed address.
3. Paste the neutral sample from `templates/observation-note-v1/sample.txt`. Generate a draft, edit it, save a revision, approve that exact revision, and save the artifact. Reopen and download it. Confirm the original text, AI/fixture provenance, approval revision and artifact SHA-256 remain visible.
4. Stop with Ctrl+C, restart against the same data directory, and reopen the saved file. Optionally run `python3 -B -m unittest -v test_foundation test_integration` from a writable directory.
5. Record the computer model, Linux release, Python version, browser, test path, source commit hash, output hash, and observed result.

## Guarded live qualification

Separately qualify the target computer's existing guarded Ollama installation before selecting this mode. The public source includes the reusable adapter and streaming client source. Host Ollama, the Qwen model, and the host thermal service remain separately provisioned. Review model and runtime distribution rights before any external product release.

The current profile attests a user service named `creation-machine-ollama-guard.service`, a loopback-only Ollama listener at port 11434 inside its cgroup, one logical CPU, 75% quota, a detectable CPU package sensor, firmware low-power profile and power-profiles-daemon power-saver state. This exact attestation targets the qualified ThinkPad-style host. Other hardware and profiles require a separately approved qualification, including guard and cutoff tests with inert workers.

With the approved host guard already active and the CPU package below 70 °C, start `sh start.sh --provider guarded-ollama --data-dir ./second-host-live-data`. Arm an independent controlled-test monitor for qualification and preserve the system's 90 °C emergency guard. Run one short neutral assignment and record elapsed time, temperature, memory, exact saved and reopened contents, and recovery. Do not qualify live mode if the guard cannot be independently verified.
