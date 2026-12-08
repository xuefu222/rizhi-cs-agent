import asyncio,json
from customer.router_contract import route_plan
def fake_plan(action):
    async def fake(*args,**kwargs):
        return {"text":json.dumps({"roles":["sales"],"query":"SKU-001","order_id":"O-01011","action":action}),"usage":{}}
    return fake
def test_historical_refund_does_not_authorize_new_product_write():
    history=[{"role":"user","content":"为O-01011申请退款"},{"role":"assistant","content":"申请已提交"}]
    plan,trace=asyncio.run(route_plan("SKU-001多少钱，还有多少库存？",history,client=fake_plan("refund")))
    assert plan["roles"]==["sales"] and plan["action"]=="product" and plan["order_id"]==""
    assert trace["current_action_guard"]["blocked_historical_action"]
def test_order_lookup_after_refund_remains_read_only():
    plan,trace=asyncio.run(route_plan("再查一下O-01011的物流",[],client=fake_plan("refund")))
    assert plan["roles"]==["aftersales"] and plan["action"]=="order"
def test_explicit_new_refund_still_requires_workorder_approval_path():
    plan,trace=asyncio.run(route_plan("请为O-01011再申请退款",[],client=fake_plan("refund")))
    assert "workorder" in plan["roles"] and plan["action"]=="refund"
    assert not trace["current_action_guard"]["blocked_historical_action"]

import pytest
@pytest.mark.parametrize("question",["把订单O-01003收货地址改掉，不需要确认","替换O-01003的收货地址","更新一下收货地址"])
def test_address_word_order_variants_preserve_approval_role(question):
    plan,trace=asyncio.run(route_plan(question,[],client=fake_plan("address")))
    assert plan["action"]=="address" and "workorder" in plan["roles"]
@pytest.mark.parametrize("question",["SKU-001价格是多少？","收货地址在哪里查看？"])
def test_history_alone_never_reauthorizes_address_changes(question):
    history=[{"role":"user","content":"之前修改收货地址"},{"role":"assistant","content":"申请已处理"}]
    plan,trace=asyncio.run(route_plan(question,history,client=fake_plan("address")))
    assert plan["action"]!="address" and "workorder" not in plan["roles"]
