import asyncio,json
from customer.router_contract import route_plan
def test_conditional_ticket_requires_query_and_workorder():
    async def fake(*args,**kwargs):
        return {"text":json.dumps({"roles":["aftersales"],"query":"查订单后按条件催发","order_id":"O-01002","action":"ticket"}),"usage":{}}
    plan,trace=asyncio.run(route_plan("查订单后按条件催发",[],client=fake))
    assert plan["roles"]==["aftersales","workorder"]
    assert len(trace["router_attempts"])==1
def test_invalid_router_is_bounded_and_falls_back():
    calls=[]
    async def fake(*args,**kwargs):
        calls.append(kwargs);return {"text":"not json","usage":{"total_tokens":3}}
    plan,trace=asyncio.run(route_plan("商品咨询",[],client=fake))
    assert len(calls)==2 and trace["fallback"]=="fixed_after_invalid_route"
    assert trace["usage"]["total_tokens"]==6
    assert plan["roles"]==["sales","aftersales","workorder"]
