"""Run against a locally launched server: python tests/browser_smoke.py."""
import os, subprocess, tempfile, time, socket, sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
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
            expect(page.locator("#health")).to_have_text("System online",timeout=10000)
            page.wait_for_function("document.querySelector('.food-hero img').complete && document.querySelector('.food-hero img').naturalWidth > 0")
            page.locator("#budget").fill("1000")
            page.locator('#allergens input[value="peanut"]').check()
            page.locator("#start").click()
            page.locator("#workspace").wait_for(state="visible")
            expect(page.locator("#cartCount")).to_be_hidden()
            expect(page.locator(".empty strong")).to_have_text("Your cart is empty")
            page.locator(".empty-action").click()
            expect(page.locator("#message")).to_be_focused()
            page.get_by_role("button",name="Something spicy under ₹300",exact=False).click()
            expect(page.locator(".dish-choice").first).to_be_enabled(timeout=15000)
            expect(page.locator("#cartCount")).to_be_hidden()
            page.locator(".dish-choice").first.click()
            expect(page.locator("#confirmActions")).to_be_visible(timeout=15000)
            expect(page.locator(".dish-choice").nth(1)).to_be_enabled(timeout=15000)
            page.locator(".dish-choice").nth(1).click()
            page.locator("#confirmActions").wait_for(state="visible",timeout=15000)
            assert page.locator("#cartCount").inner_text()=="1"
            expect(page.locator(".dish-choice").first).to_be_enabled(timeout=15000)
            page.locator(".dish-choice").first.click()
            expect(page.locator("#confirmActions")).to_be_visible(timeout=15000)
            expect(page.locator(".dish.chosen")).to_have_count(1)
            assert page.locator(".trace-row").count()>=3
            page.get_by_role("button",name="Increase quantity of",exact=False).click()
            expect(page.locator("#cartCount")).to_have_text("2")
            expect(page.locator("#confirmActions")).to_be_hidden()
            expect(page.locator(".order-preview.stale")).to_be_visible()
            page.locator("#reviewCart").click()
            expect(page.locator("#confirmActions")).to_be_visible(timeout=15000)
            expect(page.locator(".order-preview:not(.stale)")).to_contain_text("2 ×")
            page.locator("#confirmNo").click()
            expect(page.locator("#send")).to_be_enabled(timeout=15000)
            page.locator("#message").fill("preview my cart")
            page.locator("#send").click()
            expect(page.locator("#confirmActions")).to_be_visible(timeout=15000)
            page.locator("#confirmYes").click()
            page.locator("#tracking").wait_for(state="visible",timeout=10000)
            expect(page.locator("#cartCount")).to_be_hidden()
            expect(page.locator(".empty-hint")).to_contain_text("tracking")
            page.locator("#ordersBtn").click()
            page.locator(".history-row").wait_for()
            page.locator("#closeModal").click()
            page.locator("#profileBtn").click()
            page.locator("#modalBody form .primary").click()
            assert not errors,errors
            page.set_viewport_size({"width":390,"height":844})
            assert page.locator("#message").is_visible()
            page.locator("#mobileMenu").click()
            assert page.locator("#sidebar").get_attribute("class").find("drawer-open") >= 0
            page.keyboard.press("Escape")
            page.locator("#mobileCart").click()
            assert "drawer-open" in page.locator("#cartPanel").get_attribute("class")
            page.locator("#closeCart").click()
            assert "drawer-open" not in page.locator("#cartPanel").get_attribute("class")
            print("PASS: Chromium demo onboarding, chat, real MCP trace, preview, confirmation, cart, tracking, history, profile, mobile composer.")
            browser.close()
    finally:proc.terminate();proc.wait(timeout=10)
