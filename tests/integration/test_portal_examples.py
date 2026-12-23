"""The seller extension's Maqsad on real PostgreSQL + pgvector: sign-in, examples in / used / removed, group isolation, nothing stored."""
from tests.integration.test_e2e import stack  # noqa: F401  (fixture)
from tests.test_portal_assist import CHAT, Gen, KNOBS, ask, example, signed
from tests.test_portal_sso import HOOK, ISS, PUB, handoff, token


def _on(stack, **kw):
    svc, client = stack
    for k, v in dict(portal_public_key=PUB, portal_issuer=ISS, portal_hook_secret=HOOK, portal_assist_enabled=True, general_assistant=True, **kw).items():
        object.__setattr__(svc.settings, k, v)
    for n in ("Sales - Fresh Seller", "Sales - Upseller"):
        if not svc.users.department_by_name(n):
            svc.users.create_department(n)
    svc.ask.generator = gen = Gen()
    h = {"Authorization": "Bearer " + handoff(client, token(), json=True).json()["token"]}
    client.cookies.clear()
    return svc, client, gen, h


def test_examples_are_used_by_their_own_group_only_and_can_be_taken_back(stack):
    svc, client, gen, h = _on(stack)
    knobs = {**KNOBS, "min_similarity": 0.0, "top_k": 10}
    sent = [example(source_id="pex_1", customer_message="too expensive", scenario="a"), example(source_id="pex_2", group="upsell"),
            example(source_id="pex_3", win_kind="so_far")]
    assert signed(client, "", {"examples": sent}).json() == {"stored": 3, "updated": 0, "unchanged": 0}
    assert signed(client, "", {"examples": sent}).json() == {"stored": 0, "updated": 0, "unchanged": 3}
    assert signed(client, "", {"examples": [example(source_id="pex_1", customer_message="new words")]}).json()["updated"] == 1
    assert signed(client, "/summary", method="GET").json() == {"groups": {"fresh": {"sale": 1, "so_far": 1}, "upsell": {"sale": 1, "so_far": 0}}, "total": 3}

    r = ask(client, h, examples=knobs); assert r.status_code == 200, r.text
    assert r.json()["examples_used"] == ["pex_1"]                          # not the up sellers' one, not the unpaid one
    assert ask(client, h, group="upsell", examples=knobs).json()["examples_used"] == ["pex_2"]
    object.__setattr__(svc.settings, "portal_so_far_examples", True)
    assert set(ask(client, h, examples=knobs).json()["examples_used"]) == {"pex_1", "pex_3"}

    # the ordinary chat never sees automatic examples
    dept = svc.users.department_by_name("Sales - Fresh Seller")["id"]
    assert svc.search.store.sales_search(svc.embedder.embed("new words"), svc.embedder.name, frozenset({dept}), 10) == []
    assert signed(client, "/remove", {"source_ids": ["pex_1", "pex_2", "pex_3", "pex_404"]}).json() == {"removed": 3}
    assert ask(client, h, examples=knobs).json()["examples_used"] == []


def test_the_chat_and_the_answer_are_nowhere_in_the_database(stack):
    svc, client, gen, h = _on(stack)
    secret_chat = [{"from": "client", "text": "zebrafish my rent is late"}]
    assert ask(client, h, chat=secret_chat).status_code == 200
    with svc.pool.connection() as c:
        tables = [r["table_name"] for r in c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")]
        dump = "".join(str(c.execute(f'SELECT * FROM "{t}"').fetchall()) for t in tables)
        assert "portal assist: suggest" in dump and "zebrafish" not in dump and "sorry about today man" not in dump
        assert c.execute("SELECT count(*) AS n FROM conversations").fetchone()["n"] == 0


def test_a_person_the_portal_switched_off_is_refused(stack):
    import json, time
    from backend.api.v1.integrations import sign
    svc, client, gen, h = _on(stack)
    raw, ts = json.dumps({"portal_user_id": 501, "active": False}).encode(), str(int(time.time()))
    r = client.post("/v1/integrations/portal/status", content=raw, headers={"X-Quixotic-Timestamp": ts, "X-Quixotic-Signature": sign(HOOK, ts, raw), "Content-Type": "application/json"})
    assert r.status_code == 200
    assert ask(client, h, chat=CHAT).status_code == 401 and gen.calls == []
