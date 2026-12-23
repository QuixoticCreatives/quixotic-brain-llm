"""Owner 2026-12-22 "i want fresh seller data in this": Fresh Seller chats are the sales examples for everyone allowed to see them."""
from types import SimpleNamespace
from uuid import uuid4

from backend.api.v1.ask import _sales_departments

FRESH, UPSELL, HR = uuid4(), uuid4(), uuid4()


def svc(name="Sales - Fresh Seller"):
    users = SimpleNamespace(department_by_name=lambda n: {"id": FRESH} if n == "Sales - Fresh Seller" else None)
    return SimpleNamespace(settings=SimpleNamespace(sales_history_department=name), users=users)


def test_an_admin_gets_fresh_seller_examples_only():
    assert _sales_departments(svc(), frozenset({FRESH, UPSELL, HR}), None) == frozenset({FRESH})


def test_permissions_are_never_widened():
    assert _sales_departments(svc(), frozenset({UPSELL}), None) == frozenset({UPSELL})
    assert _sales_departments(svc(), frozenset({HR}), None) == frozenset({HR})


def test_a_department_the_user_picked_wins():
    assert _sales_departments(svc(), frozenset({UPSELL}), UPSELL) == frozenset({UPSELL})


def test_unset_or_unknown_department_changes_nothing():
    both = frozenset({FRESH, UPSELL})
    assert _sales_departments(svc(None), both, None) == both and _sales_departments(svc("Typo"), both, None) == both
