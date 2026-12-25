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
        expanded=meta["reports"]["unseen"]
        baseline=meta["reports"]["unseen_baseline"]
        self.assertEqual(expanded["cases"],15)
        self.assertEqual(len(expanded["results"]),expanded["cases"])
        self.assertTrue({r["name"] for r in baseline["results"]}<={r["name"] for r in expanded["results"]})
        self.assertEqual(meta["reports"]["unseen_baseline"]["cases"],10)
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


class SemanticEnrichment(unittest.TestCase):
    def test_model_cannot_invent_catalog_constraints(self):
        from app.agent import fallback_plan, merge_semantic
        message="Show me a mild Jain meal without gluten for less than Rs 500"
        plan=fallback_plan(message,{})
        merge_semantic(plan,{"query":"Jain meal","cuisine":"Jain","max_total":10000,"max_eta_minutes":-1,"min_spice":True},message)
        self.assertEqual(plan["query"],"")
        self.assertIsNone(plan["cuisine"])
        self.assertEqual(plan["max_total"],500)
        self.assertEqual(plan["diet"],"jain")
        self.assertEqual(plan["exclude_allergens"],["gluten"])
        self.assertIsNone(plan["max_eta_minutes"])
        self.assertIsNone(plan["min_spice"])
        self.assertEqual(plan["max_spice"],2)

    def test_new_constraint_parser_regressions(self):
        from app.agent import fallback_plan, merge_semantic
        cases={
          "food within 30 minutes":("search",None,30),
          "food within 30 minutes under 300":("search",300,30),
          "food under 300 within an hour":("search",300,None),
          "I have a sesame allergy":("unsupported_allergy",None,None),
          "order dosa no sesame":("unsupported_allergy",None,None),
          "order dosa no dairy and sesame":("unsupported_allergy",None,None),
          "order dosa no dairy, I am vegetarian":("search",None,None),
          "order 2.5 dosas":("invalid_quantity",None,None),
          "food within 0.5 hours":("invalid_limit",None,None),
        }
        for msg,want in cases.items():
            with self.subTest(msg=msg):
                plan=fallback_plan(msg,{})
                self.assertEqual((plan["action"],plan["max_total"],plan["max_eta_minutes"]),want)
        self.assertEqual(fallback_plan("order dosa without cashews",{})["exclude_allergens"],["tree_nut"])
        plan=fallback_plan("food within 30 minutes",{})
        merge_semantic(plan,{"max_total":30},"food within 30 minutes")
        self.assertIsNone(plan["max_total"])
