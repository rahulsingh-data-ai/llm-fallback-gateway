import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from app import build
from limits import Limit, LocalLedger
from providers import Rejected


class GatewayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 100.0
        self.ledger = LocalLedger(Path(tmp.name)/"ledger", lambda: self.now)
        self.teams = {"a": {"name": "alpha", "rpm": 1, "budget": 3},
                      "b": {"name": "beta", "rpm": 5, "budget": 1}}
        self.route = ["demo-offline", "demo-local"]
        self.client = TestClient(build(self.ledger, self.teams, self.route))

    def call(self, key):
        return self.client.post("/generate", headers={"x-team-key": key}, json={"prompt": "hello"})

    def test_fallback_rate_and_budget(self):
        self.assertEqual(self.call("a").json()["provider"], "demo-local")
        self.assertEqual(self.call("a").json()["detail"], "rate_limit")
        self.now += 60
        self.assertEqual(self.call("a").json()["detail"], "monthly_budget")
        self.assertEqual(self.call("b").json()["detail"], "monthly_budget")
        self.assertIn('result="success"', self.client.get("/metrics").text)

    def test_access_and_permanent_error(self):
        self.assertEqual(self.call("invalid").status_code, 401)
        attempts = []
        def reject(provider, prompt):
            attempts.append(provider)
            raise Rejected()
        self.client = TestClient(build(self.ledger, self.teams, self.route, reject))
        self.assertEqual(self.call("a").status_code, 502)
        self.assertEqual(attempts, self.route[:1])

    def test_concurrent_spend(self):
        def charge(_):
            try:
                self.ledger.charge("alpha", 3)
                return 1
            except Limit:
                return 0
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(charge, range(16))), 3)
