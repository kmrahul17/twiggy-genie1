"""Run against a locally launched server: python tests/browser_smoke.py."""
import os, subprocess, tempfile, time, socket, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
base=f"http://127.0.0.1:{port}"
with tempfile.TemporaryDirectory() as temp:
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env={**os.environ,"TWIGGY_DB":temp+"/browser.sqlite","PUBLIC_URL":base,"GROQ_API_KEY":""},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH","/usr/bin/chromium"),headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1440,"height":900})
            errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
            for _ in range(30):
                try:page.goto(base,timeout=1000);break
                except Exception:time.sleep(.2)
            page.locator("#health").get_by_text("System online",exact=True).wait_for(timeout=10000)
            page.locator("#budget").fill("1000")
            page.locator('#allergens input[value="peanut"]').check()
            page.locator("#start").click()
            page.locator("#workspace").wait_for(state="visible")
            page.locator("#message").fill("something spicy vegetarian under 300")
            page.locator("#send").click()
            page.locator("#confirmActions").wait_for(state="visible",timeout=15000)
            assert page.locator("#cartCount").inner_text()=="1"
            assert page.locator(".trace-row").count()>=3
            page.locator("#confirmYes").click()
            page.locator("#tracking").wait_for(state="visible",timeout=10000)
            assert page.locator("#cartCount").inner_text()=="0"
            page.locator("#ordersBtn").click()
            page.locator(".history-row").wait_for()
            page.locator("#closeModal").click()
            page.locator("#profileBtn").click()
            page.locator("#modalBody form .primary").click()
            assert not errors,errors
            page.set_viewport_size({"width":390,"height":844})
            assert page.locator("#message").is_visible()
            print("PASS: Chromium demo onboarding, chat, real MCP trace, preview, confirmation, cart, tracking, history, profile, mobile composer.")
            browser.close()
    finally:proc.terminate();proc.wait(timeout=10)
