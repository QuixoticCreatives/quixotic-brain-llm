"""Client questions through the real routes, sessions and PostgreSQL (owner request 2026-12-22)."""
from backend.generation.tasks import Task
from tests.integration.test_client_api import _setup
from tests.integration.test_e2e import login, stack  # noqa: F401  (fixture)


class Recorder:
    """Stands in for the paid model: keeps the context it was given and answers with a fixed reply."""
    def __init__(self, reply="What to do: answer first.\n>> sure, happy to help", task="client_reply"):
        self.reply, self.task, self.contexts = reply, task, []

    def generate_answer(self, context, question):
        self.contexts.append(context)
        return self.reply

    def classify_task(self, question, history=(), has_images=False):
        return Task(task=self.task, count=1)


def _ready(stack, **kw):
    svc, client = _setup(stack)
    object.__setattr__(svc.settings, "general_assistant", True)
    svc.ask.generator = gen = Recorder(**kw)
    h = login(client, "cl_sales")
    cid = client.post("/v1/clients", headers=h, json={"display_name": "NightOwl"}).json()["id"]
    return svc, client, gen, h, cid


def _answer(client, h, cid, **body):
    return client.post(f"/v1/clients/{cid}/answers", headers=h, json=body)


def test_answer_always_comes_with_the_next_questions_then_uses_the_answers(stack):
    svc, client, gen, h, cid = _ready(stack)
    r = client.post("/v1/ask", headers=h, json={"question": "he asked for a logo, what do i reply", "client_id": cid})
    assert r.status_code == 200, r.text
    assert "happy to help" in r.json()["answer"]                       # the reply is never held back
    g = r.json()["client_guide"]
    assert g["client"] == {"id": cid, "name": "NightOwl"} and g["status"] == "not_asked" and len(g["next_questions"]) == 2

    r = _answer(client, h, cid, question_id="detail", option="short", words="quick version lol")
    assert r.status_code == 201 and r.json()["status"] == "partly", r.text
    r = client.post("/v1/ask", headers=h, json={"question": "what next", "client_id": cid})
    assert "detail" not in [q["id"] for q in r.json()["client_guide"]["next_questions"]]
    sent = gen.contexts[-1].asker["client"]
    assert "short" in sent["facts"].lower() and "NightOwl" not in str(sent)      # the name is not sent to the model


def test_changing_an_answer_replaces_the_old_one_and_keeps_history(stack):
    svc, client, gen, h, cid = _ready(stack)
    for opt in ("short", "full"):
        assert _answer(client, h, cid, question_id="detail", option=opt, words=opt).status_code == 201
    facts = client.get(f"/v1/clients/{cid}", headers=h).json()["facts"]
    assert [f["value"] for f in facts] == ["full"]
    assert _answer(client, h, cid, question_id="detail", declined=True).status_code == 201
    facts = client.get(f"/v1/clients/{cid}", headers=h).json()["facts"]
    assert [f["status"] for f in facts] == ["unknown"]                  # "rather not say" also replaces it
    assert len(client.get(f"/v1/clients/{cid}/history", headers=h).json()["memories"]) == 3


def test_a_known_budget_may_be_mentioned_in_the_reply(stack):
    svc, client, gen, h, cid = _ready(stack, reply="What to do: start small.\n>> the price for that piece is $60")
    assert _answer(client, h, cid, question_id="budget", words="$60").status_code == 201
    body = client.post("/v1/ask", headers=h, json={"question": "what do i say", "client_id": cid}).json()
    assert "$60" in body["answer"]
    body = client.post("/v1/ask", headers=h, json={"question": "what do i say"}).json()
    assert "$60" not in body["answer"]                                  # without that client it is an invented amount


def test_client_reply_without_a_client_suggests_choosing_one(stack):
    svc, client, gen, h, cid = _ready(stack)
    g = client.post("/v1/ask", headers=h, json={"question": "what should i reply to him"}).json()["client_guide"]
    assert g["client"] is None and len(g["next_questions"]) == 2
    gen.task = "knowledge"
    assert "client_guide" not in client.post("/v1/ask", headers=h, json={"question": "what is the leave policy"}).json()


def test_other_departments_and_bad_answers(stack):
    svc, client, gen, h, cid = _ready(stack)
    hf = login(client, "cl_fin")
    assert client.get(f"/v1/clients/{cid}/guide", headers=hf).status_code == 404
    assert _answer(client, hf, cid, question_id="detail", option="short").status_code == 404
    n = len(gen.contexts)
    assert client.post("/v1/ask", headers=hf, json={"question": "hi", "client_id": cid}).status_code == 404
    assert len(gen.contexts) == n                                       # refused before any model call
    assert _answer(client, h, cid, question_id="detail", option="x").status_code == 422
    assert client.get(f"/v1/clients/{cid}/guide").status_code == 401


def test_chat_history_keeps_the_client_but_not_their_answers(stack):
    svc, client, gen, h, cid = _ready(stack)
    assert _answer(client, h, cid, question_id="recharge", option="quiet", words="SECRETWORDS").status_code == 201
    r = client.post("/v1/ask", headers=h, json={"question": "what next", "client_id": cid}).json()
    chat = client.get(f"/v1/chats/{r['conversation_id']}", headers=h)
    assert cid in chat.text and "SECRETWORDS" not in chat.text          # deleting a fact must not leave copies in chats


def test_answers_found_in_a_pasted_chat_are_only_proposed(stack):
    svc, client, gen, h, cid = _ready(stack)
    gen.find_answers = lambda text: '[{"question_id": "detail", "option": "short", "quote": "quick version"}, {"question_id": "feel", "quote": "made up"}]'
    r = client.post(f"/v1/clients/{cid}/answers/find", headers=h, json={"text": "client: quick version pls"})
    assert r.status_code == 200, r.text
    assert [f["question_id"] for f in r.json()["found"]] == ["detail"]
    assert client.get(f"/v1/clients/{cid}", headers=h).json()["facts"] == []            # nothing is saved until the employee confirms
    hf = login(client, "cl_fin")
    assert client.post(f"/v1/clients/{cid}/answers/find", headers=hf, json={"text": "x"}).status_code == 404

    def down(text):
        raise RuntimeError("The assistant is not available right now.")
    gen.find_answers = down
    assert client.post(f"/v1/clients/{cid}/answers/find", headers=h, json={"text": "client: hi"}).status_code == 503


def test_upset_client_is_helped_first(stack):
    svc, client, gen, h, cid = _ready(stack)
    r = client.post("/v1/ask", headers=h, json={"question": "client is very angry, order is late", "client_id": cid}).json()
    assert r["answer"] and r["client_guide"]["hold"] is True and r["client_guide"]["next_questions"] == []


# ---- the seller extension's reminder (owner 2026-12-24: remind to ask the get-to-know questions, the reply still comes) ----
def test_extension_reminder_for_a_new_client_and_for_a_saved_one(stack):
    svc, client, gen, h, cid = _ready(stack)
    r = client.post("/v1/clients/reminder", headers=h, json={"latest": "yo can u make a valorant banner?"})
    assert r.status_code == 200, r.text
    g = r.json()
    assert g["client"] is None and g["status"] == "not_asked" and g["hold"] is False and len(g["next_questions"]) == 2

    g = client.post("/v1/clients/reminder", headers=h, json={"client_id": cid, "latest": "hey"}).json()
    assert g["client"] == {"id": cid, "name": "NightOwl"} and g["status"] == "not_asked"
    for q in g["questions"]:
        if q["options"]:
            _answer(client, h, cid, question_id=q["id"], option=q["options"][0]["key"], words="ok")
        else:
            _answer(client, h, cid, question_id=q["id"], words="ok")
    g = client.post("/v1/clients/reminder", headers=h, json={"client_id": cid, "latest": "hey"}).json()
    assert g["status"] == "asked" and g["next_questions"] == []
    assert gen.contexts == []                                           # no paid model call for the reminder


def test_extension_reminder_holds_questions_for_an_upset_client_and_keeps_departments(stack):
    svc, client, gen, h, cid = _ready(stack)
    g = client.post("/v1/clients/reminder", headers=h, json={"latest": "this is a scam, i want my money back"}).json()
    assert g["hold"] is True and g["next_questions"] == []
    hf = login(client, "cl_fin")
    assert client.post("/v1/clients/reminder", headers=hf, json={"client_id": cid, "latest": "hi"}).status_code == 404
    assert client.post("/v1/clients/reminder", headers=h, json={"latest": "x" * 1001}).status_code == 422
    assert client.post("/v1/clients/reminder", json={"latest": "hi"}).status_code in (401, 403)
