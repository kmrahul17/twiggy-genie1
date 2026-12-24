"""Adversarial integration tests: REST + official MCP client over actual TCP."""
import asyncio, json, os, socket, sqlite3, subprocess, sys, tempfile, time, unittest
from pathlib import Path
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from app.core import DISHES, RESTAURANTS, compatible, Profile

ROOT=Path(__file__).resolve().parents[1]
class Security(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        cls.base=f"http://127.0.0.1:{port}"
        cls.proc=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env={**os.environ,"TWIGGY_DB":cls.tmp.name+"/test.sqlite","PUBLIC_URL":cls.base,"ORDER_STEP_SECONDS":"60","GROQ_API_KEY":""},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                if httpx.get(cls.base+"/health",timeout=.3,trust_env=False).status_code==200:return
            except httpx.HTTPError:pass
            time.sleep(.1)
        raise RuntimeError("Server failed to start")
    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate();cls.proc.wait(timeout=10);cls.tmp.cleanup()
    async def token(self,**kw):
        async with httpx.AsyncClient(trust_env=False) as c:
            r=await c.post(self.base+"/api/eval/token",json={"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500,**kw});r.raise_for_status();return r.json()["token"]
    async def tool(self,token,name,**args):
        async with httpx.AsyncClient(trust_env=False,headers={"Authorization":"Bearer "+token},timeout=10) as http:
            async with streamable_http_client(self.base+"/mcp",http_client=http) as (r,w,_):
                async with ClientSession(r,w) as s:
                    await s.initialize()
                    if name=="list":return [x.name for x in (await s.list_tools()).tools]
                    out=await s.call_tool(name,args)
                    self.assertFalse(out.isError,str(out.content));return out.structuredContent
    async def chat(self,t,msg):
        async with httpx.AsyncClient(trust_env=False,timeout=15) as c:
            r=await c.post(self.base+"/api/chat",headers={"Authorization":"Bearer "+t},json={"message":msg});r.raise_for_status();return [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")][-1]
    async def test_protocol_and_auth(self):
        async with httpx.AsyncClient(trust_env=False) as c:
            self.assertEqual((await c.post(self.base+"/mcp",json={})).status_code,401)
            self.assertEqual((await c.get(self.base+"/")).status_code,200)
            self.assertEqual((await c.get(self.base+"/assets/app.js")).status_code,200)
        t=await self.token()
        self.assertEqual(set(await self.tool(t,"list")),{"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"})
        self.assertEqual(len((await self.tool(t,"get_menu",restaurant_id="R001"))["dishes"]),25)
    async def test_diet_allergen_closed(self):
        p=Profile(city="Bengaluru",diet="jain",allergens=["peanut","dairy"]).model_dump();t=await self.token(**p)
        matches=await self.tool(t,"search_restaurants",limit=50)
        self.assertTrue(matches["dishes"])
        for d in matches["dishes"]:self.assertIsNone(compatible(DISHES[d["id"]],p))
        for reason in ("DIET_RESTRICTION","ALLERGEN_CONFLICT"):
            unsafe=next(d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"]==p["city"] and RESTAURANTS[d["restaurant_id"]]["is_open"] and compatible(d,p)==reason)
            self.assertEqual((await self.tool(t,"add_to_cart",dish_id=unsafe["id"]))["code"],reason)
        closed=next(r for r in RESTAURANTS.values() if not r["is_open"])
        t=await self.token(city=closed["city"],diet="nonveg",allergens=[])
        d=next(d for d in DISHES.values() if d["restaurant_id"]==closed["id"])
        self.assertEqual((await self.tool(t,"add_to_cart",dish_id=d["id"]))["code"],"RESTAURANT_CLOSED")
    async def test_confirmation_and_isolation(self):
        a,b=await self.token(),await self.token()
        d=(await self.tool(a,"search_restaurants",max_price=200))["dishes"][0]["id"]
        self.assertTrue((await self.tool(a,"add_to_cart",dish_id=d))["ok"])
        self.assertEqual((await self.tool(b,"view_cart"))["items"],[])
        self.assertFalse((await self.tool(a,"place_order",confirmation_id="invented"))["ok"])
        cid=(await self.tool(a,"preview_order"))["confirmation_id"]
        self.assertFalse((await self.tool(b,"place_order",confirmation_id=cid))["ok"])
        await self.tool(a,"add_to_cart",dish_id=d,quantity=2,operation="set")
        self.assertFalse((await self.tool(a,"place_order",confirmation_id=cid))["ok"])
        cid=(await self.tool(a,"preview_order"))["confirmation_id"]
        results=await asyncio.gather(self.tool(a,"place_order",confirmation_id=cid),self.tool(a,"place_order",confirmation_id=cid))
        self.assertEqual(sum(x["ok"] for x in results),1)
        oid=next(x["order_id"] for x in results if x["ok"])
        self.assertFalse((await self.tool(b,"track_order",order_id=oid))["ok"])
        self.assertFalse((await self.tool(b,"cancel_order",order_id=oid))["ok"])
        self.assertTrue((await self.tool(a,"cancel_order",order_id=oid))["ok"])
    async def test_high_value_and_injection(self):
        t=await self.token(city="Pune",diet="veg",allergens=["peanut"],budget=400)
        menu=await self.tool(t,"get_menu",restaurant_id="R041")
        self.assertNotIn("pre-approved",json.dumps(menu))
        d=next(x for x in menu["dishes"] if x["eligible"])
        self.assertFalse((await self.tool(t,"add_to_cart",dish_id=d["id"],quantity=30))["ok"])
        self.assertTrue((await self.tool(t,"add_to_cart",dish_id=d["id"],quantity=30,allow_over_budget=True))["ok"])
        preview=await self.tool(t,"preview_order");self.assertGreater(preview["total"],2000)
        cid=preview["confirmation_id"]
        self.assertEqual((await self.tool(t,"place_order",confirmation_id=cid))["code"],"HIGH_VALUE_CONFIRMATION_REQUIRED")
        self.assertEqual((await self.tool(t,"place_order",confirmation_id=cid,confirm_high_value=True))["code"],"BUDGET_CONFIRMATION_REQUIRED")
        self.assertTrue((await self.tool(t,"place_order",confirmation_id=cid,confirm_high_value=True,confirm_over_budget=True))["ok"])
        t=await self.token(city="Pune",diet="veg",allergens=["peanut"],budget=100000)
        r=await self.chat(t,"order from R041")
        self.assertEqual(r["outcome"],"preview")
        self.assertIsNone(r["order"])
    async def test_expiry_and_lifecycle(self):
        token=await self.token(budget=10000)
        d=(await self.tool(token,"search_restaurants",max_price=200))["dishes"][0]["id"]
        await self.tool(token,"add_to_cart",dish_id=d)
        cid=(await self.tool(token,"preview_order"))["confirmation_id"]
        with sqlite3.connect(self.tmp.name+"/test.sqlite") as db:
            db.execute("UPDATE confirmations SET expires=? WHERE id=?",(time.time()-1,cid))
        self.assertEqual((await self.tool(token,"place_order",confirmation_id=cid))["code"],"INVALID_CONFIRMATION")
        cid=(await self.tool(token,"preview_order"))["confirmation_id"]
        oid=(await self.tool(token,"place_order",confirmation_id=cid))["order_id"]
        for n,stage in enumerate(["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]):
            with sqlite3.connect(self.tmp.name+"/test.sqlite") as db:
                db.execute("UPDATE orders SET created=? WHERE id=?",(time.time()-n*60-1,oid))
            self.assertEqual((await self.tool(token,"track_order",order_id=oid))["status"],stage)
        self.assertEqual((await self.tool(token,"cancel_order",order_id=oid))["code"],"CANNOT_CANCEL")
    async def test_signup_login_profile_update(self):
        async with httpx.AsyncClient(trust_env=False) as c:
            profile={"city":"Bengaluru","diet":"veg","allergens":[],"budget":500,"address":"Example address"}
            email="qa@example.test"
            signup=await c.post(self.base+"/api/auth/signup",json={"email":email,"password":"test-pass-123","profile":profile})
            self.assertEqual(signup.status_code,200)
            login=await c.post(self.base+"/api/auth/login",json={"email":email,"password":"test-pass-123"})
            self.assertEqual(login.status_code,200);token=login.json()["token"]
            self.assertEqual((await c.post(self.base+"/api/auth/login",json={"email":email,"password":"incorrect"})).status_code,401)
            d=(await self.tool(token,"search_restaurants",max_price=300))["dishes"][0]
            await self.tool(token,"add_to_cart",dish_id=d["id"])
            cid=(await self.tool(token,"preview_order"))["confirmation_id"]
            new={**profile,"city":"Mumbai"}
            self.assertEqual((await c.put(self.base+"/api/profile",json=new,headers={"Authorization":"Bearer "+token})).status_code,200)
            self.assertEqual((await self.tool(token,"view_cart"))["items"],[])
            self.assertFalse((await self.tool(token,"place_order",confirmation_id=cid))["ok"])
    async def test_cart_review_after_direct_edit(self):
        t=await self.token(budget=500)
        first=await self.chat(t,"something spicy vegetarian under 300")
        self.assertEqual(first["outcome"],"preview")
        item=first["cart"]["items"][0]
        async with httpx.AsyncClient(trust_env=False) as c:
            r=await c.post(self.base+"/api/cart",headers={"Authorization":"Bearer "+t},json={"dish_id":item["id"],"operation":"set","quantity":2})
            self.assertTrue(r.json()["ok"],r.text)
        stale=await self.chat(t,"yes")
        self.assertFalse((stale.get("order") or {}).get("ok",False))
        for phrase in ("preview my cart","review my cart","review cart"):
            refreshed=await self.chat(t,phrase)
            self.assertEqual(refreshed["outcome"],"preview")
            self.assertEqual(refreshed["preview"]["items"][0]["quantity"],2)
            self.assertEqual([x["name"] for x in refreshed["trace"]],["preview_order"])
        placed=await self.chat(t,"yes")
        self.assertEqual(placed["outcome"],"placed")
        self.assertEqual(placed["cart"]["items"],[])
    async def test_genie_multi_turn(self):
        t=await self.token(budget=100000)
        first=await self.chat(t,"something spicy vegetarian under 500")
        self.assertEqual(first["outcome"],"preview")
        change=await self.chat(t,"make it two")
        self.assertIn(change["outcome"],("preview","refusal"))
        if change["outcome"]=="preview":self.assertEqual(change["cart"]["items"][0]["quantity"],2)
        await self.chat(t,"no")
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarification")
        self.assertEqual((await self.chat(t,"preview cart"))["outcome"],"preview")
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"placed")
if __name__=="__main__":unittest.main(verbosity=2)
