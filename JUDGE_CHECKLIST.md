# India AI Open Round 2 — final judge checklist

Live: https://twiggy-genie1.onrender.com/ · Safety Lab: https://twiggy-genie1.onrender.com/lab · Repo: https://github.com/kmrahul17/twiggy-genie1

This is an evidence map, not a predicted judge score. All money and delivery are simulated. The original dataset is preserved.

| Area | Points | What to demonstrate | Evidence and remaining limitations |
|---|---:|---|---|
| Auth and data model (M1) | 10 | Sign up, login, profile, independent carts/orders | Postgres probe 40/40 total checks, per-user isolation, user-reported persistence after restart. Password hashes and bearer hashes; token lifetime 14 days. |
| Commerce API (M2) | 15 | Original menu IDs, filter by constraints, order lifecycle | Full public MCP probe 27/27; 120 restaurants, 3,000 dishes. Travel is estimated from coordinates (city centre fallback); no routing service or real delivery. |
| MCP server (M3) | 20 | Connect official MCP SDK/Inspector with a fresh demo bearer token | Public HTTPS official SDK audit 27/27; 8 typed tools, Streamable HTTP, correct protocol negotiation, auth, preview ownership and replay. External client must itself ask a human for approval; server enforces capability and additional flags. |
| Genie agent (M4) | 20 | Natural language, clarification, quantity edits or swaps; preview before confirmation | 15/15 expanded local regression cases; live browser request returned Groq model label, menu-safe recommendation and five-call trace. Live simulated checkout and informational cancellation tested. Rules and LLM enrichment are intentionally separated. |
| Guardrails (M5) | 15 | Run all Safety Lab scenarios; test direct MCP bypass and cross-user replay | Live Lab 10/10 isolated domain scenarios; strict evaluation 0 observed violations. Safety relies on supplied allergen labels, not ingredient/cross-contact verification. |
| Evals (M6) | 10 | Open recorded reports and reproduce with commands below | 34/40 strict sample intents, 3.77 average tool calls, 337.87 ms mean local latency, zero model cost in deterministic mode; 6/6 separate user-approved alternative recovery. Six strict failures have absent catalog matches. No fabricated 100% score. |
| Engineering | 10 | README/ARCHITECTURE, public repo, deployed API and UI | 38 Python tests, 2 JS tracking tests, PostgreSQL probe, official MCP audit and documented deployment. Render free cold starts and Neon limits remain. Full local Chromium smoke passed at desktop and mobile dimensions. Real phone check remains recommended. |

## Good-to-have and bonus

- Streaming replies: SSE emits real tool activity and final reply; verified in live browser.
- Preference memory: frequency and recency over prior non-cancelled orders, revalidation with current profile; local integration tests.
- Live status: SSE lifecycle and persistent tracking strip, observed in the live browser.
- Voice input/output: Sarvam adapter with editable transcript, review before send, read-aloud owned replies, request limits. Mocked-provider tests prove contract, not live pronunciation or audio quality.
- Hinglish: deterministic normalization of common Roman-Hindi intents, fail-closed unknown exclusions; multilingual audio translation routed through Sarvam when configured.
- Time of day: IST meal-context ranking over safe candidates, not weather or ML training.
- No claim for group ordering/weather/live delivery.

## Reproduction

From project root:
```sh
python -m unittest discover -s tests -v
python evals/run_evals.py
python evals/run_recovery.py
python evals/run_unseen.py --require-pass
node --test tests/tracking_ui.test.js
python scripts/mcp_probe.py https://twiggy-genie1.onrender.com --full
```

Separate PostgreSQL verification: `python -m scripts.postgres_probe` (requires a private PostgreSQL URL; do not include credentials in the repository). The latest maintainer-provided evidence is in `evals/neon_verification.txt`.

The full real Chromium smoke passed with local HTTP and 1440×900 / 390×844 viewports, using accelerated simulated lifecycle timing. See `evals/browser_verification.txt`. The browser smoke script now supports Playwright's installed Chromium by default, or an explicit CHROMIUM_PATH.

## Final human checks before pressing Submit

- Confirm the public repo was created after the contest unlock and README/ARCHITECTURE are present; ensure no secrets were committed.
- Open live link from an incognito window and a phone (not logged in). Quick demo → request → select or edit → preview → confirm → tracking. On mobile, open cart and close it, then open order details and verify the composer remains accessible.
- With the deployed Sarvam configuration, record a Hindi request: "Mujhe 300 rupaye ke andar teekha veg khana chahiye bina moongfali." Verify the translated draft preserves ₹300, spicy, vegetarian and no peanuts; nothing submits before Send. Confirm the resulting preview before any simulated order. Click Listen and check that audio is intelligible.
- Check a second high-value confirmation (use Safety Lab high-value scenario even if exact paneer biryani is absent).
- Confirm `/health` reports PostgreSQL and the live URL remains reachable without your laptop. Do not promise uninterrupted uptime on a free plan.
- Prepare the submission description. Links lock once submitted; only submit after your own approval.
