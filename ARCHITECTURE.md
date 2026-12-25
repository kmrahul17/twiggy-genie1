# Architecture

```mermaid
flowchart TD
    U[User] --> UI[Genie web UI]
    UI -->|Bearer + SSE| A[Genie agent]
    L[Optional Groq semantic parser] -.-> A
    A -->|Official MCP client| M[MCP Streamable HTTP /mcp]
    E[External MCP assistant] -->|Bearer| M
    UI -->|REST| API[FastAPI commerce routes]
    M --> C[Shared commerce service]
    API --> C
    C --> P[Deterministic policy gate]
    P --> D[(SQLite or PostgreSQL transactions)]
    P --> K[Original JSON catalog]
    D --> S[Order simulator]
    S -->|SSE| UI
```

## Boundaries
`core.py` is the only authority for a cart mutation or order. It owns dataset loading, auth, profiles, search/filter/rank, ETA, validation, confirmation and lifecycle. Both the REST API and official FastMCP tools delegate to that service. `agent.py` is the planner/orchestrator; untrusted free-form inputs are converted into constrained typed tool calls. It cannot bypass the commerce code. The UI consumes SSE status/tool/result frames and fetches owned cart/profile/order state. It inserts dynamic data as text, not HTML.

## Data model
- users: random user id, unique email (if registered), password salt/hash, profile JSON.
- tokens: SHA256 hash of high entropy token, owner, expiry.
- carts: one row per user, line-item ids/quantities, version and restrictive policy.
- confirmations: random ID, owner, cart version, expiry, used flag, total, snapshot profile and policy.
- orders: owner, item snapshots, total, timestamp, ETA, cancellation flag and address.
- conversations: persistent per-user pending confirmation and dialogue state.
- immutable restaurants/dishes: supplied source IDs and structured attributes; no LLM fabricated data.

SQLite WAL and BEGIN IMMEDIATE serialize mutations/checkout; a synchronous RLock protects the connection in one process. When DATABASE_URL is configured, the psycopg adapter translates static parameter placeholders and uses a PostgreSQL transaction-scoped advisory lock across independent connections to preserve atomic confirmation consumption. Timestamps use DOUBLE PRECISION rather than PostgreSQL REAL. SQLite remains the explicit isolated Safety Lab/eval backend. An idle disconnected read may reconnect; mutations and commits are never automatically retried. A global write lock favors correctness over concurrent write throughput. The maintainer verified the PostgreSQL integration using scripts.postgres_probe against hosted Neon (including two independent connections racing to consume one confirmation) and the subsequent public HTTPS MCP probe. See evals/neon_verification.txt. An async per-user lock serializes Genie requests; direct external clients are still guarded by DB transactions. Orders are read by both id and owner. The raw bearer token is never stored. Profile changes invalidate previews and remove now-ineligible draft items.

## Confirmation capability
1. Search returns eligible candidates only; the server never accepts price/diet/allergen labels from the agent.
2. Add validates the entire proposed cart; an explicit price/ETA/diet/allergen restriction can only become stricter until the user clears the cart or removes its last item.
3. Preview repeats checks and stores a five-minute, single-use opaque capability tied to cart version, user, profile and total; old previews are consumed.
4. Genie exposes preview but not the raw capability. It only calls place after explicit user confirmation. High-value/default-budget breach requires a second turn.
5. Place rechecks the capability, snapshot and cart in one transaction. A race or replay cannot generate two orders. An external MCP client must collect human approval; the server cannot inspect its dialogue.
6. Order snapshots prices/items and empties the cart atomically. Tracking derives its stage from server elapsed time and is pushed by SSE. Cancel works only in PLACED/ACCEPTED.

## Threat model
Restaurant descriptions contain adversarial instructions. We discard them at the tool boundary and replace them with structured cuisine and city. Never embed untrusted restaurant description in a system prompt. Dish IDs, price, diet, allergens and restaurant open status are looked up from the dataset. Reject unknown allergens rather than guessing. An LLM, when enabled, can enrich semantic search constraints but cannot issue authorization. Stored profile constraints are not relaxed by prompts. A direct token holder can make legitimate commerce calls for their own profile; TLS is required for remote deployment. Rate limiting and stronger session revocation would be production improvements.

## Agent decision logic
Exact confirmation/decline and cart edit commands use deterministic intent parsing. For ambiguous prompts or missing cart context, ask one question. Named catalog matches and constraints drive search, then get_menu, view_cart, add_to_cart and preview_order. If items are already in cart, ask whether to add or begin anew. Quantity/swap/remove triggers fresh preview, never auto checkout. Browse prompts return options without a cart mutation. A recommendation set is held in per-user conversation state with an opaque selection ID, candidate IDs, original constraints, quantity and cart version. Clicking an option resolves only a candidate in the current set, checks the current cart version, and calls the same MCP add/replace and preview tools. A stale or cross-user selection is rejected. Replacing the automatically prepared draft never places the order; selecting into a pre-existing cart adds rather than replacing its earlier items. Request-specific restrictions persist with the draft. Preference memory is based on owned past orders. No match means a safe clarification/refusal, never a fabricated dish.

## Engineering choices
FastAPI + official MCP SDK + SQLite or PostgreSQL + vanilla browser JS keep the deployable code small enough to explain in the solo walkthrough. Dataset stays unchanged and was validated for IDs, enums and references. This choice avoids extra services and build dependency risk within the contest deadline. For production scale: managed schema migrations, finer-grained locking and connection pooling, separate identity provider, rate limits, robust location/traffic, restaurant-confirmed allergy labels and immutable audit logs. The simulator intentionally does not model payment or real delivery.

## Catalog-mismatch recovery and evaluation
The search tool accepts optional `sort_by=rating|price|eta`. If an exact dish is unavailable, the agent searches for a related ingredient/category, then explicitly labeled other options, retaining quantity, dietary, allergen, explicit total and ETA limits. It cannot automatically add substitutions: a valid per-user selection or an explicit ordinal is required, followed by preview and checkout confirmation. A similarly numbered restaurant is identified by its real ID/name and must be explicitly selected. A price quote above an explicit budget is informational only (no cart mutation or selectable card). Combined negative allergen lists are parsed deterministically, including comma/and/or and -free forms. The strict 40-intent evaluator remains separate from the six-scenario, user-approved recovery benchmark; neither benchmark alters the input dataset.


## Safety Lab boundary

`/lab` is a public, read-only-with-respect-to-production demonstration. GET `/api/lab` returns the fixed scenario descriptions and bundled evaluation artifacts; POST `/api/lab/run` accepts only a scenario enum or all. For each case `safety_lab.py` creates an independent Store backed by SQLite :memory:, calls the same methods used by commerce REST and MCP, and closes the connection in finally. Assertions inspect actual rejection codes, cart/order state and sanitized tool-facing data, rather than prewritten success labels. Trace output is allowlisted and omits authentication and confirmation capabilities. The endpoint neither uses production user credentials nor invokes the LLM. The recorded report and separate recovery benchmark are explicitly distinguished from newly executed guardrail tests. External MCP transport and agent behavior remain covered by the separate integration/eval scripts.


## Multi-turn constraint hardening

The rule planner recognizes negation before cart/cancel actions, extracts constraints after quantity commands, distinguishes named replacement targets, and refuses explicit unsupported allergy labels instead of implying the catalogue verifies them. For named lookup the agent supplies `dish_only=true` to the same MCP search tool, leaving regular external search behavior unchanged. A failed edit leaves its prior cart unchanged, invalidates cached chat approval and stores stricter pending restrictions on the draft; review checks them before creating a new capability. A clear-cart command explicitly ends this draft. The LLM may only fill absent search fields within typed bounds, not authorize state changes. All successful edits pass through the existing deterministic service and require fresh preview. The ten local regression scenarios and the original strict/recovery benchmarks are independent reports.


## Voice boundary

Browser MediaRecorder captures short audio only after user interaction. Authenticated /api/voice/transcribe validates the MIME type and bounded byte length, reserves quota, and sends the clip to Sarvam Saaras in English-translation mode. The response is an editable transcript, not a tool call. Only the user's subsequent normal chat submission enters the agent. Typed common Hinglish phrases pass through a deterministic normalizer prior to intent planning; unknown negative ingredients or unsupported allergies fail closed. The production policy is unchanged.

The agent records an opaque ID and text for its last six responses per user. /api/voice/synthesize validates ownership and synthesizes the actual text with Sarvam Bulbul; no arbitrary text or secrets supplied by the client. The audio is returned as a no-store WAV and never stored by Twiggy. Voice quota is process-local with per-user minute and global daily limits. A browser-only fallback operates when Sarvam is unconfigured. No background listening, autoplay, or automatic confirmation.


## Authoritative draft restriction boundary

Conversation-only restrictions cannot protect external clients. `Store.restrict_draft` is a safety-only transaction that tightens cart policy (minimum monetary/ETA limits, union of excluded allergens, stricter diet; an unverified allergy blocks the draft). It cannot add items or create orders. A changed policy increments cart version, invalidating any previously issued confirmation. Search, subsequent agent edits, and recommendation selection preserve the restrictions; `Store.add`, `Store.preview`, and `Store.place` revalidate the cart in the same commerce layer shared by REST and MCP. A blocked draft can remain visible for user correction, but is not orderable. A clear operation deletes draft policy and the pending approval, never saved profile allergens. Unknown allergen labels yield a structured refusal instead of a server error. The optional `start_new` operation validates the replacement inside one transaction before overwriting the old draft. The browser presents backend blocking status and does not derive authority from its own UI state.

The deterministic parser separates ETA units from monetary limits, rejects negative/non-integer quantities and ambiguous fractional ETA, interprets common explicit allergy aliases and guards standalone restriction declarations. It is intentionally conservative: unverified exclusions require clarification/clear rather than guessing at ingredients. Delivery-city mismatch is clarified rather than silently using the profile's city. New chat invalidates conversation consent and preserves the draft; direct checkout still requires the normal owned, unexpired, current-version preview capability.


## Context and preference memory

`app/personalization.py` implements a pure bounded ranking function and IST meal-slot selection. The agent only applies that rank to up to 50 authentic, filtered results from its existing MCP search. Meal keyword fit comes first, followed by distinct past-order count, rating, ETA, price and stable dish ID. Current policy, not the rank, controls eligibility. No additional external API or MCP tool is needed. The explicit contextual browse path uses the deterministic planner to avoid semantic guesses.

The Store already owns the per-user order history. Cancelled orders contribute no preference evidence. Most-ordered dish wins, with recent occurrence breaking ties, and the current catalogue is queried again before showing a selectable usual. Previous quantities are reused unless explicitly changed. This is not a trained recommender and does not imply preference certainty. The same opaque selection capability and cart version, deterministic policy, preview and confirmation flow apply. Direct reorder of the last basket first validates all its historical items against the current profile/draft policy, and never silently places the order. Data is not shared across accounts. The only tracking transport is the existing authenticated SSE route, which streams changed status and stops at terminal state.
