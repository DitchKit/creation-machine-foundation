# Creation Machine Foundation v1.1

A small offline-first, dependency-free Python reference framework for building reviewable local software workflows. This is the first public source release from the Creation Machine project, intended to help independent developers retain ownership of their data, review exact revisions, and recover approved work without another subscription.

## What works

- A browser interface on loopback, structured product configuration, local SQLite records and an offline deterministic demonstration provider.
- Draft generation from a title and observations, exact revision approval, saving, digest-verified reopening and recovery after restart.
- A separately qualified optional Ollama provider interface with host guard checks. The host guard, model and runtime are not supplied; do not use live mode on an unqualified host.

## Start and use

Requirements: Linux, Python 3.11+ with sqlite3, a writable directory and a current browser. No paid dependencies, model, internet connection or account are needed for the offline demo.

Download or clone this repository. Open a terminal in that directory and run `sh start.sh`. Open the local address printed at startup (normally http://127.0.0.1:8772). Paste the neutral sample in `templates/observation-note-v1/sample.txt` into the assignment field.

1. Generate a draft and review the original and generated text.
2. Save edits as a revision. Approval applies to the current stored revision.
3. Approve the stored draft, save the approved artifact, then reopen or download it.
4. Stop with Ctrl+C and restart to recover the saved record. A failed or interrupted assignment can be retried from the preserved original.

The local database is created in `local-data` by default; use `--data-dir /path/to/project` for a separate project store. Use `--port` if 8772 is occupied. Do not expose the server to a network or share the private local database.

## Tests and limits

Run `python3 -B -m unittest -v test_foundation test_integration`. All eight tests passed on the audited source, including simulated safety checks. A separate local loopback test verified startup, draft, rejection of unapproved save, revision, approval, exact download and restart recovery. Live guarded inference and independent physical-computer qualification remain unverified for this public source release.

See [second-computer qualification](SECOND-COMPUTER.md). Product scope and field definitions live in `templates/observation-note-v1/product.json`. Integrators can bind a different provider factory to Workflow with a matching output schema. Never remove host safety controls.

## License and scope

MIT licensed; open-source contributions welcome. This is an early-stage reference framework, not the complete Creation Machine, unrestricted coding agent, or a claim of established adoption. Private project records, credentials, model weights, installed host software and separate DitchKit commercial products are excluded. The optional third-party model/runtime and host guard are not included or covered by this license.

Maintained by the Creation Machine project owner with AI assistance. Please file issues with reproducible examples and no private project data.
