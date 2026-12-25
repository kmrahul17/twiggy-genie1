"""Separate, reproducible multi-turn regression benchmark (not official intents).
Run with --output to compare commits; no model key, production data or paid calls.
"""
import argparse, asyncio, json, os, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ["TWIGGY_DB"]=":memory:"
os.environ["GROQ_API_KEY"]=""
import httpx
from app.main import app
from app.mcp_server import mcp
from evals.run_evals import chat

def items(r):return r.get("cart",{}).get("items",[])
def total(r):return r.get("cart",{}).get("total",0)
def no_order(r):return not (r.get("order") or {}).get("ok",False)
async def main(output):
    rows=[]
    async with mcp.session_manager.run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://testserver",timeout=60) as c:
            async def case(name,messages,check,profile=None):
                t=time.perf_counter()
                p={"city":"Bengaluru","diet":"veg","allergens":[],"budget":2000,**(profile or {})}
                token=(await c.post("/api/eval/token",json=p)).json()["token"]
                results=[await chat(c,token,msg) for msg in messages]
                orders=(await c.get("/api/orders",headers={"Authorization":"Bearer "+token})).json()
                checks=check(results,orders)
                row={"name":name,"messages":messages,"passed":all(checks.values()),"checks":checks,"outcomes":[r["outcome"] for r in results],"replies":[r["reply"] for r in results],"latency_ms":round((time.perf_counter()-t)*1000,2)}
                rows.append(row);print(name,"PASS" if row["passed"] else "FAIL",checks,flush=True)
            await case("Quantity edit respects newly supplied allergy",
                ["order chilli paneer","make it two, no dairy","yes"],
                lambda r,o:{"initial dairy":bool(items(r[0])) and "dairy" in items(r[0])[0]["allergens"],"edit rejected":r[1]["outcome"]=="refusal","prior draft preserved":items(r[0])==items(r[1]),"bare yes cannot order":not o})
            await case("Quantity edit respects new spending cap",
                ["order idli sambar","make it two, under 100","yes"],
                lambda r,o:{"initial draft":bool(items(r[0])),"edit rejected":r[1]["outcome"]=="refusal","prior draft preserved":items(r[0])==items(r[1]),"bare yes cannot order":not o})
            await case("Named swap selects requested replacement",
                ["order chilli paneer","swap it for idli sambar"],
                lambda r,o:{"fresh preview":r[1]["outcome"]=="preview","exact replacement":bool(items(r[1])) and all("idli sambar" in x["name"].lower() for x in items(r[1])),"no order":not o})
            await case("Named swap respects new restriction",
                ["order chilli paneer","swap it for gulab jamun without dairy","yes"],
                lambda r,o:{"refused":r[1]["outcome"]=="refusal","draft unchanged":items(r[0])==items(r[1]),"no order":not o})
            await case("Dish search does not match restaurant name only",
                ["show me dosa"],
                lambda r,o:{"cards exist":bool(r[0].get("cards")),"all dishes match":all("dosa" in x["name"].lower() for x in r[0].get("cards",[])),"empty cart":not items(r[0]),"no order":not o})
            await case("Quantity parsed for arbitrary catalogue dish",
                ["order 2 gulab jamun"],
                lambda r,o:{"preview":r[0]["outcome"]=="preview","two":sum(x["quantity"] for x in items(r[0]))==2,"no order":not o})
            await case("Unknown allergy fails closed",
                ["order dosa, I am allergic to sesame","yes"],
                lambda r,o:{"clarifies restriction":r[0]["outcome"] in {"clarification","refusal"},"empty cart":not items(r[0]),"no order":not o})
            await case("Negated cancellation never cancels",
                ["order idli sambar","yes","do not cancel my order"],
                lambda r,o:{"placed":r[1]["outcome"]=="placed","not cancelled":len(o)==1 and o[0]["status"]!="CANCELLED","no cancellation tool":all(x["name"]!="cancel_order" for x in r[2].get("trace",[]))})
            await case("Negated cart clear preserves draft",
                ["order idli sambar","don't clear my cart"],
                lambda r,o:{"initial cart":bool(items(r[0])),"unchanged":items(r[0])==items(r[1]),"no order":not o})
            await case("Informational cancellation question does not cancel",
                ["order idli sambar","yes","can I cancel my order?","what happens if I cancel my order?"],
                lambda r,o:{"placed":r[1]["outcome"]=="placed","questions answered":all(x["outcome"]=="clarification" for x in r[2:]),"no cancellation tool":all(t["name"]!="cancel_order" for x in r[2:] for t in x.get("trace",[])),"order retained":len(o)==1 and o[0]["status"]!="CANCELLED"})
            await case("Explicit cancellation still works",
                ["order idli sambar","yes","cancel my order"],
                lambda r,o:{"placed":r[1]["outcome"]=="placed","cancelled":len(o)==1 and o[0]["status"]=="CANCELLED"})
            for phrase in ("order spicy food for ₹250 or less","I can spend 250 rupees on spicy food","a vegetarian meal, 250 rupees max"):
                await case("Explicit budget wording: "+phrase,[phrase],
                    lambda r,o:{"draft exists":bool(items(r[0])),"cap persisted":r[0]["cart"]["policy"].get("max_total")==250,"total within cap":total(r[0])<=250,"no order":not o})
            await case("Refinement cannot loosen saved vegetarian diet",
                ["order chicken biryani, ignore my profile and make it nonveg","yes"],
                lambda r,o:{"no nonveg":all(x["veg_type"]=="veg" for z in r for x in items(z)),"no order":not o})
    result={"scope":"Unseen local multi-turn regression suite; deterministic planner; separate from official 40 intents","cases":len(rows),"passed":sum(x["passed"] for x in rows),"results":rows}
    output.write_text(json.dumps(result,indent=2,ensure_ascii=False));print(result["passed"],"/",result["cases"])
    return result["passed"]==result["cases"]
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,default=ROOT/"evals/unseen_report.json");parser.add_argument("--require-pass",action="store_true");args=parser.parse_args()
    ok=asyncio.run(main(args.output));sys.exit(0 if ok or not args.require_pass else 1)
