"""Nothing the AI learns from a past chat is used before a sales manager approves it (owner 2026-12-23; docs/PRD_GAPS.md)."""
from uuid import uuid4

from backend.permissions.access import Principal
from backend.permissions.roles import Role
from tests.test_security_and_api import HR, SALES, bearer, make_client


class Ops:
    def __init__(self): self.seen, self.n = [], 1
    def sales_examples(self, status, depts, limit, offset): self.seen.append((status, depts, limit, offset)); return [], 0
    def review_sales_examples(self, ids, status, depts, by): self.seen.append((status, depts, by)); return self.n


def client(role, managed=()):
    c, svc = make_client()[:2]
    ops = Ops()
    svc.ops.sales_examples, svc.ops.review_sales_examples = ops.sales_examples, ops.review_sales_examples
    u = svc.users.rows["emp_104"]; u["role"] = role
    svc.users.principal = lambda x: Principal(x["id"], x["employee_id"], Role(x["role"]), frozenset({SALES}), frozenset(managed), False)
    return c, svc, ops, bearer(svc), u["id"]


def test_a_manager_reviews_only_the_departments_they_manage():
    c, svc, ops, h, uid = client("department_reviewer", {SALES})
    assert c.get("/v1/sales-memory/examples", headers=h).json() == {"examples": [], "total": 0}
    assert c.post("/v1/sales-memory/examples/review", headers=h, json={"ids": [str(uuid4())], "decision": "approved"}).json() == {"reviewed": 1}
    assert ops.seen == [("pending", [SALES], 20, 0), ("approved", [SALES], uid)]


def test_a_manager_of_nothing_sees_nothing_and_an_admin_sees_all():
    c, _, ops, h, _ = client("department_reviewer"); c.get("/v1/sales-memory/examples", headers=h); assert ops.seen[0][1] == []
    c, _, ops, h, _ = client("knowledge_admin"); c.get("/v1/sales-memory/examples", headers=h); assert ops.seen[0][1] is None


def test_sellers_cannot_see_or_approve_examples():
    c, _, ops, h, _ = client("employee")
    assert c.get("/v1/sales-memory/examples", headers=h).status_code == 403
    assert c.post("/v1/sales-memory/examples/review", headers=h, json={"ids": [str(uuid4())], "decision": "approved"}).status_code == 403
    assert c.get("/v1/sales-memory/examples").status_code == 401 and ops.seen == []


def test_bad_requests_and_other_departments_examples():
    c, _, ops, h, _ = client("department_reviewer", {HR})
    post = lambda **b: c.post("/v1/sales-memory/examples/review", headers=h, json=b).status_code
    assert post(ids=[], decision="approved") == 422 and post(ids=[str(uuid4())], decision="maybe") == 422
    assert post(ids=[str(uuid4())] * 101, decision="approved") == 422
    ops.n = 0
    assert post(ids=[str(uuid4())], decision="approved") == 404
