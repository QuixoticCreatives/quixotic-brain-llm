# Quixotic AI: end-to-end QA, 2026-12-24

Local computer only (Windows 11, `.venv` Python, local Postgres in Docker, app on :8000). Nothing was deployed and the live site was not touched.

## Verification status: BLOCKED

All the code checks pass. Every journey that needs an AI answer is blocked, because no answer model is connected (`.env`: provider `claude`, no `ANTHROPIC_API_KEY`). The server logs `Could not resolve authentication method`, and employees see "The answer service is unavailable right now".

A Claude Max (or Pro, Ultra, Team) login cannot be used by this app. Anthropic only lets its own apps, such as Claude Code and claude.ai, use a subscription login. Apps like Quixotic AI need either:
- an API key paid for by API credits (Max includes monthly API credits that can be claimed on claude.ai under Settings > Billing; when they run out, requests stop and nothing is charged), or
- a model that runs on this computer (Ollama with `qwen3:8b` is installed and running; Quixotic AI needs a small provider change to use it).

## What ran

| Check | Command | Result |
|---|---|---|
| Unit tests | `.venv/Scripts/python.exe -m pytest tests --ignore=tests/integration` | 438 passed, 1 skipped |
| Database tests (throwaway pgvector Postgres) | `pytest tests/integration` (excluding the next row) | 70 passed |
| Search with real BGE-M3 and reranker models | `pytest tests/integration/test_e2e.py tests/integration/test_models.py` | 7 passed, 2 expected failures (Roman Urdu, see P2-3) |
| Seller extension | `npm test` in `quixotic-extension` | 174 passed (first run: 4 files failed because `jsdom` was not installed; `npm ci` fixed it) |
| Web app | `npm run build`, `npm run test:unit` | build OK, 4 passed |
| Browser tests (Playwright, real app on :8000) | `npx playwright test` | 14 passed, 5 failed (below) |

Browser failures:
- 3 need an AI answer and got 503: "employee gets an answer", "Translate", and "fresh seller: reply first, two questions…". Blocked, not a code fault.
- 2 "sales manager approves and rejects examples": the local database has no sales-manager test account (`QA_REVIEWER_USER`). They passed on 2026-12-23 on a throwaway server.
- Passed: every admin page opens without errors, the employee and admin home screens match the §4 reference images (0.19% and 0.70% different, limit 0.8%), both sidebars, phone width (375 px), and all 5 chat-switching tests.

Load testing: NOT EXECUTED (no answer model, no approved target).

Logs: `artifacts/qa/*-2026-12-24.txt` (local, not committed).

## How it works today, compared with what the owner described

| Owner wants | Today | Status |
|---|---|---|
| Employee asks "the client said X, what should I reply?" and gets a reply | The Ask page routes the question to the "client reply" task and writes a reply, with options and a short "Why" | Built; not tested with a live model today |
| Look at past chats with the same situation | Similar past chats are searched in every mode (`QB_SALES_HISTORY_ENABLED=true`, similarity ≥ 0.55), only chats that ended in payment, from the Sales - Fresh Seller department | Built |
| Don't copy the old reply, write a better one | The model is told to model its reply on past chats, never to copy prices, discounts or deadlines from them, and that approved policy wins | Built (prompt rule) |
| Top sellers first | Ranking by seller score is built (weight 0.3) | No effect yet: the 4,216 local examples have no seller score (P1-2) |
| Fit the reply to the employee who asks | Uses their role, department, saved preferences and the style learned from their thumbs up and down | The employee's own past client chats are not used (P2-1) |
| Get to know the client (what they do, routines) | 5 style questions (the MBTI-style ones) and 7 need questions: what and where they stream, how viewers should feel, date, budget, why now, past designers, full time or around work/school | No questions about daily routine, travel or job outside streaming (P2-2) |
| At the start, remind the employee to ask the MBTI questions, and still answer | On the Ask page, a client reply always comes first. Below it: with no client chosen, "Get to know this client" and 2 questions to copy; with a client never asked, "Have you asked [name] the get-to-know-you questions?" An upset client gets help and no questions | Built on the website. Missing in the Discord extension (P1-1) |
| Use MBTI | Questions follow the MBTI letters. Employees see plain advice; letters appear only as "seems to lean" with the client's words. No type is saved (owner policy 2026-12-22, `docs/MBTI_POLICY.md`) | Built as the policy says |

## Improvements needed

| Priority | Area | Problem and evidence | Impact | Fix | Retest |
|---|---|---|---|---|---|
| P0 | Answer model | No model connected; every answer, translation and reminder fails with 503 (server log) | Nothing can be tested or used | Choose one: an API key paid by Max's API credits, or the free local model (small code change) | `flows.spec.ts`, `client-questions.spec.ts` pass |
| P1-1 | Discord extension | `POST /v1/portal/assist` returns a reply but no client card and no get-to-know reminder (`backend/api/v1/portal.py`, `panel.js`) | Sellers on Discord, where the chats happen, never see the MBTI reminder | Return the same guide the website gets and show it under the reply | Extension test plus API test |
| P1-2 | Past chats | All 4,216 local examples were set to "approved" by migration 020 with no reviewer (`reviewed_by` empty), and none has a seller score | Breaks "a manager reviews every example"; "top sellers first" does nothing | Set the old imports to "pending" so a manager reviews them, and re-import them with seller scores from Sales Hub | Approvals > Sales examples shows them; search uses only approved ones |
| P1-3 | Past chats | Old examples were not cleaned the way new paid-only exports are: for example "I will show you first draft in 2-3 working days" is in a paid example | The model sees deadline promises (the prompt forbids copying them, but it is a weak guard) | Run the old imports through `paid_examples.py` rules before review | Unit test on the filter |
| P2-1 | Personal fit | The employee's own past client chats are not used | Replies don't sound like the employee | Owner decides whether to add this; it touches privacy (§6 FR-CHAT-09) | — |
| P2-2 | Client questions | No questions about routine, travel or work outside streaming | Less to relate to | Owner gives the questions to add | Unit test on the question bank |
| P2-3 | Roman Urdu | Real-model test: "customer paise wapas mang raha hai" does not find the refund policy (known gap, test marked as expected failure) | Urdu-speaking employees get "not found" for refunds | Add Roman Urdu words to Vocabulary, or translate the question before search | `test_models.py` expected failure turns into a pass |
| P3 | Local test setup | No sales-manager account in the local database; the extension needed `npm ci`; the local database has a collation-version warning | Two browser tests can't run here | Add a local reviewer test account; run `ALTER DATABASE quixotic_brain REFRESH COLLATION VERSION` | `sales-review.spec.ts` passes on :8000 |

Local data seen: 4 users, 0 published knowledge, 0 clients, 4,216 past-chat examples (686 Fresh Seller, 3,530 Upseller). Outcomes: 2,101 closed, 1,350 partly paid, 600 lost, 165 ghosted. Only closed and partly paid are ever shown to the model.

## Next steps
1. Connect a model (P0). Then rerun `npx playwright test` and test 20 real client situations by hand.
2. Add the reminder to the Discord extension (P1-1). Proof: an extension test showing the reminder under the reply.
3. Send the old examples to manager review, with seller scores (P1-2, P1-3). Proof: the Approvals list and a database test.
