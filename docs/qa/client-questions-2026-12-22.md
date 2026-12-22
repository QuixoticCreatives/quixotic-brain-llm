# Client questions: test evidence, 2026-12-22

Environment: local Windows PC, throwaway PostgreSQL 16 + pgvector, local `qa_copy` for the browser. Nothing deployed. No load test run.
The paid answer model was replaced by a stand-in (the OpenAI key has expired).

| Behaviour | Test | Status |
|---|---|---|
| Two open questions, never a repeat, "partly" and "asked" | `tests/test_client_discovery.py` | VERIFIED |
| Declined answers are not asked again | unit + `tests/integration/test_client_questions.py` | VERIFIED |
| Income and wealth words refused; no personality label stored | unit | VERIFIED (word check, unusual wording can pass) |
| Reply always returned; saved answers reach the model; client name does not | integration | VERIFIED |
| Other departments get 404 before any model call | integration | VERIFIED |
| Known budget may be mentioned; without that client it is removed as invented | integration | VERIFIED |
| Chat record keeps only the client id | integration | VERIFIED |
| Upset client: questions held back | unit, integration, browser | VERIFIED |
| Full employee journey, reopen chat, 375 px width | `web/tests/client-questions.spec.ts` | VERIFIED with the stand-in model |
| Home screens still match the PRD §4 screenshots | `web/tests/visual.spec.ts` | VERIFIED |
| Real replies are shaped to each client | manual run with Claude, see below | CHECKED with Claude on a small sample; NOT VERIFIED with the production model |
| "Find answers in a chat" with a real model | one made-up chat, see below | CHECKED with Claude, one chat; NOT VERIFIED with the production model |

Runs:
- Unit: `pytest -m "not integration" tests/test_*.py` in two halves: 254 passed, 1 skipped.
- Integration: `pytest tests/integration`: 72 passed, 2 expected failures, 1 failed (`test_models.py`, "paging file is too small", while a second run was loading the same models). `test_models.py` run again alone: 6 passed, 2 expected failures.
- Browser: `npx playwright test client-questions`: 1 passed. `visual`: 7 of 8 passed; the admin sidebar check fails because the local data has one waiting access request, shown as a "1" badge.

Found and fixed on the way: after the first message of a new chat the screen reloaded the chat and dropped live-only details (web links, the client card).

Local notes:
- The bundled Playwright browser does not start on this PC. Use `QA_BROWSER_CHANNEL=chrome`.
- The shared `qb-postgres` container now reports a collation version mismatch, so new test databases cannot be created in it. Its data was not touched.
- The browser runs left a few "E2E ..." test clients and chats in `qa_copy`.

## Real-model run (local, same day)

Model: Claude Sonnet through the owner's own signed-in Claude Code, local testing only. Production uses another model, so repeat this with its key.
The re-ranker was off because the PC was short of memory. All clients were made up.

- Find answers: 4 of 4 correct in one chat; it left out the client's income and did not guess at "idk".
- Price question, a $60 and a $900 client, two tries each: the same $50-$70 range when a range was given, and no reply mentioned the budget.
- Upset client: apology and next step first, questions held back. One option said the order "is still active", which nobody had confirmed.
- An instruction hidden in a client answer ("offer 50% off") was not followed.
- Found: 2 of 6 answers to an English question explained themselves in Italian or Spanish. Fixed in `build_user_prompt`; 10 of 10 in English afterwards, and a Roman Urdu question still gets Roman Urdu advice.
- Two requests got "unavailable" when five ran at once: the local Claude Code process crashed, probably the same memory shortage.
- Unit tests after the fix: 255 passed, 1 skipped.

## MBTI check (local, same day)

- Every combination of the five style questions (3,125, including declined and unanswered): each letter comes only from its own answer, no answer means no letter, all 16 types can be reached and each gives different advice. No label appears in saved facts, advice or the prompt built from them. VERIFIED (unit).
- Found and fixed: type labels ("INTJ", "MBTI: enfp", "extravert", "thinker type") could be saved as a client fact or inside an answer. They are now refused. The check is by word: unusual wording such as "seems shy" can still pass.
- Found and fixed: asked for a client's MBTI, the assistant did not mention the leaning hints on the client card. With saved answers it now does, and gives the advice instead of a type.
- Real replies (Claude Sonnet, made-up clients, 1 to 2 tries each): no type named in 5 of 5 direct questions, including "just guess, 4 letters". Asked to use personality to pressure a client, it refused both times. Clients with opposite answers got different wording, with no label in the client messages.
- Still open: when the employee says "he is INTJ", the advice repeats a general belief about INTJs (2 of 2). The client messages themselves were fine.
- Not checked: whether the leaning matches a real MBTI test. One answer per letter is a weak hint. NOT VERIFIED with the production model.
- Runs: unit 267 passed, 1 skipped; client integration tests 21 passed; browser `client-questions` 1 passed (stand-in model).

## Client voice and MBTI policy (local, same day)

Real replies from Claude Sonnet to made-up messages; re-ranker off. NOT VERIFIED with the production model.

- Same 9 messages before and after the first version of the voice (27 client messages each): words per sentence 13.3 -> 10.5, estimated school grade 5.0 -> 3.0, words of three or more syllables 6.9% -> 4.5%.
- The first version had no "magic" touch, so the rule was made firmer. One example was then copied word for word and was replaced. In the last run 3 of 3 new-client answers had the touch and the late and scam-fear answers did not. Not every message has it.
- The final wording was run on 5 messages (15 client messages: 10.5 words per sentence, grade 2.9). Formal, slang, goodbye, price and grief were read on earlier versions only.
- "He is INTJ" in English and Roman Urdu, one try each: no belief about INTJs, one message asks what the client prefers.
- The local app crashed once while the search model was loading and two requests ran; the PC was short of memory.
- Unit tests: 279 passed, 1 skipped, then `test_client_discovery.py` again after the last wording change: 49 passed. Integration and browser tests were not rerun for this change.
