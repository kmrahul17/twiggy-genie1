"""Safety Lab API checks, including production-cart isolation."""
import unittest
from fastapi.testclient import TestClient
from app.main import app
from app.core import Store
from unittest.mock import patch
from app.safety_lab import SCENARIOS

class SafetyLab(unittest.TestCase):
    def setUp(self):
        self.store=Store(":memory:")
        self.patcher=patch("app.main.store",self.store)
        self.patcher.start()
        self.addCleanup(self.store.db.close)
        self.addCleanup(self.patcher.stop)
    def test_dashboard_and_recorded_reports(self):
        # REST routes require no MCP session manager; actual transport is tested separately.
        client=TestClient(app)
        self.assertEqual(client.get("/lab").status_code,200)
        for path in ("lab.js","lab.css"):
            self.assertEqual(client.get("/assets/"+path).status_code,200)
        meta=client.get("/api/lab").json()
        self.assertEqual({s["id"] for s in meta["scenarios"]},set(SCENARIOS))
        self.assertEqual(meta["reports"]["strict"]["cases"],40)
        self.assertEqual(meta["reports"]["recovery"]["cases"],6)
        self.assertIn("Recorded",meta["scope"])
    def test_live_tests_and_isolation(self):
        client=TestClient(app)
        token=client.post("/api/eval/token",json={"city":"Bengaluru","diet":"veg","budget":1000}).json()["token"]
        headers={"Authorization":"Bearer "+token}
        dish=client.get("/api/restaurants",headers=headers,params={"max_price":200}).json()["dishes"][0]["id"]
        before=client.post("/api/cart",headers=headers,json={"dish_id":dish}).json()
        self.assertTrue(before["ok"])
        data=client.post("/api/lab/run",json={"scenario":"all"}).json()
        self.assertEqual(data["passed"],len(SCENARIOS),data)
        self.assertEqual(data["total"],len(SCENARIOS))
        self.assertTrue(all(x["trace"] and x["checks"] for x in data["results"]))
        self.assertEqual(client.get("/api/cart",headers=headers).json(),before)
        self.assertEqual(client.get("/api/orders",headers=headers).json(),[])
        one=client.post("/api/lab/run",json={"scenario":"allergen"}).json()
        self.assertEqual(one["passed"],1)
        self.assertEqual(one["total"],1)
        self.assertEqual(client.post("/api/lab/run",json={"scenario":"unknown"}).status_code,422)
