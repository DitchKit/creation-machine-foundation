"""Project records and reusable product workflow. No external packages."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys
from threading import Event, Lock
from uuid import uuid4

HERE = Path(__file__).resolve().parent
if not (HERE / "provider.py").is_file():
    sys.path.insert(0, str(HERE.parent / "provider-adapter-v1"))
from provider import Cancelled, Generation, ProviderError


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def checked_text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Enter {label} (1–{limit} characters).")
    return value


class Product:
    def __init__(self, path):
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        self.id = config["id"]
        self.version = config["version"]
        self.name = checked_text(config["name"], "a product name", 100)
        self.instructions = checked_text(config["instructions"], "product instructions", 4000)
        self.input_label = checked_text(config.get("input_label", "Assignment"), "input label", 100)
        self.input_hint = checked_text(config.get("input_hint", "Describe your input."), "input hint", 200)
        self.timeout_seconds = config.get("timeout_seconds", 90)
        if type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 125:
            raise ValueError("Product timeout must be from 1 to 125 seconds")
        self.filename = config["filename"]
        self.fields = config["fields"]
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", self.id) or type(self.version) is not int or self.version < 1:
            raise ValueError("Invalid product identity")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,75}\.md", self.filename):
            raise ValueError("Invalid artifact filename")
        if not self.fields or len(self.fields) > 12 or any(
            not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name) or kind not in {"string", "string-list"}
            for name, kind in self.fields.items()
        ):
            raise ValueError("Invalid product fields")
        self.schema = {"type": "object", "required": list(self.fields), "additionalProperties": False,
                       "properties": {name: ({"type": "string"} if kind == "string" else
                                      {"type": "array", "items": {"type": "string"}})
                                      for name, kind in self.fields.items()}}
        self.digest = sha256(encode(config).encode()).hexdigest()

    def generate(self, provider, original, cancel):
        if "structured-json" not in provider.capabilities:
            raise ValueError("This product requires structured JSON support.")
        result = provider.generate(Generation(
            self.instructions + "\nOperator input: " + json.dumps(original, ensure_ascii=False), self.schema, self.timeout_seconds
        ), cancel)
        return result, self.render(result.value)

    def render(self, value):
        if set(value) != set(self.fields):
            raise ValueError("The draft does not match the product fields.")
        sections = []
        for field, kind in self.fields.items():
            content = value[field]
            if kind == "string":
                body = checked_text(content, field, 2000)
            else:
                if not isinstance(content, list) or not 1 <= len(content) <= 30:
                    raise ValueError(f"Expected a nonempty list for {field}.")
                body = "\n".join("- " + checked_text(item, field, 500) for item in content)
            sections.append(f"## {field.replace('_', ' ').title()}\n\n{body}")
        return "\n\n".join(sections) + "\n"


class Records:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, product TEXT NOT NULL, product_version INTEGER NOT NULL,
                    product_hash TEXT NOT NULL, filename TEXT NOT NULL, original TEXT NOT NULL, state TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id),
                    kind TEXT NOT NULL, time TEXT NOT NULL, details TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    job TEXT NOT NULL REFERENCES jobs(id), version INTEGER NOT NULL,
                    body TEXT NOT NULL, PRIMARY KEY(job, version)
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    job TEXT NOT NULL REFERENCES jobs(id), version INTEGER NOT NULL,
                    filename TEXT NOT NULL, body BLOB NOT NULL, digest TEXT NOT NULL,
                    PRIMARY KEY(job, version)
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT id FROM jobs WHERE state='running'").fetchall():
                db.execute("UPDATE jobs SET state='interrupted' WHERE id=?", (row["id"],))
                self.event(db, row["id"], "interrupted", {"reason": "Application restarted"})

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def event(self, db, job, kind, details):
        db.execute("INSERT INTO events(job,kind,time,details) VALUES(?,?,?,?)",
                   (job, kind, now(), encode(details)))

    def start(self, product, original, retry_of=None):
        key = uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                       (key, product.id, product.version, product.digest, product.filename, original, "running", 0, now()))
            self.event(db, key, "submitted", {"retry_of": retry_of})
        return key

    def fail(self, key, state, reason):
        with self.connect() as db:
            changed = db.execute("UPDATE jobs SET state=? WHERE id=? AND state='running'", (state, key))
            if changed.rowcount:
                self.event(db, key, state, {"reason": reason})
            return bool(changed.rowcount)

    def receive(self, key, result, body):
        with self.connect() as db:
            changed = db.execute("UPDATE jobs SET state='review',revision=1 WHERE id=? AND state='running'", (key,))
            if changed.rowcount:
                db.execute("INSERT INTO revisions VALUES(?,?,?)", (key, 1, body))
                self.event(db, key, "generated", {"provider": result.provider, "model": result.model,
                           "raw_output": result.value, "seconds": result.seconds})

    def list(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY created DESC")]

    def read(self, key):
        with self.connect() as db:
            db.execute("BEGIN")
            job = db.execute("SELECT * FROM jobs WHERE id=?", (key,)).fetchone()
            if job is None:
                raise KeyError("Assignment not found.")
            data = dict(job)
            data["events"] = [dict(row) | {"details": json.loads(row["details"])} for row in
                              db.execute("SELECT * FROM events WHERE job=? ORDER BY seq", (key,))]
            data["revisions"] = [dict(row) for row in
                                 db.execute("SELECT version,body FROM revisions WHERE job=? ORDER BY version", (key,))]
            data["artifacts"] = [dict(row) for row in
                                 db.execute("SELECT version,filename,digest FROM artifacts WHERE job=? ORDER BY version", (key,))]
            return data

    def transition(self, key, action, version, body=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT state,revision,filename FROM jobs WHERE id=?", (key,)).fetchone()
            if job is None:
                raise KeyError("Assignment not found.")
            if job["revision"] != version:
                raise Conflict("A newer revision exists. Reopen the assignment.")
            state = job["state"]
            current = db.execute("SELECT body FROM revisions WHERE job=? AND version=?", (key, version)).fetchone()
            if action == "revise" and state in {"review", "approved", "saved"}:
                body = checked_text(body, "revision text", 18000)
                if body.replace("\r\n", "\n") == current["body"].replace("\r\n", "\n"):
                    return
                db.execute("INSERT INTO revisions VALUES(?,?,?)", (key, version + 1, body))
                db.execute("UPDATE jobs SET state='review',revision=? WHERE id=?", (version + 1, key))
                self.event(db, key, "revised", {"version": version + 1})
            elif action == "approve" and state == "review":
                digest = sha256(current["body"].encode()).hexdigest()
                db.execute("UPDATE jobs SET state='approved' WHERE id=?", (key,))
                self.event(db, key, "approved", {"version": version, "sha256": digest})
            elif action == "save" and state == "approved":
                content = current["body"].encode()
                digest = sha256(content).hexdigest()
                stem = Path(job["filename"]).stem
                versioned = f"{stem}-{key[:8]}-v{version}.md"
                db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?)", (key, version, versioned, content, digest))
                db.execute("UPDATE jobs SET state='saved' WHERE id=?", (key,))
                self.event(db, key, "saved", {"version": version, "filename": versioned, "sha256": digest})
            elif action == "save" and state == "saved":
                return
            else:
                raise Conflict("That action is unavailable in the current assignment state.")

    def reopen(self, key, version):
        with self.connect() as db:
            row = db.execute("SELECT * FROM artifacts WHERE job=? AND version=?", (key, version)).fetchone()
            if row is None:
                raise KeyError("Saved artifact not found.")
            if sha256(row["body"]).hexdigest() != row["digest"]:
                raise Conflict("Saved artifact failed its integrity check.")
            return dict(row)


class Workflow:
    def __init__(self, records, product, provider_factory):
        self.records = records
        self.product = product
        self.provider_factory = provider_factory
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.lock = Lock()
        self.active = {}

    def submit(self, original, retry_of=None):
        checked_text(original, "assignment text", 3500)
        with self.lock:
            if self.active:
                raise Conflict("An assignment is already running. Wait or cancel it first.")
            key = self.records.start(self.product, original, retry_of)
            cancel = self.active[key] = Event()
            self.pool.submit(self.process, key, original, cancel)
        return key

    def process(self, key, original, cancel):
        try:
            result, body = self.product.generate(self.provider_factory(original), original, cancel)
            self.records.receive(key, result, body)
        except Cancelled:
            self.records.fail(key, "cancelled", "Generation cancelled.")
        except (ProviderError, ValueError) as error:
            self.records.fail(key, "failed", str(error))
        except Exception:
            self.records.fail(key, "failed", "Unexpected processing error. The original input was preserved.")
            raise
        finally:
            with self.lock:
                self.active.pop(key, None)

    def cancel(self, key):
        with self.lock:
            if key in self.active and self.records.fail(key, "cancelled", "Operator cancelled generation."):
                self.active[key].set()
                return
        raise Conflict("The assignment is no longer running.")

    def retry(self, key):
        record = self.records.read(key)
        if record["state"] not in {"failed", "interrupted", "cancelled"}:
            raise Conflict("Only failed, interrupted or cancelled assignments can be retried.")
        if record["product_hash"] != self.product.digest:
            raise Conflict("Open the matching product configuration before retrying.")
        return self.submit(record["original"], retry_of=key)
