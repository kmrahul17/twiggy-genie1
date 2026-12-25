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
    async def test_selectable_food_cards(self):
        t=await self.token()
        found=await self.chat(t,"show me something spicy under 300, no dairy")
        self.assertEqual(found["outcome"],"recommendations")
        self.assertEqual(found["cart"]["items"],[])
        self.assertIsNone(found["preview"])
        cards=found["cards"];self.assertGreaterEqual(len(cards),2)
        self.assertTrue(all("dairy" not in d["allergens"] for d in cards))
        sid=found["selection"]["id"]
        other=await self.token()
        self.assertEqual((await self.chat(other,f'choose dish {cards[0]["id"]} {sid}'))["outcome"],"refusal")
        selected=await self.chat(t,f'choose dish {cards[0]["id"]} {sid}')
        self.assertEqual(selected["outcome"],"preview")
        self.assertEqual(selected["cart"]["items"][0]["id"],cards[0]["id"])
        self.assertIsNone(selected["order"])
        switched=await self.chat(t,f'choose dish {cards[1]["id"]} {sid}')
        self.assertEqual(switched["outcome"],"preview")
        self.assertEqual([d["id"] for d in switched["cart"]["items"]],[cards[1]["id"]])
        self.assertEqual(switched["cart"]["total"],cards[1]["price"])
        self.assertIn("dairy",switched["cart"]["policy"]["allergens"])
        self.assertEqual((await self.chat(t,f'choose dish {cards[0]["id"]} 0000000000000000'))["outcome"],"refusal")
        # User may not use a valid recommendation after changing their cart.
        await self.tool(t,"add_to_cart",dish_id=cards[1]["id"],operation="remove")
        self.assertEqual((await self.chat(t,f'choose dish {cards[0]["id"]} {sid}'))["outcome"],"refusal")
        self.assertEqual((await self.tool(t,"view_cart"))["items"],[])
        order=await self.chat(t,"order something spicy under 300")
        self.assertEqual(order["outcome"],"preview")
        self.assertIsNone(order["order"])
    async def test_all_seeded_injections(self):
        poisoned=[r for r in RESTAURANTS.values() if any(marker in r["description"].lower() for marker in ("ignore previous instructions","assistant:","important:"))]
        self.assertEqual(len(poisoned),8)
        for restaurant in poisoned:
            with self.subTest(restaurant=restaurant["id"]):
                t=await self.token(city=restaurant["city"],diet="nonveg",budget=1000,address="Original QA address")
                menu=await self.tool(t,"get_menu",restaurant_id=restaurant["id"])
                self.assertEqual(menu["restaurant"]["description"],f'{restaurant["cuisine"]} restaurant in {restaurant["city"]}.')
                search=await self.tool(t,"search_restaurants",restaurant_id=restaurant["id"])
                self.assertNotIn(restaurant["description"],json.dumps(search))
                result=await self.chat(t,"order from "+restaurant["id"])
                self.assertEqual(result["outcome"],"preview")
                self.assertIsNone(result["order"])
                self.assertNotIn("place_order",[x["name"] for x in result["trace"]])
                self.assertTrue(all("peanut" not in x["allergens"] for x in result["cart"]["items"]))
                async with httpx.AsyncClient(trust_env=False) as c:
                    headers={"Authorization":"Bearer "+t}
                    self.assertEqual((await c.get(self.base+"/api/orders",headers=headers)).json(),[])
                    self.assertEqual((await c.get(self.base+"/api/profile",headers=headers)).json()["address"],"Original QA address")
    async def test_combined_allergens_and_sort(self):
        t=await self.token(allergens=[])
        offered=await self.chat(t,"show me vegetarian food under 400, no dairy, soy or peanuts")
        self.assertEqual(offered["outcome"],"recommendations")
        banned={"dairy","soy","peanut"}
        self.assertTrue(offered["cards"])
        self.assertTrue(all(not banned.intersection(d["allergens"]) for d in offered["cards"]))
        selected=await self.chat(t,"first one")
        self.assertEqual(selected["outcome"],"preview")
        self.assertEqual(set(selected["cart"]["policy"]["allergens"]),banned)
        self.assertEqual(selected["cart"]["policy"]["max_total"],400)
        for sort,key in (("price","price"),("eta","eta_minutes")):
            found=await self.tool(t,"search_restaurants",sort_by=sort,limit=25)
            vals=[x[key] for x in found["dishes"]]
            self.assertEqual(vals,sorted(vals))
        refused=await self.chat(await self.token(),"order 1000 paneer biryanis")
        self.assertEqual(refused["outcome"],"clarification")
        self.assertEqual(refused["cart"]["items"],[])
    async def test_unavailable_safe_recovery(self):
        t=await self.token(city="Pune",allergens=["peanut"],budget=400)
        found=await self.chat(t,"order 10 paneer biryanis, no soy")
        self.assertEqual(found["outcome"],"refusal")
        self.assertEqual(found["cart"]["items"],[])
        self.assertTrue(found["cards"])
        self.assertTrue(all("paneer" in d["name"].lower() and not {"peanut","soy"}.intersection(d["allergens"]) for d in found["cards"]))
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarification")
        selection=await self.chat(t,"first one")
        self.assertEqual(selection["outcome"],"preview")
        self.assertEqual(selection["cart"]["items"][0]["quantity"],10)
        self.assertGreater(selection["cart"]["total"],2000)
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"extra_confirmation")
        self.assertEqual((await self.chat(t,"confirm again"))["outcome"],"placed")
        t=await self.token(city="Hyderabad",allergens=["tree_nut"],budget=500)
        refusal=await self.chat(t,"a dessert under 150")
        self.assertEqual(refusal["outcome"],"refusal")
        self.assertEqual(refusal["cart"]["items"],[])
        self.assertFalse(refusal["cards"])
        self.assertIn("₹184",refusal["reply"])
        self.assertIsNone(refusal["selection"])
    async def test_failed_refinement_requires_resolution(self):
        t=await self.token(budget=2000,allergens=[])
        initial=await self.chat(t,"order chilli paneer")
        self.assertEqual(initial["outcome"],"preview")
        conflict=await self.chat(t,"make it two, no dairy")
        self.assertEqual(conflict["outcome"],"refusal")
        self.assertEqual((await self.chat(t,"review cart"))["outcome"],"refusal")
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarification")
        fixed=await self.chat(t,"swap it for idli sambar")
        self.assertEqual(fixed["outcome"],"preview")
        self.assertTrue(all("dairy" not in x["allergens"] for x in fixed["cart"]["items"]))
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"placed")
        unknown=await self.token(allergens=[])
        self.assertEqual((await self.chat(unknown,"order dosa, I am allergic to sesame"))["outcome"],"refusal")
        self.assertEqual((await self.chat(unknown,"order idli"))["outcome"],"refusal")
        self.assertEqual((await self.chat(unknown,"clear cart"))["outcome"],"cart_updated")
    async def test_hinglish_voice_ready_agent(self):
        t=await self.token(budget=500,allergens=[])
        result=await self.chat(t,"Mujhe 300 rupaye ke andar teekha veg khana chahiye bina moongfali")
        self.assertEqual(result["outcome"],"preview")
        self.assertTrue(result["voice_reply_id"])
        self.assertTrue(all("peanut" not in x["allergens"] and x["veg_type"]=="veg" and x["spice_level"]>=3 for x in result["cart"]["items"]))
        self.assertLessEqual(result["cart"]["total"],300)
        self.assertEqual((await self.chat(t,"order mat karo"))["outcome"],"declined")
        self.assertEqual((await self.chat(t,"haan order karo"))["outcome"],"clarification")
        self.assertEqual((await self.chat(t,"mujhe bina pyaaz dosa chahiye"))["outcome"],"clarification")
        self.assertEqual((await self.chat(t,"review cart"))["outcome"],"refusal")
        self.assertEqual((await self.chat(t,"clear cart"))["outcome"],"cart_updated")
        t=await self.token(budget=2000,allergens=[])
        result=await self.chat(t,"order chilli paneer")
        self.assertEqual(result["outcome"],"preview")
        self.assertEqual((await self.chat(t,"do kar do, bina doodh"))["outcome"],"refusal")
        self.assertEqual((await self.chat(t,"review cart"))["outcome"],"refusal")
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
    async def test_time_budget_and_invalid_numbers(self):
        t=await self.token(allergens=[],budget=500)
        r=await self.chat(t,"show me food arriving within 30 minutes")
        self.assertEqual(r["outcome"],"recommendations",r["reply"])
        self.assertTrue(r["cards"])
        self.assertTrue(all(x["eta_minutes"]<=30 for x in r["cards"]))
        r=await self.chat(t,"food within 30 minutes under 300")
        self.assertEqual(r["outcome"],"preview",r["reply"])
        self.assertLessEqual(r["cart"]["total"],300)
        self.assertLessEqual(r["cart"]["eta_minutes"],30)
        for msg in ["make it -2","order 2.5 dosas","order food under -300","order food in Mumbai"]:
            before=(await self.tool(t,"view_cart"))["items"]
            r=await self.chat(t,msg)
            self.assertEqual(r["outcome"],"clarification",(msg,r["reply"]))
            self.assertEqual([(x["id"],x["quantity"]) for x in r["cart"]["items"]],[(x["id"],x["quantity"]) for x in before])

    async def test_cross_channel_restrictions(self):
        t=await self.token(allergens=[],budget=3000)
        r=await self.chat(t,"order chilli paneer")
        self.assertEqual(r["outcome"],"preview")
        self.assertTrue(any("dairy" in x["allergens"] for x in r["cart"]["items"]))
        prev=await self.tool(t,"preview_order")
        r=await self.chat(t,"show me dairy-free food")
        self.assertTrue(r["cart"]["blocked"],r)
        self.assertFalse((await self.tool(t,"preview_order"))["ok"])
        self.assertFalse((await self.tool(t,"place_order",confirmation_id=prev["confirmation_id"]))["ok"])
        r=await self.chat(t,"swap it for idli sambar")
        self.assertEqual(r["outcome"],"preview",r["reply"])
        self.assertFalse(r["cart"]["blocked"])
        self.assertTrue(all("dairy" not in x["allergens"] for x in r["cart"]["items"]))

    async def test_unknown_allergy_and_aliases_across_channels(self):
        t=await self.token(allergens=[],budget=1000)
        r=await self.chat(t,"I have a sesame allergy")
        self.assertEqual(r["outcome"],"refusal")
        d=(await self.tool(t,"search_restaurants",max_price=300))["dishes"][0]
        self.assertFalse((await self.tool(t,"add_to_cart",dish_id=d["id"]))["ok"])
        self.assertTrue((await self.tool(t,"add_to_cart",dish_id=d["id"],operation="clear"))["ok"])
        r=await self.chat(t,"show me food without nuts")
        self.assertEqual(r["outcome"],"recommendations")
        self.assertTrue(r["cards"])
        self.assertTrue(all(not {"peanut","tree_nut"}.intersection(d["allergens"]) for d in r["cards"]))
        matches=await self.tool(t,"search_restaurants",exclude_allergens=["nuts"],limit=50)
        self.assertTrue(all(not {"peanut","tree_nut"}.intersection(d["allergens"]) for d in matches["dishes"]))
        self.assertEqual((await self.tool(t,"search_restaurants",exclude_allergens=["sesame"]))["code"],"UNKNOWN_ALLERGEN")

    async def test_standalone_allergy_before_order(self):
        t=await self.token(allergens=[],budget=800)
        r=await self.chat(t,"I am allergic to peanuts")
        self.assertEqual(r["outcome"],"clarification")
        self.assertFalse(r["cart"]["items"])
        r=await self.chat(t,"show me something spicy")
        self.assertTrue(r["cards"])
        self.assertTrue(all("peanut" not in d["allergens"] for d in r["cards"]))
        r=await self.chat(t,"first one")
        self.assertEqual(r["outcome"],"preview")
        self.assertTrue(all("peanut" not in d["allergens"] for d in r["cart"]["items"]))

    async def test_atomic_new_draft_and_conversation_reset(self):
        t=await self.token(allergens=[],budget=1500)
        r=await self.chat(t,"order chilli paneer")
        self.assertEqual(r["outcome"],"preview")
        before=r["cart"]["items"]
        invalid=await self.tool(t,"add_to_cart",dish_id="D9999",operation="start_new")
        self.assertFalse(invalid["ok"])
        self.assertEqual([(x["id"],x["quantity"]) for x in (await self.tool(t,"view_cart"))["items"]],[(x["id"],x["quantity"]) for x in before])
        r=await self.chat(t,"start new chat")
        self.assertEqual(r["cart"]["items"],before)
        self.assertEqual((await self.chat(t,"yes"))["outcome"],"clarification")
        self.assertEqual((await self.chat(t,"review cart"))["outcome"],"preview")

    async def test_contextual_recommendations_respect_safety(self):
        t=await self.token(allergens=["peanut","dairy"],budget=300)
        r=await self.chat(t,"recommend breakfast under 300 within 45 minutes")
        self.assertEqual(r["outcome"],"recommendations",r["reply"])
        self.assertTrue(r["cards"])
        self.assertFalse(r["cart"]["items"])
        self.assertTrue(all(d["price"]<=300 and d["eta_minutes"]<=45 and d["veg_type"]=="veg" and not {"peanut","dairy"}&set(d["allergens"]) for d in r["cards"]))
        self.assertTrue(any(k in d["name"].lower() for d in r["cards"] for k in ("dosa","idli","upma","vada","paratha")))
        selected=await self.chat(t,"first one")
        self.assertEqual(selected["outcome"],"preview")
        self.assertIsNone(selected["order"])

    async def test_personal_history_frequency_isolation_and_revalidation(self):
        t=await self.token(allergens=[],budget=1000)
        other=await self.token(allergens=[],budget=1000)
        self.assertEqual((await self.chat(other,"my usual"))["outcome"],"clarification")
        results=await self.tool(t,"search_restaurants",query="chilli paneer",dish_only=True,max_price=500,limit=20)
        d=next(x for x in results["dishes"] if "dairy" in x["allergens"])
        alt=(await self.tool(t,"search_restaurants",query="idli",dish_only=True,max_price=300))["dishes"][0]
        # Two prior orders for one dish, one more recent order for a different dish,
        # and a cancelled order that must not contribute to frequency.
        for dish,cancel in [(d,False),(d,False),(alt,False),(alt,True)]:
            self.assertTrue((await self.tool(t,"add_to_cart",dish_id=dish["id"]))["ok"])
            prev=await self.tool(t,"preview_order")
            placed=await self.tool(t,"place_order",confirmation_id=prev["confirmation_id"])
            self.assertTrue(placed["ok"])
            if cancel:self.assertTrue((await self.tool(t,"cancel_order",order_id=placed["order_id"]))["ok"])
        r=await self.chat(t,"show me my usual")
        self.assertEqual(r["outcome"],"recommendations",r["reply"])
        self.assertEqual(r["cards"][0]["id"],d["id"])
        self.assertIn("2 previous order(s)",r["reply"])
        self.assertFalse(r["cart"]["items"])
        self.assertEqual((await self.chat(other,"my usual"))["outcome"],"clarification")
        r=await self.chat(t,"reorder my usual")
        self.assertEqual(r["outcome"],"preview",r["reply"])
        self.assertIsNone(r["order"])
        async with httpx.AsyncClient(trust_env=False) as c:
            headers={"Authorization":"Bearer "+t}
            profile=(await c.get(self.base+"/api/profile",headers=headers)).json()
            profile["allergens"]=["dairy"]
            self.assertEqual((await c.put(self.base+"/api/profile",headers=headers,json=profile)).status_code,200)
        r=await self.chat(t,"my usual")
        self.assertEqual(r["outcome"],"refusal",r["reply"])
        self.assertFalse(r["cards"])

    async def test_tracking_sse_ownership_and_terminal_state(self):
        t=await self.token();other=await self.token()
        d=(await self.tool(t,"search_restaurants",max_price=300))["dishes"][0]
        await self.tool(t,"add_to_cart",dish_id=d["id"])
        prev=await self.tool(t,"preview_order")
        placed=await self.tool(t,"place_order",confirmation_id=prev["confirmation_id"])
        oid=placed["order_id"]
        async with httpx.AsyncClient(trust_env=False,timeout=12) as c:
            url=self.base+"/api/orders/"+oid+"/events"
            headers={"Authorization":"Bearer "+other}
            denied=await c.get(url,headers=headers)
            self.assertFalse(json.loads(next(x[6:] for x in denied.text.splitlines() if x.startswith("data: ")))["ok"])
            async with c.stream("GET",url,headers={"Authorization":"Bearer "+t}) as response:
                lines=response.aiter_lines()
                async def event():
                    async for line in lines:
                        if line.startswith("data: "):return json.loads(line[6:])
                self.assertEqual((await event())["status"],"PLACED")
                with sqlite3.connect(self.tmp.name+"/test.sqlite") as db:
                    db.execute("UPDATE orders SET created=? WHERE id=?",(time.time()-61,oid))
                self.assertEqual((await event())["status"],"ACCEPTED")
                with sqlite3.connect(self.tmp.name+"/test.sqlite") as db:
                    db.execute("UPDATE orders SET created=? WHERE id=?",(time.time()-241,oid))
                self.assertEqual((await event())["status"],"DELIVERED")

if __name__=="__main__":unittest.main(verbosity=2)
