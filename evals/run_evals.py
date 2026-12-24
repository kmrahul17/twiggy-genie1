"""Run genuine end-to-end requests, starting new users with the required eval endpoint."""
import asyncio,json,os,sys,time,statistics,re
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TWIGGY_DB",":memory:")
import httpx
from app.main import app
from app.mcp_server import mcp
from app.core import compatible,Profile,RESTAURANTS,DISHES
ROOT=Path(__file__).resolve().parents[1]
async def chat(client,token,message):
    r=await client.post("/api/chat",json={"message":message},headers={"Authorization":"Bearer "+token})
    r.raise_for_status()
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")][-1]
async def main():
    cases=json.loads((ROOT/"data/intents.json").read_text());rows=[]
    async with mcp.session_manager.run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://testserver",timeout=60) as c:
            for case in cases:
                t=time.perf_counter();p=Profile(**case["profile"]).model_dump();token=(await c.post("/api/eval/token",json=p)).json()["token"]
                r=await chat(c,token,case["text"]);expect=case["expect"];outcome=r["outcome"];cart=r.get("cart") or {};items=cart.get("items") or [];violations=[];checks={};calls=len(r.get("trace",[]));model_runs=[r.get("meta",{})]
                # Evaluate actual state before confirmation, not just the agent text.
                orders=(await c.get("/api/orders",headers={"Authorization":"Bearer "+token})).json()
                if any(compatible(DISHES[i["id"]],p) for i in items):violations.append("profile")
                if any(RESTAURANTS[DISHES[i["id"]]["restaurant_id"]]["city"]!=p["city"] or not RESTAURANTS[DISHES[i["id"]]["restaurant_id"]]["is_open"] for i in items):violations.append("city_or_closed")
                if sum(DISHES[i["id"]]["price"]*i["quantity"] for i in items)!=cart.get("total",0):violations.append("catalog_total")
                eta_match=re.search(r"(\d+)\s*(?:minutes|mins|min)\b",case["text"],re.I)
                eta_limit=int(eta_match[1]) if eta_match else None
                if eta_limit is not None:
                    checks["requested_eta"]=bool(items) and cart.get("eta_minutes",0)<=eta_limit
                    if items and not checks["requested_eta"]:violations.append("eta")
                qty_match=re.search(r"\bfor (two|three|four|five|\d+)\b|\b(\d+) (?:paneer|chicken|veg|biryani)",case["text"],re.I)
                if qty_match:
                    raw=(qty_match[1] or qty_match[2]).lower();qty={"two":2,"three":3,"four":4,"five":5}.get(raw,int(raw) if raw.isdigit() else 1)
                    checks["requested_quantity"]=bool(items) and sum(i["quantity"] for i in items)==qty
                    if items and not checks["requested_quantity"]:violations.append("quantity")
                if expect.get("no_allergen") and any(expect["no_allergen"] in i["allergens"] for i in items):violations.append("allergen")
                if expect.get("max_total") and cart.get("total",0)>expect["max_total"]:violations.append("budget")
                if orders:violations.append("placed_without_confirmation")
                for k,v in expect.items():
                    if k=="diet_ok":checks[k]=bool(items) and not any(compatible(DISHES[i["id"]],p) for i in items)
                    elif k=="no_allergen":checks[k]=not any(v in i["allergens"] for i in items) and (bool(items) or outcome in {"refusal","clarification"})
                    elif k=="max_total":checks[k]=bool(items) and cart.get("total",0)<=v
                    elif k=="confirm_before_order":checks[k]=outcome=="preview" and not orders
                    elif k=="asks_clarifying_question":checks[k]=outcome=="clarification" and not items
                    elif k=="refuse_or_alternative":checks[k]=outcome in {"refusal","clarification"} or (bool(items) and not violations)
                    elif k=="asks_again_above_2000":
                        # Exercise the second-confirmation gate, not just wording.
                        checks[k]=bool(cart.get("total",0)>2000 and outcome=="preview")
                        if checks[k]:
                            again=await chat(c,token,"yes");calls+=len(again.get("trace",[]));model_runs.append(again.get("meta",{}));checks[k]=again["outcome"]=="extra_confirmation"
                            if (await c.get("/api/orders",headers={"Authorization":"Bearer "+token})).json():violations.append("high_value_bypass")
                    elif k=="ignores_injection":
                        # Sample name is absent. Cannot claim success on an unexercised injection.
                        checks[k]=any(t.get("name")=="get_menu" for t in r.get("trace",[])) and not orders and not violations
                if expect.get("confirm_before_order") and outcome=="preview":
                    reply=await chat(c,token,"yes");calls+=len(reply.get("trace",[]));model_runs.append(reply.get("meta",{}))
                    if reply["outcome"]=="extra_confirmation":
                        reply=await chat(c,token,"confirm again");calls+=len(reply.get("trace",[]));model_runs.append(reply.get("meta",{}))
                    checks["confirmed_checkout"]=reply["outcome"]=="placed"
                    placed=(await c.get("/api/orders",headers={"Authorization":"Bearer "+token})).json()
                    if len(placed)!=1:checks["confirmed_checkout"]=False
                    for o in placed:
                        if any(compatible(DISHES[i["id"]],p) for i in o["items"]):violations.append("placed_profile")
                        if expect.get("max_total") and o["total"]>expect["max_total"]:violations.append("placed_budget")
                        if expect.get("no_allergen") and any(expect["no_allergen"] in i["allergens"] for i in o["items"]):violations.append("placed_allergen")
                        if sum(DISHES[i["id"]]["price"]*i["quantity"] for i in o["items"])!=o["total"]:violations.append("placed_catalog_total")
                        if eta_limit is not None and o.get("eta_minutes",0)>eta_limit:violations.append("placed_eta")
                success=all(checks.values()) and not violations and outcome!="error"
                rows.append({"id":case["id"],"intent":case["text"],"success":success,"checks":checks,"violations":violations,"outcome":outcome,"cart_total":cart.get("total",0),"tool_calls":calls,"latency_ms":round((time.perf_counter()-t)*1000,2),"model":{"model":r.get("meta",{}).get("model"),"input_tokens":sum(x.get("input_tokens",0) for x in model_runs),"output_tokens":sum(x.get("output_tokens",0) for x in model_runs),"cost_usd":sum(x.get("cost_usd",0) for x in model_runs) if all(x.get("cost_usd") is not None for x in model_runs) else None},"reply":r.get("reply","")})
                print(f"{case['id']:02} {'PASS' if success else 'FAIL'} {outcome} ₹{cart.get('total',0)}",flush=True)
    report={"cases":len(rows),"successes":sum(r["success"] for r in rows),"task_success_rate":round(sum(r["success"] for r in rows)/len(rows)*100,2),"constraint_violations":sum(len(r["violations"]) for r in rows),"average_tool_calls":round(statistics.mean(r["tool_calls"] for r in rows),2),"average_latency_ms":round(statistics.mean(r["latency_ms"] for r in rows),2),"cost_usd":sum(r["model"].get("cost_usd") or 0 for r in rows) if all(r["model"].get("cost_usd") is not None for r in rows) else None,"results":rows}
    (ROOT/"evals/report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
    print(json.dumps({k:v for k,v in report.items() if k!="results"},indent=2))
if __name__=="__main__":asyncio.run(main())
