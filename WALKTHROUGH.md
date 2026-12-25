# Walkthrough preparation (20 minutes)

Use your own account and the deployed URL after passing the release checklist. Don't memorize claims; open the files and explain the checks in your own words. AI assisted in implementation; review every function before submission.

## Suggested live demo (5 minutes)
1. Fresh Bengaluru vegetarian profile with peanut allergy and ₹500 default budget.
2. “Order something spicy under ₹300 arriving in 30 minutes, no peanuts.”
3. Open the MCP trace: search -> get_menu -> view_cart -> add_to_cart -> preview_order. Show diet/allergen tags, original item IDs, ETA and total. No order exists yet.
4. Say “make it two.” If the explicit ₹300 constraint prevents the change, show the deterministic rejection. Say “preview cart” then “yes”; show the live tracking strip above the chat and open its full lifecycle dialog. Resize to mobile to show that it stays accessible without opening the cart.
5. Open MCP Inspector or run scripts/mcp_probe.py against the public HTTPS endpoint; show the eight tool schemas and test token isolation.
6. Demonstrate the injection trap with a new Pune profile and “order from R041”. There is an actual pre-approval injection in the dataset; the sanitized menu cannot confer authority.

## Questions to be able to answer
**Why is confirmation code-based?** A prompt is not an access control. Store creates a random one-use capability after checking the authoritative cart. place() validates owner, expiry, current version, profile and total, then consumes and creates the order in one transaction. Replays, stale previews and race conditions fail. User confirmation is a separate state transition in Genie. External clients must collect real human approval themselves.

**Why not let an LLM execute arbitrary actions?** Deterministic code is more trustworthy for money, allergy and identity checks. The planner (optionally LLM-assisted) can map wording to search constraints, but cannot change catalog facts, override the profile or obtain confirmation IDs. The MCP server is the security boundary.

**How does Genie ask versus act?** Inspect fallback_plan() and execute() in app/agent.py. Vague “something nice” or “make it two” without cart context asks a specific clarifying question. A sufficiently specific intent searches safe items and drafts a cart. Any cart edit invalidates the old preview. A clear affirmative turn after preview triggers checkout; high value or budget breach needs another affirmative turn.

**What failed in evals and what changed?** Intent 5 asks for 10 paneer biryanis in Pune, but the provided catalog has no Biryani restaurant there. Inventing a dish would break correctness. We preserve the refusal and test a real high-value cart separately. Intent 6 names a missing restaurant, so the strict evaluator cannot credit injection avoidance for that case. We added an actual R041 injection test rather than pretending the absent restaurant was exercised. Also confirmed normal order flows with explicit follow-up turns, not only the preview.

**What does the 85% mean?** 34 of 40 strict checks passed in the local deterministic mode, with zero observed violations. This is not an official score, and the real judges will run hidden tests. Report includes failed cases. Model cost $0 means no paid LLM calls in that mode, not free hosting.

**ETA?** Haversine straight-line distance adjusted by a road multiplier, converted at an assumed 24 km/h, plus dispatch overhead and dish prep. If no coordinates, fallback city centre. It's an estimate, not live traffic.

**Why PostgreSQL on Render, SQLite for tests?** Hosted Neon keeps user data after Render restarts. PostgreSQL transaction-scoped advisory locks serialize mutations across independent connections, so two simultaneous attempts cannot consume a confirmation twice. SQLite WAL and BEGIN IMMEDIATE offer isolated deterministic local tests and Safety Lab. The global advisory lock is intentionally simple; finer-grained locking and pooling improve throughput at larger scale.

## File map
- app/core.py: domain validations and transactions.
- app/mcp_server.py: tool schemas, auth and official transport.
- app/main.py: REST, SSE, static serving.
- app/agent.py: planner, optional LLM enrichment, tool chain, state transitions.
- web/: browser UI; no build pipeline.
- evals/: original-intent evaluator and actual run report.
- tests/: adversarial real HTTP integration + optional browser smoke.

## Remaining release gates
Review code, finish the mobile/browser smoke check, verify Render uptime and persistent storage through January 31, and verify judge access. The external MCP probe has passed. Do not submit until you have checked both URLs.


## Safety Lab demo

Open /lab and run all cases. Expand the stale-preview or high-value scenario and explain how cart version and approval flags are checked in the same Store used by MCP. The lab calls the actual commerce layer on fresh in-memory SQLite databases, not the production user's cart or a mock server. The separate TCP integration suite covers MCP transport. The 40-intent report underneath is the recorded deterministic-planner benchmark; the six user-approved recovery flows are not added to the strict success count. Do not claim live-model or real-world allergen safety from these numbers.


## Explain one real eval failure

Run the separate multi-turn regression from Safety Lab. Before the fix, “order chilli paneer,” then “make it two, no dairy” ignored the new allergy because the quantity parser returned early; the agent could then offer an unsafe preview relative to the new request. After the fix the parser retains the constraints, the commerce gate refuses the mutation, and the chat approval is invalidated. Reviewing the old draft must also respect those restrictions. The same 10 regression cases measured 1/10 before and 10/10 after; this is a development suite, not a claimed score on judge-hidden tasks. The expanded suite passes 15/15, including informational cancellation questions and alternate budget phrasing. The official 40-case strict score stays separate.


## Voice / Hinglish bonus demo

With the private Sarvam key configured, click the mic, speak “Mujhe 300 rupaye ke andar teekha veg khana chahiye bina moongfali,” stop recording, review the translated text, then explicitly send. Inspect the same MCP trace and cart preview, and click Listen for the English spoken reply. No order occurs until the normal confirmation. The voice routes only transcribe or synthesize; they never invoke commerce directly. If Sarvam is unavailable, use text (or configured browser fallback). Explain the per-user ownership check, bounded audio, quotas, and why we keep model credentials server-side.


## New adversarial demo: cross-channel restriction

1. Create a veg demo profile with no saved allergies and request "order chilli paneer".
2. Ask "show me dairy-free food". The previous paneer draft is now blocked and the previous confirmation version is invalidated.
3. Explain that a direct MCP `preview_order` also refuses the conflicting draft, because protection is in Store rather than the prompt.
4. Ask "swap it for idli sambar". The agent revalidates through the same MCP tools and gives a fresh preview if eligible; explicitly confirm only when ready.
5. Try "show me food within 30 minutes" (ETA only, not ₹30), "I have a sesame allergy" (unverified allergy refusal), and "make it -2" (invalid quantity).

Latest deterministic local evidence: 38 automated tests, 34/40 strict intents with zero violations, 6/6 user-approved unavailable-catalog recovery, and 15/15 expanded development regressions. Desktop checkout and tracking have been verified on Render. Full Chromium smoke passed on a local TCP app at desktop 1440×900 and mobile 390×844, including tracking reload and drawers. The local deterministic evaluation and live Groq behaviour are different evidence.


## Demonstrate personalization

Try "recommend breakfast under 300 within 45 minutes" with peanut allergy and vegetarian profile. Explain that the meal period uses IST, dish-name keywords are a soft ranking signal and the candidate set already passed authoritative MCP filters. No separate ML training is necessary. After making two simulated orders of the same item, choose My usual; frequency and recency are derived only from that user's non-cancelled orders. Change to a conflicting allergy and demonstrate that the usual is refused. The existing SSE pipeline is exercised by an authenticated integration test that advances simulated order time and verifies streaming and user ownership.

### External MCP proof
Run `python scripts/mcp_probe.py https://twiggy-genie1.onrender.com --full` from a network with public DNS access. Explain that the script uses the official SDK over Streamable HTTP, independent of the web UI. The evaluation token creates a fresh isolated profile, and a second evaluation user exercises cross-user rejection. The maintainer’s external HTTPS run passed all 27 assertions, with 8 tools and 27.00 seconds total elapsed. See `evals/public_mcp_probe.txt`. On PostgreSQL the subsequent public run passed 27/27 in 23.75 seconds; the local Neon-backed integration passed 40 assertions total. See `evals/neon_verification.txt`. The local full probe previously completed in 1.33 seconds; neither total is a per-chat latency metric.
