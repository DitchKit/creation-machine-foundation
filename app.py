"""Local browser interface for shared project records."""
import argparse
import fcntl
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
from urllib.parse import parse_qs, urlsplit

from demo import observation_fixture
from foundation import Conflict, HERE, Product, Records, Workflow


def page(title, body, refresh=False):
    meta = '<meta http-equiv="refresh" content="2">' if refresh else ""
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{escape(title)}</title>
<style>
body{{font:1rem system-ui;color:#162a2b;background:#f4f7f5;margin:0}}
main{{max-width:52rem;margin:2rem auto;padding:0 1rem}}
section{{background:white;border:1px solid #d5e0da;border-radius:.55rem;padding:1rem;margin:1rem 0}}
h1,h2{{line-height:1.15}} a{{color:#14645d}}
textarea{{display:block;width:100%;box-sizing:border-box;min-height:9rem;margin:.5rem 0;padding:.65rem;font:inherit}}
button{{background:#155e56;color:white;border:0;border-radius:.35rem;padding:.6rem .9rem;font:inherit;margin:.3rem 0}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere}} .actions form{{display:inline-block;margin-right:.6rem}}
</style><main>{body}</main></html>"""


class Web(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    @property
    def workflow(self):
        return self.server.workflow

    def reply(self, status, body, content_type="text/html; charset=utf-8", filename=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def form(self, target, label, fields="", version=None):
        version_tag = "" if version is None else f'<input type="hidden" name="version" value="{version}">'
        return (f'<form method="post" action="{target}">'
                f'<input type="hidden" name="token" value="{self.server.token}">'
                f'{version_tag}{fields}<button type="submit">{label}</button></form>')

    def home(self):
        product = self.workflow.product
        items = "".join(
            f'<li><a href="/jobs/{row["id"]}">{escape(row["original"][:65])}</a> · {escape(row["state"])}</li>'
            for row in self.workflow.records.list()
        )
        form = self.form("/jobs", "Generate draft",
                         f'<label for="assignment">{escape(product.input_label)}</label>'
                         f'<textarea id="assignment" name="original" maxlength="3500" '
                         f'placeholder="{escape(product.input_hint)}" required></textarea>')
        return page(product.name, f'<h1>{escape(product.name)}</h1>'
                    f'<p>{escape(product.instructions)}</p><p>{escape(self.server.provider_label)}</p>'
                    f'<section><h2>New assignment</h2>{form}</section>'
                    f'<section><h2>Project records</h2><ul>{items or "<li>No assignments yet.</li>"}</ul></section>')

    def job_page(self, record):
        key, state, version = (record[name] for name in ("id", "state", "revision"))
        base = f"/jobs/{key}"
        latest = record["revisions"][-1]["body"] if record["revisions"] else ""
        actions = ""
        if state == "running":
            actions = "<p>Generation in progress. This page refreshes automatically.</p>"
            actions += self.form(base + "/cancel", "Cancel generation")
        if state in {"failed", "interrupted", "cancelled"}:
            actions += self.form(base + "/retry", "Retry from original input")
        if state in {"review", "approved", "saved"}:
            edit = ('<label for="body">Revision text</label>'
                    f'<textarea id="body" name="body" maxlength="18000" required>{escape(latest)}</textarea>')
            actions += f"<p>Stored revision {version}</p>"
            actions += self.form(base + "/revise", "Save revision for review", edit, version)
        if state == "review":
            actions += "<p>Approval applies to the stored draft. Save any edits as a revision first.</p>"
            actions += self.form(base + "/approve", "Approve stored draft", version=version)
        if state == "approved":
            actions += self.form(base + "/save", "Save approved artifact", version=version)
        files = "".join(f'<li><a href="{base}/artifacts/{file["version"]}">{escape(file["filename"])}</a></li>'
                        for file in record["artifacts"])
        history = "".join(f'<li><strong>Revision {row["version"]}</strong><pre>{escape(row["body"])}</pre></li>'
                          for row in record["revisions"])
        evidence = escape(json.dumps(record["events"], indent=2, ensure_ascii=False))
        return page("Assignment", f'<p><a href="/">All assignments</a></p><h1>Assignment</h1>'
                    f'<p role="status">{escape(state.title())}</p><section><h2>Original input</h2>'
                    f'<pre>{escape(record["original"])}</pre></section>'
                    f'<section><h2>Review and save</h2>{actions}'
                    f'<h3>Saved artifacts</h3><ul>{files or "<li>No saved artifact yet.</li>"}</ul></section>'
                    f'<section><details><summary>Revision history</summary><ol>{history}</ol></details>'
                    f'<details><summary>Production evidence</summary><pre>{evidence}</pre></details></section>',
                    refresh=state == "running")

    def local_request(self):
        port = self.server.server_port
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_GET(self):
        if not self.local_request():
            return self.reply(403, "Use the loopback address printed at startup.", "text/plain")
        path = urlsplit(self.path).path
        try:
            if path == "/":
                return self.reply(200, self.home())
            match = re.fullmatch(r"/jobs/([0-9a-f]{32})", path)
            if match:
                return self.reply(200, self.job_page(self.workflow.records.read(match[1])))
            match = re.fullmatch(r"/jobs/([0-9a-f]{32})/artifacts/(\d{1,8})(/download)?", path)
            if match:
                item = self.workflow.records.reopen(match[1], int(match[2]))
                if match[3]:
                    return self.reply(200, item["body"], "text/markdown; charset=utf-8", item["filename"])
                return self.reply(200, page(item["filename"],
                    f'<p><a href="/jobs/{match[1]}">Return to assignment</a></p>'
                    f'<h1>{escape(item["filename"])}</h1><p>SHA-256 verified</p>'
                    f'<pre>{escape(item["body"].decode())}</pre><p><a href="{path}/download">Download file</a></p>'))
            raise KeyError("Page not found.")
        except (KeyError, ValueError) as error:
            self.problem(error)

    def do_POST(self):
        if not self.local_request():
            return self.reply(403, "Use the loopback address printed at startup.", "text/plain")
        path = urlsplit(self.path).path
        try:
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                raise ValueError("Submit the form from the local interface.")
            count = int(self.headers.get("Content-Length", "0"))
            if not 0 < count <= 256000:
                raise ValueError("Invalid form size.")
            data = parse_qs(self.rfile.read(count).decode(), keep_blank_values=True, max_num_fields=8)
            if data.get("token") != [self.server.token]:
                return self.reply(403, page("Expired form", '<h1>Form expired</h1><p><a href="/">Open a fresh form</a></p>'))
            if path == "/jobs":
                key = self.workflow.submit(data.get("original", [""])[0])
            else:
                match = re.fullmatch(r"/jobs/([0-9a-f]{32})/(revise|approve|save|cancel|retry)", path)
                if not match:
                    raise KeyError("Action not found.")
                key, action = match.groups()
                if action == "cancel":
                    self.workflow.cancel(key)
                elif action == "retry":
                    key = self.workflow.retry(key)
                else:
                    self.workflow.records.transition(key, action, int(data.get("version", ["0"])[0]),
                                                     data.get("body", [None])[0])
            self.send_response(303)
            self.send_header("Location", f"/jobs/{key}")
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (KeyError, ValueError) as error:
            self.problem(error)

    def problem(self, error):
        status = 404 if isinstance(error, KeyError) else 409 if isinstance(error, Conflict) else 400
        self.reply(status, page("Assignment error", f'<h1>Action unavailable</h1>'
                               f'<p>{escape(str(error))}</p><p><a href="/">Return to assignments</a></p>'))


def server(port, workflow, provider_label="Offline demonstration provider"):
    http = ThreadingHTTPServer(("127.0.0.1", port), Web)
    http.workflow, http.provider_label = workflow, provider_label
    http.token = secrets.token_urlsafe(32)
    return http


def main(product_factory=Product, fixture_factory=observation_fixture,
         fixture_label="Offline demonstration provider"):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("fixture", "guarded-ollama"), default="fixture")
    parser.add_argument("--port", type=int, default=8772)
    parser.add_argument("--data-dir", type=Path, default=HERE / "local-data")
    parser.add_argument("--product", type=Path, default=HERE / "templates/observation-note-v1/product.json")
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    with (args.data_dir / ".instance.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Another instance already owns this data directory.")
        product = product_factory(args.product)
        provider = fixture_factory
        label = fixture_label
        if args.provider == "guarded-ollama":
            from guarded_provider import GuardedProvider
            guarded = GuardedProvider()
            provider = lambda original: guarded
            label = "Guarded local Ollama · Qwen · 80 °C controlled stop"
        workflow = Workflow(Records(args.data_dir / "project.sqlite3"), product, provider)
        with server(args.port, workflow, label) as http:
            print(f"Open http://127.0.0.1:{http.server_port} in your browser.", flush=True)
            try:
                http.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                for key in list(workflow.active):
                    try:
                        workflow.cancel(key)
                    except Conflict:
                        pass
                workflow.pool.shutdown()


if __name__ == "__main__":
    main()
