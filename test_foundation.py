from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from demo import observation_fixture
from foundation import Cancelled, Conflict, HERE, Product, Records, Workflow
from provider import FixtureProvider, Unavailable

PRODUCT = HERE / "templates/observation-note-v1/product.json"
SAMPLE = PRODUCT.with_name("sample.txt").read_text()


class FoundationTests(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(TemporaryDirectory())
        self.database = Path(work) / "project.sqlite3"
        self.records = Records(self.database)
        self.product = Product(PRODUCT)
        self.workflow = Workflow(self.records, self.product, observation_fixture)
        self.addCleanup(self.workflow.pool.shutdown)

    def reviewed(self):
        key = self.workflow.submit(SAMPLE)
        self.workflow.pool.submit(lambda: None).result(2)
        self.assertEqual(self.records.read(key)["state"], "review")
        return key

    def test_original_generated_revision_approval_and_reopen(self):
        key = self.reviewed()
        revised = "Reviewed observation.\n"
        with self.assertRaises(Conflict):
            self.records.transition(key, "save", 1)
        self.records.transition(key, "revise", 1, revised)
        with self.assertRaises(Conflict):
            self.records.transition(key, "approve", 1)
        self.records.transition(key, "approve", 2)
        self.records.transition(key, "save", 2)
        self.records.transition(key, "save", 2)
        reopened = Records(self.database)
        job = reopened.read(key)
        self.assertEqual(job["original"], SAMPLE)
        self.assertIn("sample label", job["revisions"][0]["body"])
        self.assertEqual(job["revisions"][1]["body"], revised)
        self.assertEqual([e["kind"] for e in job["events"]],
                         ["submitted", "generated", "revised", "approved", "saved"])
        record = reopened.reopen(key, 2)
        self.assertEqual(record["body"], revised.encode())
        self.assertEqual(record["digest"], sha256(revised.encode()).hexdigest())
        self.records.transition(key, "revise", 2, "A later revision.")
        self.assertEqual(self.records.reopen(key, 2)["body"], revised.encode())
        with self.assertRaises(Conflict):
            self.records.transition(key, "save", 3)

    def test_recovery_and_retry_link(self):
        key = self.records.start(self.product, SAMPLE)
        recovered = Records(self.database)
        self.assertEqual(recovered.read(key)["state"], "interrupted")
        retry = self.workflow.retry(key)
        self.workflow.pool.submit(lambda: None).result(2)
        data = self.records.read(retry)
        self.assertEqual(data["events"][0]["details"]["retry_of"], key)
        self.assertEqual(data["original"], SAMPLE)

    def test_cancel_does_not_accept_late_output(self):
        entered = Event()

        class Blocked:
            capabilities = {"structured-json"}

            def generate(self, request, cancel):
                entered.set()
                if not cancel.wait(2):
                    raise Unavailable("Fixture was not cancelled")
                return observation_fixture(SAMPLE).generate(request)

        self.workflow.provider_factory = lambda _: Blocked()
        key = self.workflow.submit(SAMPLE)
        self.assertTrue(entered.wait(2))
        self.workflow.cancel(key)
        self.workflow.pool.submit(lambda: None).result(2)
        data = self.records.read(key)
        self.assertEqual(data["state"], "cancelled")
        self.assertEqual(data["revisions"], [])
        self.assertEqual(data["original"], SAMPLE)

    def test_failure_preserves_input(self):
        self.workflow.provider_factory = lambda _: FixtureProvider({"response": "not JSON"})
        key = self.workflow.submit(SAMPLE)
        self.workflow.pool.submit(lambda: None).result(2)
        data = self.records.read(key)
        self.assertEqual(data["state"], "failed")
        self.assertEqual(data["original"], SAMPLE)
        self.assertIn("valid JSON", data["events"][-1]["details"]["reason"])

    def test_different_product_schema_uses_same_workflow(self):
        config = json.loads(PRODUCT.read_text())
        config.update(id="stock-count", filename="stock-count.md", version=2, fields={"count_label": "string"})
        path = self.database.parent / "second.json"
        path.write_text(json.dumps(config))
        other = Product(path)
        workflow = Workflow(self.records, other, lambda _: FixtureProvider({"response": '{"count_label":"Two bins"}'}))
        self.addCleanup(workflow.pool.shutdown)
        key = workflow.submit("Record the bin count.")
        workflow.pool.submit(lambda: None).result(2)
        job = self.records.read(key)
        self.assertEqual((job["product"], job["product_version"]), ("stock-count", 2))
        self.assertIn("Two bins", job["revisions"][0]["body"])


if __name__ == "__main__":
    unittest.main()
