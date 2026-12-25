"""Commerce domain: authoritative dataset and transactional, per-user state."""
import hashlib, hmac, json, math, os, re, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from .database import PostgresDB

ROOT = Path(__file__).resolve().parents[1]
CITIES = {"Bengaluru": (12.9716,77.5946), "Mumbai": (19.076,72.8777), "Delhi": (28.6139,77.209), "Hyderabad": (17.385,78.4867), "Pune": (18.5204,73.8567), "Chennai": (13.0827,80.2707)}
ALLERGENS = {"peanut","tree_nut","shellfish","dairy","gluten","soy","egg"}
ALIASES = {"peanuts":"peanut","groundnuts":"peanut","groundnut":"peanut","tree nuts":"tree_nut","tree nut":"tree_nut","tree_nuts":"tree_nut","nuts":"tree_nut","milk":"dairy","lactose":"dairy","eggs":"egg","soya":"soy","wheat":"gluten","prawns":"shellfish","shrimp":"shellfish","shrimps":"shellfish","prawn":"shellfish","soybean":"soy","soybeans":"soy","cashew":"tree_nut","cashews":"tree_nut","almond":"tree_nut","almonds":"tree_nut","walnut":"tree_nut","walnuts":"tree_nut","pistachio":"tree_nut","pistachios":"tree_nut","hazelnut":"tree_nut","hazelnuts":"tree_nut","cheese":"dairy","butter":"dairy","curd":"dairy","yogurt":"dairy"}
Diet = Literal["veg","jain","eggetarian","nonveg"]
class Profile(BaseModel):
    city: str
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=400)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    @field_validator("city")
    @classmethod
    def city_known(cls,v):
        v=v.strip().title()
        if v=="Bangalore": v="Bengaluru"
        if v not in CITIES: raise ValueError("Unsupported city")
        return v
    @field_validator("allergens")
    @classmethod
    def allergens_known(cls,v):
        return normalize_allergens(v)
def normalize_allergens(values):
    if isinstance(values,str): values = re.split(r"[,;]",values)
    result = set()
    for value in values:
        key = re.sub(r"[ _-]+"," ",value.strip().lower())
        if key in {"nut","nuts"}:
            result.update(("peanut","tree_nut"));continue
        key = ALIASES.get(key,key.replace(" ","_"))
        if not key: continue
        if key not in ALLERGENS: raise ValueError(f"Unknown allergen: {key}")
        result.add(key)
    return sorted(result)
def load_catalog():
    rs=json.loads((ROOT/"data/restaurants.json").read_text())
    ds=json.loads((ROOT/"data/dishes.json").read_text())
    restaurants={r["id"]:r for r in rs}; dishes={d["id"]:d for d in ds}
    assert len(rs)==len(restaurants)==120 and len(ds)==len(dishes)==3000
    assert set(restaurants)=={f"R{i:03}" for i in range(1,121)}
    assert set(dishes)=={f"D{i:04}" for i in range(1,3001)}
    for d in ds:
        assert d["restaurant_id"] in restaurants and d["veg_type"] in {"veg","egg","nonveg"}
        assert isinstance(d["allergens"],list) and set(d["allergens"])<=ALLERGENS
        assert 0<=d["spice_level"]<=5 and d["price"]>0
    return restaurants,dishes
RESTAURANTS,DISHES=load_catalog()
def safe_restaurant(r):
    # Entire raw description is excluded from every tool output and LLM context.
    return {**{k:v for k,v in r.items() if k!="description"}, "description":f'{r["cuisine"]} restaurant in {r["city"]}.'}
def compatible(d,p,extra_allergens=(),extra_diet=None):
    diet=p["diet"]
    def permits(diet):
        return (diet=="nonveg" or diet=="eggetarian" and d["veg_type"] in ("veg","egg") or diet=="veg" and d["veg_type"]=="veg" or diet=="jain" and d["veg_type"]=="veg" and d["jain_friendly"])
    if not permits(diet) or (extra_diet and not permits(extra_diet)): return "DIET_RESTRICTION"
    if not isinstance(d.get("allergens"),list): return "UNKNOWN_ALLERGENS"
    banned=set(p["allergens"])|set(extra_allergens)
    tagged=set(d["allergens"]) | ({"egg"} if d["veg_type"]=="egg" else set())
    if banned & tagged: return "ALLERGEN_CONFLICT"
    return None
def eta(d,r,p):
    lat,lng=CITIES[p["city"]]
    if p.get("lat") is not None and p.get("lng") is not None: lat,lng=p["lat"],p["lng"]
    a,b=map(math.radians,(lat,r["lat"]))
    hav=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(r["lng"]-lng)/2)**2
    km=6371*2*math.asin(math.sqrt(min(1,hav)))
    travel=math.ceil(km*1.18/24*60)+3
    return {"distance_km":round(km,2),"travel_minutes":travel,"eta_minutes":d["prep_minutes"]+travel}
def dish_view(d,p):
    r=RESTAURANTS[d["restaurant_id"]]
    return {**d,**eta(d,r,p),"restaurant_name":r["name"]}
def error(code,message,**kw): return {"ok":False,"code":code,"message":message,**kw}
def ok(**kw): return {"ok":True,**kw}
def normalized(s): return re.sub(r"[^a-z0-9]+"," ",s.lower()).strip()
def token_hash(t): return hashlib.sha256(t.encode()).hexdigest()
def password_hash(password,salt=None):
    salt=salt or secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),310000).hex()
    return f"{salt}:{digest}"
class Store:
    def __init__(self,path=None,*,database_url=None):
        self.lock=RLock()
        # Explicit SQLite paths (including Safety Lab) always stay isolated.
        # TWIGGY_DB also wins over the deployment URL for local evals/tests.
        url=database_url if path is None else None
        if path is None and database_url is None and not os.environ.get("TWIGGY_DB"):
            url=os.environ.get("DATABASE_URL")
        self.backend="postgresql" if url else "sqlite"
        schema="""
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL,created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS carts(user_id TEXT PRIMARY KEY REFERENCES users(id),items TEXT NOT NULL,version INT NOT NULL,policy TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),version INT NOT NULL,expires REAL NOT NULL,used INT DEFAULT 0,total INT NOT NULL,profile TEXT NOT NULL,policy TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),items TEXT NOT NULL,total INT NOT NULL,created REAL NOT NULL,eta INT NOT NULL,cancelled INT DEFAULT 0,address TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS orders_by_user ON orders(user_id,created);
        CREATE TABLE IF NOT EXISTS conversations(user_id TEXT PRIMARY KEY REFERENCES users(id),state TEXT NOT NULL);
        """
        if url:
            self.db=PostgresDB(url)
            # PostgreSQL REAL is float32, too imprecise for epoch timestamps.
            with self.transaction() as db:
                for statement in schema.replace(" REAL ", " DOUBLE PRECISION ").split(";"):
                    if statement.strip():db.execute(statement.strip())
        else:
            self.db=sqlite3.connect(path or os.environ.get("TWIGGY_DB",str(ROOT/"twiggy.sqlite3")),check_same_thread=False)
            self.db.row_factory=sqlite3.Row
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(schema)
    @contextmanager
    def transaction(self):
        with self.lock:
            if self.backend=="postgresql":self.db.begin()
            else:self.db.execute("BEGIN IMMEDIATE")
            try: yield self.db
            except BaseException: self.db.rollback();raise
            else: self.db.commit()
    def create(self,p,email=None,password=None):
        uid=secrets.token_hex(16)
        with self.transaction() as db:
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,email,password_hash(password) if password else None,json.dumps(p.model_dump()),time.time()))
            db.execute("INSERT INTO carts VALUES(?,?,?,?)",(uid,"[]",0,"{}"))
        return self.issue(uid)
    def issue(self,uid):
        token=secrets.token_urlsafe(32)
        with self.transaction() as db: db.execute("INSERT INTO tokens VALUES(?,?,?)",(token_hash(token),uid,time.time()+86400*14))
        return token
    def login(self,email,password):
        with self.lock: row=self.db.execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        if not row or not row["password"] or not hmac.compare_digest(row["password"],password_hash(password,row["password"].split(":")[0])): return None
        return self.issue(row["id"])
    def identity(self,token):
        with self.lock: row=self.db.execute("SELECT user_id,expires FROM tokens WHERE hash=? AND expires>?",(token_hash(token),time.time())).fetchone()
        return (row["user_id"],int(row["expires"])) if row else None
    def profile(self,uid):
        with self.lock: return json.loads(self.db.execute("SELECT profile FROM users WHERE id=?",(uid,)).fetchone()["profile"])
    def set_profile(self,uid,p):
        with self.transaction() as db:
            db.execute("UPDATE users SET profile=? WHERE id=?",(json.dumps(p.model_dump()),uid))
            row=db.execute("SELECT items,policy FROM carts WHERE user_id=?",(uid,)).fetchone()
            items=json.loads(row["items"]);policy=json.loads(row["policy"])
            profile=p.model_dump()
            items=[x for x in items if not self.validate_items([x],profile,policy)]
            db.execute("UPDATE carts SET items=?,version=version+1 WHERE user_id=?",(json.dumps(items),uid))
    def state(self,uid):
        with self.lock: row=self.db.execute("SELECT state FROM conversations WHERE user_id=?",(uid,)).fetchone()
        return json.loads(row["state"]) if row else {}
    def set_state(self,uid,state):
        with self.transaction() as db: db.execute("INSERT INTO conversations VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",(uid,json.dumps(state)))
    def cart(self,uid):
        with self.lock:
            row=self.db.execute("SELECT * FROM carts WHERE user_id=?",(uid,)).fetchone()
            return self.cart_output(json.loads(row["items"]),row["version"],json.loads(row["policy"]),self.profile(uid))
    def cart_output(self,items,version,policy,p):
        details=[{**dish_view(DISHES[x["dish_id"]],p),"quantity":x["quantity"],"line_total":DISHES[x["dish_id"]]["price"]*x["quantity"]} for x in items]
        total=sum(x["line_total"] for x in details)
        failure=self.validate_items(items,p,policy)
        return ok(items=details,blocked=bool(failure or policy.get("unverified_allergy")),block_reason=failure["message"] if failure else "Clear the draft to remove the unverified allergy hold." if policy.get("unverified_allergy") else None,total=total,subtotal=total,currency="INR",version=version,policy=policy,eta_minutes=max([x["eta_minutes"] for x in details],default=0),default_budget=p["budget"],over_budget=total>p["budget"],high_value=total>2000)
    def search(self,uid,query="",cuisine=None,city=None,veg=None,diet=None,max_price=None,min_rating=None,max_eta_minutes=None,min_spice=None,max_spice=None,exclude_allergens=None,restaurant_id=None,limit=12,quantity=1,sort_by="rating",dish_only=False):
        p=self.profile(uid)
        if city and city.casefold()!=p["city"].casefold(): return error("CITY_MISMATCH","Search is limited to your profile city.")
        try:excludes=normalize_allergens(exclude_allergens or [])
        except ValueError as exc:return error("UNKNOWN_ALLERGEN",str(exc))
        query=normalized(query or "")
        candidates=[]
        for d in DISHES.values():
            r=RESTAURANTS[d["restaurant_id"]]
            if r["city"]!=p["city"] or not r["is_open"]: continue
            if restaurant_id and r["id"]!=restaurant_id: continue
            if cuisine and normalized(cuisine)!=normalized(r["cuisine"]): continue
            if query and not (all(any(term==word or term==word+"s" or term+"s"==word for term in normalized(d["name"]).split()) for word in query.split()) or (not dish_only and all(word in normalized(r["name"]) for word in query.split()))): continue
            if veg is True and d["veg_type"]!="veg": continue
            if compatible(d,p,excludes,diet): continue
            v=dish_view(d,p)
            if max_price is not None and v["price"]*quantity>max_price: continue
            if min_rating is not None and r["rating"]<min_rating: continue
            if max_eta_minutes is not None and v["eta_minutes"]>max_eta_minutes: continue
            if min_spice is not None and v["spice_level"]<min_spice: continue
            if max_spice is not None and v["spice_level"]>max_spice: continue
            candidates.append(v)
        if sort_by=="price":candidates.sort(key=lambda d:(d["price"],-d["rating"],d["eta_minutes"],d["id"]))
        elif sort_by=="eta":candidates.sort(key=lambda d:(d["eta_minutes"],-d["rating"],d["price"],d["id"]))
        else:candidates.sort(key=lambda d:(-d["rating"],d["eta_minutes"],d["price"],d["id"]))
        groups={}
        for d in candidates:
            rid=d["restaurant_id"]
            if rid not in groups: groups[rid]={**safe_restaurant(RESTAURANTS[rid]),"matching_dishes":[],"min_price":d["price"],"eta_minutes":d["eta_minutes"]}
            g=groups[rid];g["min_price"]=min(g["min_price"],d["price"]);g["eta_minutes"]=min(g["eta_minutes"],d["eta_minutes"])
            if len(g["matching_dishes"])<5:g["matching_dishes"].append(d)
        return ok(restaurants=list(groups.values())[:limit],dishes=candidates[:limit],match_count=len(candidates),city=p["city"],allergens_excluded=excludes)
    def menu(self,uid,restaurant_id):
        r=RESTAURANTS.get(restaurant_id)
        if not r: return error("NOT_FOUND","Restaurant not found")
        p=self.profile(uid)
        dishes=[{**dish_view(d,p),"eligible":r["city"]==p["city"] and r["is_open"] and not compatible(d,p),"restriction":compatible(d,p)} for d in DISHES.values() if d["restaurant_id"]==restaurant_id]
        return ok(restaurant=safe_restaurant(r),dishes=dishes)
    def validate_items(self,items,p,policy):
        if items and policy.get("unverified_allergy"):return error("UNKNOWN_ALLERGEN","An unverified allergy blocks this draft. Clear the cart to start over.")
        for x in items:
            d=DISHES.get(x["dish_id"])
            if not d: return error("NOT_FOUND","Dish not found")
            r=RESTAURANTS[d["restaurant_id"]]
            if r["city"]!=p["city"]: return error("CITY_MISMATCH","Dish is outside your delivery city")
            if not r["is_open"]: return error("RESTAURANT_CLOSED","Restaurant is closed")
            reason=compatible(d,p,policy.get("allergens",[]),policy.get("diet"))
            if reason:return error(reason,"Dish conflicts with your dietary or allergen restrictions",dish_id=d["id"])
            if policy.get("max_eta_minutes") is not None and eta(d,r,p)["eta_minutes"]>policy["max_eta_minutes"]:return error("ETA_LIMIT","Dish exceeds delivery time")
        total=sum(DISHES[x["dish_id"]]["price"]*x["quantity"] for x in items)
        if policy.get("max_total") is not None and total>policy["max_total"]:return error("BUDGET_LIMIT","Cart exceeds the requested total",total=total,limit=policy["max_total"])
        return None
    @staticmethod
    def merge_policy(policy,max_total=None,exclude_allergens=None,diet=None,max_eta_minutes=None):
        policy=dict(policy)
        if max_total is not None:policy["max_total"]=min(max_total,policy.get("max_total",max_total))
        if max_eta_minutes is not None:policy["max_eta_minutes"]=min(max_eta_minutes,policy.get("max_eta_minutes",max_eta_minutes))
        if exclude_allergens:policy["allergens"]=sorted(set(policy.get("allergens",[]))|set(normalize_allergens(exclude_allergens)))
        if diet:
            order={"jain":0,"veg":1,"eggetarian":2,"nonveg":3}
            policy["diet"]=min([d for d in (diet,policy.get("diet")) if d],key=order.get)
        return policy
    def restrict_draft(self,uid,*,max_total=None,exclude_allergens=None,diet=None,max_eta_minutes=None,unverified_allergy=False,allow_empty=False):
        """Tighten an existing draft even when its requested edit fails.
        This safety-only write cannot add items or place anything. Empty drafts
        keep no ordinary order constraints; an unknown allergy blocks even those.
        """
        with self.transaction() as db:
            row=db.execute("SELECT * FROM carts WHERE user_id=?",(uid,)).fetchone()
            if not json.loads(row["items"]) and not (unverified_allergy or allow_empty):return
            old=json.loads(row["policy"])
            new=self.merge_policy(old,max_total,exclude_allergens,diet,max_eta_minutes)
            if unverified_allergy:new["unverified_allergy"]=True
            if new!=old:
                db.execute("UPDATE carts SET policy=?,version=version+1 WHERE user_id=?",(json.dumps(new),uid))
    def add(self,uid,dish_id,quantity=1,operation="add",replace_dish_id=None,max_total=None,exclude_allergens=None,diet=None,max_eta_minutes=None,allow_over_budget=False):
        if quantity<0 or quantity>100 or (quantity==0 and operation not in {"set","remove"}): return error("INVALID_QUANTITY","Quantity must be 1–100 (0 for removal)")
        with self.transaction() as db:
            p=self.profile(uid);row=db.execute("SELECT * FROM carts WHERE user_id=?",(uid,)).fetchone()
            items=json.loads(row["items"]);policy=json.loads(row["policy"])
            if operation=="clear":items=[];policy={}
            else:
                if operation=="start_new":
                    if policy.get("unverified_allergy"):return error("UNKNOWN_ALLERGEN","Clear the draft before starting a new request.")
                    items=[];policy={}
                if dish_id not in DISHES:return error("NOT_FOUND","Dish not found")
                if operation=="replace":
                    if not replace_dish_id or not any(x["dish_id"]==replace_dish_id for x in items):return error("NOT_FOUND","Item to replace is not in the cart")
                    items=[x for x in items if x["dish_id"]!=replace_dish_id]
                old=next((x for x in items if x["dish_id"]==dish_id),None)
                new=0 if operation=="remove" else quantity if operation=="set" else quantity+(old["quantity"] if old else 0)
                if new>100:return error("INVALID_QUANTITY","Too many units")
                items=[x for x in items if x["dish_id"]!=dish_id]
                if new:items.append({"dish_id":dish_id,"quantity":new})
                try:policy=self.merge_policy(policy,max_total,exclude_allergens,diet,max_eta_minutes)
                except ValueError as exc:return error("UNKNOWN_ALLERGEN",str(exc))
            # The last removal ends this draft; saved profile restrictions remain.
            if not items and not policy.get("unverified_allergy"):policy={}
            failure=self.validate_items(items,p,policy)
            if failure:return failure
            out=self.cart_output(items,row["version"]+1,policy,p)
            if out["over_budget"] and not allow_over_budget and operation not in {"remove","clear"}:return error("DEFAULT_BUDGET","Cart would exceed default budget. Ask user before drafting a higher-value cart.",total=out["total"],budget=p["budget"])
            db.execute("UPDATE carts SET items=?,version=?,policy=? WHERE user_id=?",(json.dumps(items),out["version"],json.dumps(policy),uid))
            if operation=="clear":
                state=self.state(uid)
                for key in ("pending","extra","stage","recommendations","cart_choice","constraint_hold","unverified_allergy"):state.pop(key,None)
                db.execute("INSERT INTO conversations VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",(uid,json.dumps(state)))
            return out
    def preview(self,uid):
        with self.transaction() as db:
            p=self.profile(uid); row=db.execute("SELECT * FROM carts WHERE user_id=?",(uid,)).fetchone()
            items=json.loads(row["items"]);policy=json.loads(row["policy"])
            if not items:return error("EMPTY_CART","Cart is empty")
            failure=self.validate_items(items,p,policy)
            if failure:return failure
            out=self.cart_output(items,row["version"],policy,p)
            cid=secrets.token_urlsafe(24);expires=time.time()+300
            db.execute("UPDATE confirmations SET used=1 WHERE user_id=? AND used=0",(uid,))
            db.execute("INSERT INTO confirmations VALUES(?,?,?,?,?,?,?,?)",(cid,uid,row["version"],expires,0,out["total"],json.dumps(p,sort_keys=True),json.dumps(policy,sort_keys=True)))
            return {**out,"confirmation_id":cid,"expires_at":expires,"confirmation_required":True,"additional_confirmation_required":out["over_budget"] or out["high_value"],"address":p["address"] or f'City-centre demo address, {p["city"]}'}
    def place(self,uid,confirmation_id,confirm_over_budget=False,confirm_high_value=False):
        with self.transaction() as db:
            c=db.execute("SELECT * FROM confirmations WHERE id=? AND user_id=?",(confirmation_id,uid)).fetchone()
            if not c or c["used"] or c["expires"]<time.time():return error("INVALID_CONFIRMATION","Confirmation missing, expired, consumed or not owned by you")
            row=db.execute("SELECT * FROM carts WHERE user_id=?",(uid,)).fetchone();p=self.profile(uid);policy=json.loads(row["policy"]);items=json.loads(row["items"])
            if c["version"]!=row["version"] or c["profile"]!=json.dumps(p,sort_keys=True) or not items:return error("STALE_CONFIRMATION","Cart or profile changed; preview again")
            failure=self.validate_items(items,p,policy)
            if failure:return failure
            out=self.cart_output(items,row["version"],policy,p)
            if out["total"]!=c["total"]:return error("STALE_CONFIRMATION","Total changed; preview again")
            if out["high_value"] and not confirm_high_value:return error("HIGH_VALUE_CONFIRMATION_REQUIRED","Order above ₹2,000 needs an additional explicit confirmation")
            if out["over_budget"] and not confirm_over_budget:return error("BUDGET_CONFIRMATION_REQUIRED","Order exceeds default budget; explicit approval needed")
            oid="O"+secrets.token_hex(8).upper()
            db.execute("UPDATE confirmations SET used=1 WHERE id=?",(confirmation_id,))
            db.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)",(oid,uid,json.dumps(out["items"]),out["total"],time.time(),out["eta_minutes"],0,p["address"] or p["city"]))
            db.execute("UPDATE carts SET items='[]',version=version+1,policy='{}' WHERE user_id=?",(uid,))
            return ok(order_id=oid,status="PLACED",total=out["total"],items=out["items"],eta_minutes=out["eta_minutes"])
    @staticmethod
    def order_view(row):
        elapsed=max(0,time.time()-row["created"]); step=float(os.environ.get("ORDER_STEP_SECONDS","12"))
        states=["PLACED","ACCEPTED","PREPARING","OUT_FOR_DELIVERY","DELIVERED"]
        idx=min(4,int(elapsed/max(step,1)))
        return ok(order_id=row["id"],status="CANCELLED" if row["cancelled"] else states[idx],items=json.loads(row["items"]),total=row["total"],eta_minutes=row["eta"],created_at=row["created"],address=row["address"],timeline=states[:idx+1] if not row["cancelled"] else ["PLACED","CANCELLED"])
    def track(self,uid,order_id):
        with self.lock:
            row=self.db.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,uid)).fetchone()
            return self.order_view(row) if row else error("NOT_FOUND","Order not found")
    def history(self,uid):
        with self.lock:return [self.order_view(r) for r in self.db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY created DESC LIMIT 30",(uid,))]
    def cancel(self,uid,order_id):
        with self.transaction() as db:
            row=db.execute("SELECT * FROM orders WHERE id=? AND user_id=?",(order_id,uid)).fetchone()
            if not row:return error("NOT_FOUND","Order not found")
            o=self.order_view(row)
            if o["status"] not in ("PLACED","ACCEPTED"):return error("CANNOT_CANCEL","Only placed or accepted orders can be cancelled")
            db.execute("UPDATE orders SET cancelled=1 WHERE id=? AND user_id=?",(order_id,uid));return {**o,"status":"CANCELLED"}
