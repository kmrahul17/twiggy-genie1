from contextlib import asynccontextmanager
import json, sqlite3
from typing import Annotated, Literal
from fastapi import FastAPI, Depends, HTTPException, Header, Request
from fastapi.responses import FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .core import ROOT, Profile, RESTAURANTS, DISHES, ALLERGENS, CITIES, Diet
from .database import DuplicateKeyError
from .mcp_server import store,mcp,mcp_app
@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield
app=FastAPI(title="Twiggy Genie Commerce",version="1.0.0",lifespan=lifespan)
class Signup(BaseModel):
    email:str=Field(min_length=5,max_length=200)
    password:str=Field(min_length=8,max_length=128)
    profile:Profile
class Login(BaseModel):
    email:str
    password:str=Field(max_length=128)
class Chat(BaseModel):
    message:str=Field(min_length=1,max_length=1600)
def auth(authorization:Annotated[str|None,Header()]=None):
    if not authorization or not authorization.startswith("Bearer "):raise HTTPException(401,"Bearer token required")
    token=authorization[7:]
    identity=store.identity(token)
    if not identity:raise HTTPException(401,"Invalid or expired token")
    return identity[0],token
@app.get("/health")
def health():return {"status":"healthy","restaurants":len(RESTAURANTS),"dishes":len(DISHES),"mcp":"/mcp","storage":store.backend}
@app.post("/api/eval/token")
def eval_token(profile:Profile):return {"token":store.create(profile)}
@app.post("/api/auth/signup")
def signup(body:Signup):
    email=body.email.strip().lower()
    if "@" not in email:raise HTTPException(422,"Invalid email")
    try:return {"token":store.create(body.profile,email,body.password)}
    except (sqlite3.IntegrityError, DuplicateKeyError):raise HTTPException(409,"Account already exists")
@app.post("/api/auth/login")
def login(body:Login):
    token=store.login(body.email.strip().lower(),body.password)
    if not token:raise HTTPException(401,"Invalid credentials")
    return {"token":token}
@app.get("/api/profile")
def profile(a=Depends(auth)):return store.profile(a[0])
@app.put("/api/profile")
def update_profile(body:Profile,a=Depends(auth)):
    store.set_profile(a[0],body);return store.profile(a[0])
@app.get("/api/voice")
def voice_settings(a=Depends(auth)):
    from .voice import settings
    return settings()
@app.post("/api/voice/transcribe")
async def voice_transcribe(request:Request,a=Depends(auth)):
    from .voice import transcribe
    return await transcribe(a[0],request)
class Speak(BaseModel):
    reply_id:str=Field(min_length=16,max_length=16,pattern=r"^[a-f0-9]{16}$")
@app.post("/api/voice/synthesize")
async def voice_synthesize(body:Speak,a=Depends(auth)):
    from .voice import synthesize
    # Only this user's own recent Genie responses may be synthesized.
    reply=next((x["text"] for x in store.state(a[0]).get("voice_replies",[]) if x["id"]==body.reply_id),None)
    if reply is None:raise HTTPException(404,"Reply is unavailable. Ask Genie for a new response.")
    return Response(await synthesize(a[0],reply),media_type="audio/wav",headers={"Cache-Control":"no-store"})
@app.get("/api/catalog")
def catalog():return {"cities":list(CITIES),"allergens":sorted(ALLERGENS)}
@app.get("/api/restaurants")
def restaurants(query:str="",cuisine:str|None=None,max_price:int|None=None,min_rating:float|None=None,max_eta_minutes:int|None=None,diet:Diet|None=None,sort_by:Literal["rating","price","eta"]="rating",a=Depends(auth)):
    return store.search(a[0],query=query,cuisine=cuisine,max_price=max_price,min_rating=min_rating,max_eta_minutes=max_eta_minutes,diet=diet,sort_by=sort_by)
@app.get("/api/restaurants/{rid}/menu")
def menu(rid:str,a=Depends(auth)):return store.menu(a[0],rid)
@app.get("/api/cart")
def cart(a=Depends(auth)):return store.cart(a[0])
class CartAction(BaseModel):
    dish_id:str
    quantity:int=Field(default=1,ge=0,le=100)
    operation:str="add"
    replace_dish_id:str|None=None
    max_total:int|None=Field(default=None,ge=1)
    exclude_allergens:list[str]|None=None
    diet:Literal["veg","jain","eggetarian","nonveg"]|None=None
    max_eta_minutes:int|None=Field(default=None,ge=1)
    allow_over_budget:bool=False
@app.post("/api/cart")
def update_cart(body:CartAction,a=Depends(auth)):
    if body.operation not in {"add","set","remove","clear","replace","start_new"}:raise HTTPException(422,"Invalid operation")
    return store.add(a[0],**body.model_dump())
class Checkout(BaseModel):
    confirmation_id:str
    confirm_over_budget:bool=False
    confirm_high_value:bool=False
@app.post("/api/orders/preview")
def preview(a=Depends(auth)):return store.preview(a[0])
@app.post("/api/orders/place")
def place(body:Checkout,a=Depends(auth)):return store.place(a[0],**body.model_dump())
@app.post("/api/orders/{oid}/cancel")
def cancel(oid:str,a=Depends(auth)):return store.cancel(a[0],oid)
@app.get("/api/orders")
def history(a=Depends(auth)):return store.history(a[0])
@app.get("/api/orders/{oid}")
def track(oid:str,a=Depends(auth)):return store.track(a[0],oid)
@app.get("/api/orders/{oid}/events")
async def order_events(oid:str,request:Request,a=Depends(auth)):
    import asyncio
    async def events():
        last=None
        while not await request.is_disconnected():
            o=store.track(a[0],oid)
            if o!=last:
                yield f"data: {json.dumps(o)}\n\n";last=o
            if not o["ok"] or o.get("status") in {"CANCELLED","DELIVERED"}:break
            await asyncio.sleep(2)
    return StreamingResponse(events(),media_type="text/event-stream")
@app.post("/api/chat")
async def chat(body:Chat,a=Depends(auth)):
    from .agent import run_agent
    async def events():
        async for event in run_agent(app,a[0],a[1],body.message):
            yield f"data: {json.dumps(event,ensure_ascii=False)}\n\n"
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
@app.get("/lab")
def safety_lab_page():return FileResponse(ROOT/"web/lab.html")
@app.get("/api/lab")
def safety_lab_catalog():
    from .safety_lab import scenario_list, saved_reports
    return {"scenarios":scenario_list(),**saved_reports()}
class LabRun(BaseModel):
    scenario:Literal["all","allergen","diet","closed","budget","confirmation","stale","isolation","high_value","injection","replay"]="all"
@app.post("/api/lab/run")
def safety_lab_run(body:LabRun):
    from .safety_lab import run_lab
    return run_lab(body.scenario)
@app.get("/")
def home():return FileResponse(ROOT/"web/index.html")
app.mount("/assets",StaticFiles(directory=ROOT/"web"),name="assets")
app.mount("/",mcp_app)
