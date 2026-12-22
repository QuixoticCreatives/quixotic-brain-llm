# MBTI policy (adopted by the owner, 2026-12-22)

Use MBTI to understand how to talk to a client, never to label, judge or pressure them. Not in the PRD; owner decision.

1. **Ask, don't guess.** Hints come only from what the client tells us, never from typing style, emojis, name, country or budget.
2. **Reply first, then ask.** Up to two friendly questions, always optional. An upset client gets help and no questions.
3. **Advice, not letters.** Sellers see plain advice. Letters appear only as "seems to lean", next to the client's own words.
4. **Never save a type.** Save what they like, such as "wants a clear plan".
5. **If the client shares their type,** thank them, ask what they prefer, and save that preference.
6. **Change only the style.** Price, quality, effort, discounts and respect are the same for everyone.
7. **Never use it to pressure.** No guilt, fake urgency or use of personality to close a sale.
8. **Never tell a client their type.**
9. **The client's latest words win.**
10. **Keep it private.** Only people allowed to see the client see the hints. Never rank or prioritise clients by them.

Where it is enforced: `backend/client_memory/rules.py` (labels refused), `discovery.py` (questions, hints), `backend/generation/prompt.py` (personality type policy).
Rules 6 to 8 are instructions to the model, checked on small samples. The "never rank" part of rule 10 is a written rule only; no code checks it.
