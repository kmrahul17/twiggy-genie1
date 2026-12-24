"""Non-mutating remote MCP probe with a fresh test user."""
import asyncio, sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
async def main():
    base=(sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8000").rstrip("/")
    async with httpx.AsyncClient(trust_env=False,timeout=20) as http:
        response=await http.post(base+"/api/eval/token",json={"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500})
        response.raise_for_status()
        http.headers["Authorization"]="Bearer "+response.json()["token"]
        async with streamable_http_client(base+"/mcp",http_client=http) as (read,write,_):
            async with ClientSession(read,write) as s:
                await s.initialize()
                tools=await s.list_tools()
                print("Tools:",", ".join(t.name for t in tools.tools))
                assert len(tools.tools)==8
                result=await s.call_tool("search_restaurants",{"max_price":300,"max_eta_minutes":30,"min_spice":3})
                assert not result.isError and result.structuredContent["ok"]
                print("Matching dishes:",result.structuredContent["match_count"])
if __name__=="__main__":asyncio.run(main())
