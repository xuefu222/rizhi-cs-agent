import pytest
from customer import store
@pytest.fixture
def db(tmp_path):
    path=tmp_path/"store.sqlite";store.init(path);return path
def test_orders_are_scoped_to_owner(db):
    assert "error" in store.order("O-02001","u-01",db)
    assert store.order("O-01001","u-01",db)["user_id"]=="u-01"
def test_tickets_are_idempotent_and_conditioned(db):
    a=store.ticket("O-01011","u-01","delivery_delay","unique",db)
    b=store.ticket("O-01011","u-01","delivery_delay","unique",db)
    assert a["id"]==b["id"]
    assert "error" in store.ticket("O-01003","u-01","delivery_delay","no",db)
def test_policy_compare_and_swap_and_rollback(db):
    p=store.update_policy({"price_protection_days":15},0,db)
    assert p["version"]==1 and p["price_protection_days"]==15
    with pytest.raises(ValueError):store.update_policy({"return_days":100},0,db)
    assert store.rollback_policy(0,db)["price_protection_days"]==7
def test_invalid_policy_cannot_disable_approval(db):
    with pytest.raises(ValueError):store.update_policy({"refund_requires_approval":False},0,db)

