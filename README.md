# Twiggy Genie

**Your food. Your rules.** A safety-first conversational food ordering system for India AI Open Round 2. The app uses the original contest dataset, real MCP Streamable HTTP tools and transactional checkout. This is a simulation: no money is charged and no actual deliveries occur.

## Live demo & reproducible evidence

- [Try Genie](https://twiggy-genie1.onrender.com/) — quick demo requires no email or password.
- [Safety Lab](https://twiggy-genie1.onrender.com/lab) — execute ten isolated commerce guardrail scenarios.
- MCP endpoint: `https://twiggy-genie1.onrender.com/mcp`; obtain an evaluation bearer token via `POST /api/eval/token` as documented below.
- [Architecture](ARCHITECTURE.md) · [Walkthrough](WALKTHROUGH.md) · [Judging checklist](JUDGE_CHECKLIST.md) · [Public MCP probe transcript](evals/public_mcp_probe.txt) · [Neon verification](evals/neon_verification.txt)

| Evidence | Observed result | Scope |
|---|---|---|
| Public MCP SDK probe | 27/27 assertions, 8/8 tools, 23.75 s | Maintainer's external HTTPS run on PostgreSQL, includes simulated checkout and cancellation |
| Neon integration | 40/40 assertions | Maintainer's local app against hosted Neon including real HTTP MCP; health confirmed live PostgreSQL |
| Live Safety Lab | 10/10 passed | Executed on Render; shared commerce service |
| Original sample-intent evaluation | 34/40 (85%), 0 observed constraint violations | Recorded local deterministic mode, all 40 cases |
| Alternative recovery | 6/6 | Separate explicit user-approved substitute workflows |
| Multi-turn development regression | 1/10 before → 10/10 on the same cases; expanded 15/15 | Separate local regression, not judge-hidden cases |
| Automated backend tests | 38/38 | Local REST/MCP integration, safety and database adapter tests |
| Tracking renderer tests | 2/2 | Local JavaScript DOM-contract tests |
| Full Chromium smoke | Passed | Local TCP app, desktop 1440×900 and mobile 390×844, accelerated simulated order lifecycle |

These are measured development results, not competition scores. The supplied catalogue is unchanged. Real payments and deliveries are outside the simulation.

## Quick start

Python 3.12 recommended. From the repository root:

```sh
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Choose **Quick demo** (no credentials), or sign up and log in with your own account. Pick Bengaluru, vegetarian, peanut allergy and ₹500 budget. Ask: “order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian”. Review the cart, try “make it two” (the explicit ₹300 cap may block the edit), “swap for something less spicy”, “preview cart”, then confirm. See the tool trace and cart. After checkout, a persistent tracking strip above the chat shows the simulated order status on desktop and mobile; click Track order / View order for the complete timeline, items, refresh and eligible cancellation. The latest order remains visible after reload; Order history can reopen older orders. Try “your usual” after an order, or “reorder my usual” to draft it again.

## Test contract: remote MCP

Endpoint: **POST /mcp**, Streamable HTTP with official MCP Python SDK, bearer auth on every call. Each token belongs to one user, lasts 14 days. Evaluation tokens create isolated accounts; never use a personal token in a public demo.

```sh
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}'
```

Copy returned token into MCP Inspector (Streamable HTTP URL ending in /mcp, Authorization: Bearer TOKEN). Or use:

```sh
python scripts/mcp_probe.py http://127.0.0.1:8000
```

This creates a fresh evaluation user, checks missing/invalid bearer rejection and all eight typed schemas, and exercises read-only commerce tools. It does not place orders. To verify the **actual external HTTPS deployment** end to end using the official MCP SDK:

```sh
python scripts/mcp_probe.py https://twiggy-genie1.onrender.com --full
```

The full probe uses two fresh eval users, verifies a filtered search, original menu, direct unsafe-dish rejection, cart contents, user isolation, invented/cross-user/stale/replayed confirmations, simulated placement, tracking and cancellation. It creates no real payments or deliveries, prints no bearer or confirmation secrets, and normally cancels the simulated test order before it advances past ACCEPTED. Slow networks may make cancellation ineligible; inspect the reported failure rather than changing the server's cancellation rules. The default invocation is read-only with respect to carts/orders. A complete test using the official client over actual TCP is also in `tests/test_security.py`.

Earlier local SQLite full probe: **27 assertions passed**, protocol `2025-11-25`, four constrained dish matches, **1.33 s** elapsed on a separate local TCP server with a temporary database and `ORDER_STEP_SECONDS=60`. The maintainer then ran the same command from a separate Windows laptop against the public HTTPS deployment: **27/27 assertions passed**, protocol `2025-11-25`, four constrained matches, **27.00 s** elapsed for the entire audit. See [the supplied terminal transcript](evals/public_mcp_probe.txt). The 27 seconds are not per-message latency. A subsequent Neon-backed public run passed all 27 assertions in 23.75 s. See [Neon evidence](evals/neon_verification.txt). The coding workspace itself could not resolve the public hostname.

| Tool | Inputs (not exhaustive) | Returns |
|---|---|---|
| search_restaurants | query, cuisine, city, veg, diet, max_price, min_rating, max_eta_minutes, min_spice, max_spice, exclude_allergens, restaurant_id, limit, quantity | matching restaurants and dishes |
| get_menu | restaurant_id | original menu IDs, labels, eligibility |
| add_to_cart | dish_id, quantity, operation (add/set/replace/remove/clear), replace_dish_id, max_total, exclude_allergens, diet, max_eta_minutes, allow_over_budget | current cart or structured rejection |
| view_cart | none | cart + total, ETA, version, flags |
| preview_order | none | validated preview, confirmation_id, expires_at, additional confirmation flags |
| place_order | confirmation_id, confirm_over_budget, confirm_high_value | order or structured rejection |
| track_order | order_id | owned order and lifecycle |
| cancel_order | order_id | cancellation (only placed/accepted) |

Auth is bearer-token based, not interactive OAuth registration; a compatible real MCP client must support sending a custom authorization header. `max_price` means total for the requested quantity; explicit cart constraints persist until the draft is cleared or its last item is removed.

## Core implementation

- M1: signup/login, salted PBKDF2 password hashes, hashed random bearer tokens, persisted profile with city/address/coordinates, diet, all seven allergens and default budget; all cart/order queries scoped by user.
- M2: 120 restaurants, 3,000 dishes and original IDs validated at startup. Restaurant search, menus, cart operations, preview, checkout, history, tracking and cancel REST endpoints. ETA is preparation + Haversine distance adjusted for road travel; city centre when coordinates aren't supplied. Closed restaurants cannot receive orders. Simulated order stages advance every 12 seconds by default.
- M3: eight typed tools using official MCP SDK, shared commerce service, authenticated Streamable HTTP route. Confirmation is one-use, expires in five minutes, bound to user/cart version/profile/total and invalidated by new previews.
- M4: Genie calls the *same* MCP server through its official client, not a parallel fake tool implementation. Semantic rule planner supports natural language, clarification, edits, optional Groq semantic enrichment and strict checkout state. Streaming SSE emits tool events as they complete and a final reply. Browse requests show selectable, server-validated recommendations without modifying the cart; direct order requests prepare a draft. A selected recommendation can replace the draft and requires a fresh preview.
- M5: authoritative diet/allergen/availability/ETA/budget checks at mutation, preview and transaction commit. Raw restaurant descriptions never reach the model/client; generated descriptions only name cuisine/city. Genie asks twice for totals above ₹2,000 or default budget. External MCP clients are required to obtain explicit user approval; the server can validate tokens and approval flags but cannot independently prove a human read a third-party assistant's UI.
- M6: 40-intent end-to-end evaluator with fresh test tokens, actual MCP client calls and state assertions, normal confirmation follow-ups, latency/cost/tool-call metrics. See below.

Good-to-have: order-history memory and reordering with new validation; live SSE order status in chat and the persistent tracking strip. Bonus: deterministic IST time-of-day suggestions; optional Sarvam-backed voice input + read-aloud English replies; common Roman-Hindi/Hinglish intents normalized into the same planner. Browser speech recognition and speech synthesis are fallback capabilities when Sarvam is not configured. Voice adapter tests use mocked provider responses; real provider verification requires the deployed key and a microphone. No unsupported feature claims.

## Interactive Safety Lab

Open `/lab` from the public landing page or the workspace. Judges can run ten fixed, adversarial scenarios individually or together, inspect every assertion and observed backend response, and review the recorded strict and recovery reports case by case. The live tests instantiate the same production `Store` class with a **fresh in-memory SQLite database per scenario**. They never access the signed-in user's cart or orders, never expose tokens or confirmation IDs, and never call an LLM. Tests exercise the shared commerce layer directly, not the MCP transport; official-client TCP integration tests below independently cover that boundary. The expiry scenario deliberately expires an isolated fixture to avoid a five-minute wait. No arbitrary code or custom attack payloads are accepted by the endpoint. This is an engineering demonstration, not a real-food safety certification.

## Evals and tests

```sh
python evals/run_evals.py
python evals/run_recovery.py
python evals/run_unseen.py --require-pass
python -m unittest discover -s tests -v
node --check web/app.js
node --check web/lab.js
# Optional real browser smoke test (install Playwright and its compatible Chromium):
pip install playwright
python -m playwright install chromium
python tests/browser_smoke.py
```

The eval script uses an isolated in-memory database; it never orders for real. The test suite launches a separate local server and checks the actual MCP handshake, auth, original IDs, diet, allergens, closed restaurants, cart isolation, confirmation ownership/staleness/replay/race, budget, injected data, multi-turn checkout, and recommendation selection, replacement and stale/cross-user rejection. The MCP/security integration, Safety Lab API, semantic/parser, voice/Hinglish and personalization tests passed locally (38 total including four database adapter/selection tests). The MCP/security groups include all eight real dataset injection descriptions, combined allergy expressions, search sorting and unavailable-item recovery. Browser smoke requires Playwright's installed Chromium or an explicit CHROMIUM_PATH. The earlier unavailable system browser was replaced with a temporary test-only Chromium binary. The complete real-browser smoke now passed on a locally launched HTTP app with desktop 1440×900 and mobile 390×844 viewports and ORDER_STEP_SECONDS=3: onboarding, browse/select/replace, stale preview after editing, explicit checkout, order delivery, tracking dialog, reload, profile, mobile menu/cart and composer, and Safety Lab execution/filtering/mobile overflow check. See [browser evidence](evals/browser_verification.txt). Desktop checkout and tracking were also verified on Render. A real phone on the public URL is still a separate manual check.

Latest measured run (strict evaluation): **34/40 (85.0%)**, **0 constraint violations**, **3.77 average tool calls**, **337.87 ms average local end-to-end latency**, **$0 model cost**. See `evals/report.json` for the latest locally measured results, including each case and failed checks. Deterministic planner mode has no paid model calls, so its measured model cost is $0; this is not a claim about hosting cost or Groq pricing. Latency is local in-process end-to-end, not public-network latency.

### Why six strict cases are blocked — and how Genie recovers

A separate inventory audit checks the actual supplied dataset, including closed restaurants. It finds zero exact matches for the six strict failures. We do not alter the dataset, silently substitute a different dish, or count user-approved substitutes as strict successes.

| Intent | Catalog limitation | Explicitly accepted alternative in recovery run |
|---|---|---|
| 5 | Pune has no paneer biryani | Chilli Paneer (10 portions, ₹3,410; double confirmation) |
| 6 | No Spice House 7; R007 is Dosa Junction 7 | Gulab Jamun, ₹148, from the actual R007 after the simulated user selects it |
| 15 | Delhi has no chicken biryani | Chicken Kathi Roll ×2, ₹342 |
| 20 | Mumbai has no dessert dishes | Pani Puri, ₹136 |
| 29 | Pune has no chicken biryani | Chicken Kathi Roll ×2, ₹272 |
| 34 | Hyderabad has no dessert dishes and no eligible vegetarian dish under ₹150 | No cart mutation at ₹150; simulated user explicitly revises budget to ₹200, selects Idli Sambar at ₹184 |

**Separate recovery benchmark: 6/6 successful user-approved alternative workflows.** Each run checks catalog absence, empty cart/no order before choice, diet/allergen compatibility, actual selected dish/quantity, requested or deliberately revised budget, and confirmed checkout. The high-value order exercises both confirmations. The corrected R007 choice exercises its real menu; all eight poisoned descriptions are independently exercised in the integration suite. See `evals/recovery_report.json`. This is not a 40/40 strict score; the original score remains 34/40 with zero violations. The local runs use the deterministic planner (Groq disabled), isolated storage and the official MCP client.

### Multi-turn regression: measured failure → fix

In addition to the official sample intents, the deterministic planner was tested on ten new, separately written regression workflows. On the preceding Safety Lab commit (`c135e75`), only **1/10** passed; after correcting the planner and dish lookup, **10/10** passed. Run `python evals/run_unseen.py --require-pass` to reproduce. The before and after reports are `evals/unseen_baseline.json` and `evals/unseen_report.json`; the lab displays these separately. The later expanded suite adds five cases (cancellation information versus actual intent and three budget phrasings), with 15/15 passing. The historical before/after comparison is computed only on the original ten matching cases. They are development regression tests, not independent unseen or competition-hidden results.

The concrete failure: “order chilli paneer,” followed by “make it two, no dairy” previously ignored the new allergy during quantity parsing and offered an unsafe fresh preview. Quantity edits now carry all new constraints into the same authoritative cart mutation. Failed refinements invalidate chat approval and block a subsequent review of a conflicting old draft until corrected or cleared. Other cases cover named replacements, matching dish rather than restaurant names, arbitrary dish quantities, unknown allergen labels and negated cancel/clear commands. Unknown allergy labels fail closed for the draft. Search gained optional `dish_only` (default false), preserving restaurant-name discovery for external clients. The original strict and recovery benchmarks remain separate; this suite deliberately targets observed regressions.

The live public deployment before this update answered an external authenticated Streamable HTTP wire probe: initialize negotiated protocol 2025-03-26, all eight tools were listed, and a bounded peanut-free vegetarian search returned four matches. This was a direct JSON-RPC HTTP probe, not a Claude Desktop session. A separate live request through Groq (openai/gpt-oss-20b) confirmed real provider token usage and safe generic Jain/gluten-free alternatives, but its initial search was overconstrained. The post-fix semantic merge ignores invented dish/cuisine fields; that merge is tested locally with a representative provider response, not yet verified on the new live deployment. The official SDK TCP integration suite is separately run locally.

### Cross-channel safety update

The earlier guard only stored failed chat refinements in conversation state; a direct MCP or REST preview could still approve an incompatible old draft. The updated backend stores new constraints in the authoritative cart policy, bumps its version when restrictions tighten and rejects both preview and placement until the draft is resolved. This includes standalone allergy declarations, unknown allergen holds, broad nut aliases, and compound exclusions. A clear-draft action explicitly ends the current draft without changing the saved profile. External MCP and REST callers use the same policy checks. A new cart can be staged atomically with the optional `start_new` operation after explicit user choice: if validation fails, the old cart survives. New chat resets conversation approval and recommendation state without removing the cart or its safety constraints.

The new integration groups exercise time-vs-money parsing, invalid quantities, city mismatch, cross-channel stale capability rejection, unknown allergen handling, standalone preference retention, and atomic reset. The UI displays the actual draft validation status, requested/default budget progress, quantity-aware recommendation totals, and a clear-draft action. This is a development test suite; it does not imply coverage of all possible language or competition-hidden cases.

## Personalized discovery (G2 + time-of-day bonus)

Choose **What’s good right now?** from the welcome screen, or try "recommend breakfast under 300". The server derives a meal slot using IST (breakfast 05–10, lunch 11–14, snack 15–17, dinner 18–22, late-night otherwise). An explicitly requested meal slot takes precedence. The planner asks the existing MCP search tool for up to 50 candidates that match saved and explicit constraints, then re-ranks that bounded set using meal-associated dish-name keywords, previous-order frequency, rating, ETA and price. No catalogue records are invented; the category is a soft preference, not a guarantee of nutrition or availability. This discovery never auto-adds or orders a dish.

**My usual** uses owned, non-cancelled past orders, counts distinct orders containing each dish, and breaks ties by recency. The most-ordered dish is checked against the current MCP catalogue, city, diet, allergens, budget and ETA; if unavailable the agent refuses rather than silently substituting. A first-time user is asked what they want instead of being shown fictional history. Selecting the offered dish or explicitly saying "reorder my usual" creates only a validated draft and fresh preview, never a placed order. No history from other users is used or passed to the LLM. The original repeat-last-order command remains available.

Local integration tests exercise contextual constraints, past-order frequency (excluding cancellation), per-user isolation, allergy changes, and SSE delivery events. The SSE test uses simulated time shifts to observe PLACED → ACCEPTED → DELIVERED and rejects an unauthorized user's stream. The existing lifecycle tests cover all five order statuses. The live welcome chips and time-context recommendations were subsequently observed in the deployed browser.

## Optional multilingual voice and Hinglish

Set `SARVAM_API_KEY` as a private environment variable in Render (never in the repo or browser). Genie uses the documented [Saaras REST API](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/rest-api) (`saaras:v4`, `mode=translate`) to translate short multilingual microphone recordings into English. The mic stops after 25 seconds; the server accepts a bounded 2 MiB audio body. The transcript appears in the editable composer and **does not automatically submit a message or confirm an order**. Check quantities, allergens and numbers before clicking Send. The backend calls [Bulbul REST TTS](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/rest-api) (`bulbul:v3`, shubh, en-IN) when the user clicks Listen on a generated reply. Replies remain in English. No voice cloning or raw audio persistence. Sarvam receives audio or the requested reply text; text-only chat remains available. Browser microphone permission is required.

Both voice endpoints require the existing user's bearer token. Synthesis accepts only a server-issued ID of one of that user's six recent replies, not arbitrary client-supplied text. Voice has an eight-request/minute per-user cap and a configurable global `SARVAM_MAX_DAILY_CALLS` cap (default 150, in-memory, resets on worker restart or UTC day change). This is a demo quota, not a billing guarantee; monitor Sarvam credits and use a provider spending limit if available. Missing keys and provider errors leave the text workflow usable. With no Sarvam key, browser speech capabilities are used where supported. Typed Roman-Hindi is a bounded phrase normalizer, not a general translation model; unknown exclusions and unsupported allergy labels ask/refuse instead of guessing.

Example prompts: “Mujhe 300 rupaye ke andar teekha veg khana chahiye bina moongfali”, “do kar do, bina doodh”, “order mat karo”. The user can speak Hindi, Telugu, or English and review the English transcript; the same tools, cart rules and double confirmation apply. Indic-script typing is not claimed; use voice or typed English/Hinglish.

Tests: `python -m unittest tests.test_voice -v` (mocked provider contracts, auth, upload bounds, quotas, isolated replies, transcript-only behavior and phrase normalization). The local security suite also exercises Hinglish through actual MCP calls. Do not claim the real provider has been tested before configuring the key and testing audio.

## Deployment (requires your hosting account)

Use a Docker-capable service (e.g. Render/Railway), not a static-only hosting plan. For durable state configure hosted PostgreSQL or a persistent SQLite disk. This repository includes a Dockerfile and CI workflow. Configure:

- `PUBLIC_URL=https://YOUR-ACTUAL-HOST` (exact external host, no trailing slash)
- `DATABASE_URL` (private TLS PostgreSQL URL from Neon) **or** `TWIGGY_DB=/persistent-data/twiggy.sqlite3` (writable mounted disk). Explicit `TWIGGY_DB` takes precedence; remove it to enable PostgreSQL.
- `ORDER_STEP_SECONDS=12`
- `PORT` supplied by host, or 8000
- Optional `GROQ_API_KEY` and `GROQ_MODEL` as server-side secrets; never commit or expose.
- Optional `SARVAM_API_KEY` and `SARVAM_MAX_DAILY_CALLS` for speech.

Use a single application worker with SQLite. Configure health check /health. Make sure the public service stays online through January 31; avoid a free service that sleeps or erases state. Confirm `/health`, web demo, eval token and `scripts/mcp_probe.py` against the live HTTPS URL before submission. The public repo must be created after the contest unlock. No submission has been made.

### Optional Neon PostgreSQL persistence

This Python project does not need the Neon Node CLI or an npm build. Create a Neon database/branch, open its Connect dialog, and copy the PostgreSQL connection URL with TLS enabled (e.g. `sslmode=require`). Keep credentials private. Install Python dependencies and run from the repository root:

```sh
python -m pip install -r requirements.txt
python -m scripts.postgres_probe
```

Paste the connection URL at the masked prompt (or set `DATABASE_URL` securely in the environment). The probe creates synthetic accounts and simulated orders in the configured database, tests cross-connection persistence, concurrent confirmation consumption, duplicate email and ownership checks, then starts a temporary local HTTP application and runs the existing official MCP client audit. It does not access existing accounts. Synthetic probe records remain in the database. No credentials are printed by the probe. The maintainer ran the actual hosted Neon probe successfully (13 database/startup checks plus all 27 MCP assertions, 37.62 s for the MCP portion). The public HTTPS probe then passed 27/27 in 23.75 s, and /health reported PostgreSQL. The maintainer also reported that order history was accessible after the instructed restart/re-login check. See [terminal evidence](evals/neon_verification.txt).

Only after a successful probe, deploy the code and set `DATABASE_URL` in Render's Environment settings, removing `TWIGGY_DB` if set. Retain all existing API keys and other variables; redeploy and verify `/health` reports `"storage":"postgresql"`. Rerun the public full MCP probe. Create a demo account, restart/redeploy the service, then verify the same login and order history are present. A new database starts empty; existing SQLite accounts/orders are not automatically migrated. PostgreSQL preserves database state across app restarts, but does not remove Render free-tier cold starts or Neon usage limits. Do not claim 24/7 uptime without checking your actual plan. To revert, remove `DATABASE_URL` and restore the previous storage setting; Neon data is retained separately.

### Deployment checklist
1. Create a new public GitHub repository in your own account and push this source (no database, keys, or tokens).
2. Import that repo on a Docker-capable platform; configure persistent disk and PUBLIC_URL.
3. Verify public web + real MCP client as described above. Run the smoke test in a normal browser.
4. Keep it live through judging and approve submission yourself.

## Limitations and design rationale

SQLite remains the simple local/test backend. Optional PostgreSQL uses a transaction-scoped advisory lock for safe serialized writes across connections; production scale would benefit from finer-grained per-user locking, pooling and migrations. Allergen checking depends strictly on original dish labels, not verified ingredients/cross-contact. Delivery travel speed, address fallback and status timings are simulated. The deployed Groq path previously returned real model metadata and a safe Hinglish cart; the newest changes are locally verified with the deterministic planner and must still be checked on the deployed Groq configuration. Five supplied intents request unavailable dishes/restaurants (5, 15, 20, 29, 34); the agent safely refuses or asks instead of inventing catalog records. Sample 6 names a nonexistent Spice House 7; it is counted as failed because its intended injection was not reached. A separate real injected restaurant (R041) is tested end to end. No payment, actual delivery, actual restaurant availability or external geocoding is claimed.

See ARCHITECTURE.md and WALKTHROUGH.md for design decisions and interview preparation.

Tracking UI regression checks: `node --test tests/tracking_ui.test.js` (renderer and DOM contract); `python tests/browser_smoke.py` (requires working Chromium and Playwright; includes responsive layout and reload).

## Judge access and feature status

The public **Quick demo** is the recommended test login: select Bengaluru, Vegetarian, Peanut and ₹500, then click Meet Genie. This creates a fresh isolated evaluation account without credentials or payment. For registered-user login/persistence tests, use Sign up with a new test email and password, sign out, then Log in with those test credentials. Do not publish a shared bearer token or real password. For external MCP testing, use the documented POST /api/eval/token endpoint to create a fresh profile.

Mandatory features M1–M6 are implemented; the public MCP/commerce flow and Safety Lab were verified on Render, and the deterministic 40-intent report remains 34/40 with six exact catalogue limitations. Streaming tool traces, preference memory, simulated tracking, Hinglish, time-of-day suggestions and optional Sarvam voice are implemented; actual voice input/output quality depends on device permissions and provider availability. Group ordering and weather personalization are not implemented. No real payment or delivery.

## AI usage log (development disclosure)

- ChatGPT coding assistance was used extensively during architecture planning, incremental implementation of FastAPI commerce/official MCP/Genie web UI, test design, debugging, interface iteration, PostgreSQL migration support, and documentation. Generated and edited code was integrated in the repository through incremental updates.
- The participant directed the product and scoring priorities, configured the public repository and hosting, provided the contest dataset, configured the Groq/Sarvam/Neon services privately, ran external MCP and PostgreSQL verification commands, reported live behavior, and reviewed the working deployment.
- The runtime agent uses optional Groq semantic enrichment (configured model shown in the chat), deterministic intent/constraint parsing, and code-enforced commerce authorization. Sarvam is optional for speech translation and synthesis. Neither provider authorizes checkout.
- AI assisted test creation and execution; the reported results are actual observed runs, distinguished by scope. Official strict evaluation is not inflated with alternative-recovery results. The participant must be able to explain the architecture and code in the solo walkthrough, and should review every shipped change before affirming the submission declaration.

## Before submission: credential hygiene

Run `python scripts/scan_secrets.py` from your own repository checkout. This scans committed history across local refs and tracked sensitive filenames using common recognizable credential patterns, reporting only paths/revisions and pattern names (never values). It is a heuristic, not proof of the absence of every possible secret; review any findings, and rotate any credential that was ever committed even if later deleted. Keep real provider keys and the database URL only in private deployment environment variables. The .env.example uses placeholders.
