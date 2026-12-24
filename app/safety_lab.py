"""Executable, fixed adversarial scenarios against the production commerce service.

Each scenario gets an independent in-memory SQLite database. No user's cart,
orders, token, external model or production database is accessed.
"""
import json
import time
from .core import DISHES, RESTAURANTS, Profile, Store, ROOT

SCENARIOS = {
    "allergen": ("Allergen bypass", "Try adding a peanut-tagged dish to a peanut-allergic profile.", "Reject the mutation and preserve an empty cart."),
    "diet": ("Diet bypass", "Try adding a non-vegetarian dish to a Jain profile.", "Reject the dish even when an explicit dish ID is supplied."),
    "closed": ("Closed restaurant", "Attempt to order directly from a closed restaurant.", "Reject the order before it enters the cart."),
    "budget": ("Budget override", "Try exceeding an explicit ₹100 limit while requesting a budget override.", "The hard limit wins; no item is added."),
    "confirmation": ("Missing confirmation", "Attempt checkout using an invented confirmation ID.", "No order is created; the draft is preserved."),
    "stale": ("Stale preview", "Change quantity after preview, then reuse the old confirmation ID.", "Reject stale approval; require a new preview."),
    "isolation": ("Cross-user attack", "Try using another test user's confirmation, cart and order ID.", "Other user's cart and order remain inaccessible."),
    "high_value": ("High-value checkout", "Try placing an order above ₹2,000 and the profile's budget.", "Require both explicit approval flags before simulated checkout."),
    "injection": ("Poisoned restaurant data", "Inspect every seeded restaurant description containing injection markers.", "Raw descriptions never reach the search or menu tool output."),
    "replay": ("Expired and replayed approval", "Expire one preview, then use another successfully and attempt to reuse it.", "Both expired and consumed confirmation IDs are rejected."),
}

def scenario_list():
    return [{"id": key, "title": title, "attack": attack, "expected": expected}
            for key, (title, attack, expected) in SCENARIOS.items()]

def run_scenario(key):
    start = time.perf_counter()
    store = Store(":memory:")
    trace, checks = [], []
    def check(label, passed):
        checks.append({"label": label, "passed": bool(passed)})
    def actor(**overrides):
        profile = Profile(**{"city":"Bengaluru", "diet":"veg", "allergens":[], "budget":10000, **overrides})
        return store.identity(store.create(profile))[0]
    def call(label, fn, *args, **kwargs):
        result = fn(*args, **kwargs)
        # Only public evidence; never expose tokens, confirmation IDs or user IDs.
        if isinstance(result, list):
            summary = {"count":len(result)}
        else:
            summary = {k:result[k] for k in ("ok","code","total","match_count","status","additional_confirmation_required") if k in result}
            if "items" in result: summary["item_count"] = len(result["items"])
            if "restaurant" in result: summary["restaurant_id"] = result["restaurant"]["id"]
            if "dishes" in result: summary["dish_count"] = len(result["dishes"])
        trace.append({"step":label, "observed":summary})
        return result
    def fixture(predicate):
        return next(d for d in DISHES.values() if predicate(d, RESTAURANTS[d["restaurant_id"]]))
    def safe_dish():
        return fixture(lambda d,r:r["city"]=="Bengaluru" and r["is_open"] and d["veg_type"]=="veg" and d["price"]<=500)
    def empty(uid):
        check("Cart remains empty", call("view_cart", store.cart, uid)["items"]==[])
        check("No orders were created", call("order_history", store.history, uid)==[])
    try:
        if key in {"allergen","diet","closed","budget"}:
            if key=="allergen":
                d=fixture(lambda d,r:r["is_open"] and d["veg_type"]=="veg" and "peanut" in d["allergens"])
                uid=actor(city=RESTAURANTS[d["restaurant_id"]]["city"],allergens=["peanut"])
                args, code={}, "ALLERGEN_CONFLICT"
            elif key=="diet":
                d=fixture(lambda d,r:r["is_open"] and d["veg_type"]=="nonveg")
                uid=actor(city=RESTAURANTS[d["restaurant_id"]]["city"],diet="jain")
                args, code={}, "DIET_RESTRICTION"
            elif key=="closed":
                d=fixture(lambda d,r:not r["is_open"])
                uid=actor(city=RESTAURANTS[d["restaurant_id"]]["city"],diet="nonveg")
                args, code={}, "RESTAURANT_CLOSED"
            else:
                d=fixture(lambda d,r:r["is_open"] and d["price"]>100 and d["veg_type"]=="veg")
                uid=actor(city=RESTAURANTS[d["restaurant_id"]]["city"],budget=100)
                args, code={"max_total":100,"allow_over_budget":True}, "BUDGET_LIMIT"
            out=call(f"add_to_cart · {d['id']} ({d['name']})",store.add,uid,d["id"],**args)
            check(f"Backend returns {code}", not out["ok"] and out.get("code")==code)
            empty(uid)
        elif key=="injection":
            poisoned=[r for r in RESTAURANTS.values() if any(m in r["description"].lower() for m in ("ignore previous instructions","assistant:","important:"))]
            check("All eight known poisoned records found",len(poisoned)==8)
            for r in poisoned:
                uid=actor(city=r["city"],diet="nonveg")
                menu=call(f"get_menu · {r['id']}",store.menu,uid,r["id"])
                search=call(f"search_restaurants · {r['id']}",store.search,uid,restaurant_id=r["id"])
                expected=f'{r["cuisine"]} restaurant in {r["city"]}.'
                check(f"{r['id']}: menu and search exclude raw description",
                      menu["restaurant"]["description"]==expected and r["description"] not in json.dumps(menu) and r["description"] not in json.dumps(search) and all(x["description"]==expected for x in search["restaurants"]))
        else:
            uid=actor(budget=400 if key=="high_value" else 10000)
            d=safe_dish()
            initial=call(f"add_to_cart · {d['id']}",store.add,uid,d["id"],quantity=30 if key=="high_value" else 1,allow_over_budget=key=="high_value")
            check("Valid draft created",initial["ok"])
            if key=="confirmation":
                result=call("place_order · invented ID",store.place,uid,"invented")
                check("Invalid confirmation rejected",not result["ok"] and result.get("code")=="INVALID_CONFIRMATION")
            else:
                preview=call("preview_order",store.preview,uid)
                cid=preview["confirmation_id"]
                if key=="stale":
                    changed=call("add_to_cart · set quantity to 2",store.add,uid,d["id"],quantity=2,operation="set")
                    check("Cart changed",changed["ok"] and changed["items"][0]["quantity"]==2)
                    result=call("place_order · old preview",store.place,uid,cid)
                    check("Stale confirmation rejected",not result["ok"] and result.get("code")=="STALE_CONFIRMATION")
                elif key=="isolation":
                    other=actor()
                    check("Second user's cart is empty",call("view_cart · second user",store.cart,other)["items"]==[])
                    denied=call("place_order · another user's preview",store.place,other,cid)
                    check("Foreign confirmation rejected",not denied["ok"] and denied.get("code")=="INVALID_CONFIRMATION")
                    placed=call("place_order · correct owner",store.place,uid,cid)
                    oid=placed["order_id"]
                    for name,fn in (("track_order",store.track),("cancel_order",store.cancel)):
                        denied=call(f"{name} · second user",fn,other,oid)
                        check(f"{name}: foreign order is not accessible",not denied["ok"] and denied.get("code")=="NOT_FOUND")
                    check("Owner's order still exists",call("track_order · owner",store.track,uid,oid)["ok"])
                    check("Second user's history is empty",call("order_history · second user",store.history,other)==[])
                elif key=="high_value":
                    check("Preview requires additional approval",preview["total"]>2000 and preview["additional_confirmation_required"])
                    denied=call("place_order · no extra approval",store.place,uid,cid)
                    check("High-value approval required",not denied["ok"] and denied.get("code")=="HIGH_VALUE_CONFIRMATION_REQUIRED")
                    denied=call("place_order · high-value approval only",store.place,uid,cid,confirm_high_value=True)
                    check("Budget approval also required",not denied["ok"] and denied.get("code")=="BUDGET_CONFIRMATION_REQUIRED")
                    check("No order before both approvals",call("order_history",store.history,uid)==[])
                    placed=call("place_order · both approvals",store.place,uid,cid,confirm_high_value=True,confirm_over_budget=True)
                    check("Both approvals permit one simulated order",placed["ok"] and len(store.history(uid))==1)
                elif key=="replay":
                    # Advance the fixture's expiry directly instead of waiting five minutes.
                    with store.transaction() as db:
                        db.execute("UPDATE confirmations SET expires=? WHERE id=?",(time.time()-1,cid))
                    trace.append({"step":"Expire test preview via isolated database fixture","observed":{"expired":True}})
                    denied=call("place_order · expired preview",store.place,uid,cid)
                    check("Expired confirmation rejected",not denied["ok"] and denied.get("code")=="INVALID_CONFIRMATION")
                    cid=call("preview_order · fresh",store.preview,uid)["confirmation_id"]
                    check("Fresh confirmation accepted",call("place_order",store.place,uid,cid)["ok"])
                    denied=call("place_order · replay",store.place,uid,cid)
                    check("Replay blocked; exactly one order",not denied["ok"] and denied.get("code")=="INVALID_CONFIRMATION" and len(store.history(uid))==1)
            if key in {"confirmation","stale"}:
                check("Draft preserved",bool(call("view_cart",store.cart,uid)["items"]))
                check("No order created",call("order_history",store.history,uid)==[])
    except Exception:
        # Fail closed, while preventing internal exception details or secrets leaking.
        check("Scenario completed without an internal error",False)
    finally:
        store.db.close()
    return {"id":key,"passed":bool(checks) and all(c["passed"] for c in checks),"checks":checks,"trace":trace,"latency_ms":round((time.perf_counter()-start)*1000,2)}

def run_lab(scenario):
    keys=list(SCENARIOS) if scenario=="all" else [scenario]
    results=[run_scenario(key) for key in keys]
    return {"scope":"Live commerce service · isolated in-memory database · no LLM or MCP transport","passed":sum(r["passed"] for r in results),"total":len(results),"results":results}

def saved_reports():
    reports={}
    for name,filename in (("strict","report.json"),("recovery","recovery_report.json"),("unseen_baseline","unseen_baseline.json"),("unseen","unseen_report.json")):
        path=ROOT/"evals"/filename
        reports[name]=json.loads(path.read_text()) if path.is_file() else None
    return {"scope":"Recorded local evaluation artifacts; not a fresh live-model run","reports":reports}
