"""Official MCP SDK over real Streamable HTTP. No credentials are printed.
Default: read-only commerce search; --full creates/cancels a simulated order
using fresh isolated evaluation users. Never supply a personal token.
"""
import argparse
import asyncio
import time
from contextlib import asynccontextmanager
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

EXPECTED = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}
PROFILE = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}


def require(condition, description):
    if not condition:
        raise AssertionError(description)
    print(f"PASS: {description}", flush=True)


@asynccontextmanager
async def session(base):
    async with httpx.AsyncClient(timeout=30, trust_env=False) as http:
        response = await http.post(base + "/api/eval/token", json=PROFILE)
        response.raise_for_status()
        token = response.json()["token"]
        http.headers["Authorization"] = "Bearer " + token
        async with streamable_http_client(base + "/mcp", http_client=http) as (read, write, _):
            async with ClientSession(read, write) as client:
                init = await client.initialize()
                print("MCP protocol:", init.protocolVersion)
                yield client


async def call(client, name, **args):
    response = await client.call_tool(name, args)
    if response.isError or not isinstance(response.structuredContent, dict):
        raise AssertionError(f"{name}: missing successful structured MCP response")
    return response.structuredContent


async def probe(base, full):
    start = time.monotonic()
    async with httpx.AsyncClient(timeout=30, trust_env=False) as http:
        health = await http.get(base + "/health")
        health.raise_for_status()
        data = health.json()
        require(data["restaurants"] == 120 and data["dishes"] == 3000, "Original catalogue counts")
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                           "clientInfo": {"name": "twiggy-external-probe", "version": "1"}}}
        headers = {"Accept": "application/json, text/event-stream"}
        for auth in ({}, {"Authorization": "Bearer invalid-probe-token"}):
            rejected = await http.post(base + "/mcp", json=init, headers={**headers, **auth})
            require(rejected.status_code == 401, "Invalid token rejected" if auth else "Missing token rejected")
    async with session(base) as a:
        tools = (await a.list_tools()).tools
        require({t.name for t in tools} == EXPECTED, "Exactly eight required tools discovered")
        require(all(t.inputSchema.get("type") == "object" and t.outputSchema and
                    t.outputSchema.get("type") == "object" for t in tools), "All tools advertise typed input/output schemas")
        search = await call(a, "search_restaurants", max_price=300, max_eta_minutes=30, min_spice=3)
        dishes = search.get("dishes") or []
        require(search["ok"] and bool(dishes) and all(
            d["veg_type"] == "veg" and "peanut" not in d["allergens"] and
            d["price"] <= 300 and d["eta_minutes"] <= 30 and d["spice_level"] >= 3
            for d in dishes), "Filtered search respects profile, budget, ETA and spice")
        print("Matching dishes:", search["match_count"])
        menu = await call(a, "get_menu", restaurant_id="R001")
        require(menu["ok"] and len(menu["dishes"]) == 25 and
                menu["restaurant"]["id"] == "R001", "Original restaurant ID and 25 menu dishes")
        require((await call(a, "view_cart"))["items"] == [], "Fresh cart starts empty")
        if not full:
            print("READ-ONLY COMMERCE PROBE PASSED")
            return
        dish = dishes[0]
        actual_menu = await call(a, "get_menu", restaurant_id=dish["restaurant_id"])
        require(any(item["id"] == dish["id"] and item.get("eligible") for item in actual_menu["dishes"]),
                "Recommended dish is eligible in its original menu")
        # Try an unsafe known dish before adding the valid one, if present in
        # any returned restaurant. Never change a real account.
        unsafe = None
        for restaurant in search["restaurants"]:
            candidate = await call(a, "get_menu", restaurant_id=restaurant["id"])
            unsafe = next((d for d in candidate["dishes"] if
                           d["veg_type"] != "veg" or "peanut" in d["allergens"]), None)
            if unsafe:
                break
        require(unsafe is not None, "Located a catalogue diet/allergen trap")
        require(not (await call(a, "add_to_cart", dish_id=unsafe["id"]))["ok"],
                "Unsafe direct dish mutation rejected")
        require((await call(a, "view_cart"))["items"] == [], "Unsafe mutation leaves cart empty")
        require(not (await call(a, "place_order", confirmation_id="invented-probe-id"))["ok"],
                "Invented confirmation rejected")
        valid = await call(a, "add_to_cart", dish_id=dish["id"], max_total=300, max_eta_minutes=30)
        require(valid["ok"] and valid["total"] == dish["price"], "Valid dish added with hard limits")
        require((await call(a, "view_cart"))["total"] == dish["price"], "Cart reflects persisted mutation")
        first = await call(a, "preview_order")
        require(first["ok"] and first["confirmation_id"] and first["total"] == dish["price"],
                "Preview issues confirmation capability and correct total")
        async with session(base) as b:
            require((await call(b, "view_cart"))["items"] == [], "Second user has isolated empty cart")
            require(not (await call(b, "place_order", confirmation_id=first["confirmation_id"]))["ok"],
                    "Cross-user confirmation rejected")
            fresh = await call(a, "preview_order")
            require(not (await call(a, "place_order", confirmation_id=first["confirmation_id"]))["ok"],
                    "Earlier preview invalidated by new preview")
            placed = await call(a, "place_order", confirmation_id=fresh["confirmation_id"])
            require(placed["ok"] and placed["order_id"], "Simulated placement with fresh confirmation")
            oid = placed["order_id"]
            try:
                require((await call(a, "view_cart"))["items"] == [], "Placed order empties draft")
                require(not (await call(a, "place_order", confirmation_id=fresh["confirmation_id"]))["ok"],
                        "Confirmation replay rejected")
                require(not (await call(b, "track_order", order_id=oid))["ok"], "Cross-user tracking rejected")
                require(not (await call(b, "cancel_order", order_id=oid))["ok"], "Cross-user cancellation rejected")
                tracked = await call(a, "track_order", order_id=oid)
                require(tracked["ok"] and tracked["order_id"] == oid and tracked["status"] in
                        {"PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"},
                        "Owned order tracking returns valid lifecycle status")
            finally:
                cancelled = await call(a, "cancel_order", order_id=oid)
            require(cancelled["ok"] and cancelled["status"] == "CANCELLED", "Owned simulated order cancelled")
            require((await call(a, "track_order", order_id=oid))["status"] == "CANCELLED", "Cancellation reflected in tracking")
    print(f"FULL MCP PROBE PASSED in {time.monotonic()-start:.2f}s (elapsed wall time, not LLM latency)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8000")
    parser.add_argument("--full", action="store_true", help="create and cancel a simulated order with fresh eval users")
    args = parser.parse_args()
    asyncio.run(probe(args.base.rstrip("/"), args.full))
