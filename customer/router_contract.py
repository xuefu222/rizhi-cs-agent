"""Generic typed routing contract, with bounded repair and an explicit safe fallback."""
import json
from typing import Literal
from pydantic import BaseModel,Field,ConfigDict
from .llm import complete,parse_json
from .action_scope import scope_current_action
class RoutePlan(BaseModel):
    model_config=ConfigDict(extra="forbid")
    roles:list[Literal["sales","aftersales","workorder"]]=Field(min_length=1,max_length=3)
    query:str=Field(min_length=1)
    order_id:str
    action:Literal["product","order","ticket","refund","address","out_of_scope"]
PROMPT="""你是电商客服任务路由器，只规划，不执行。只输出Schema约束的JSON对象。
roles的每个元素必须是单独一个角色名：sales负责商品和政策；aftersales查询订单物流；workorder处理催发、退款申请和改地址。
action必须是单独一个业务动作名，不能填角色名、斜杠组合或中文。
若用户请求查订单并满足条件后开工单，必须安排aftersales、workorder两个角色；条件是否满足交给工具判断。
价保、退货时限等公共政策是sales，不能因为包含售后词就索要订单。
query结合history解析指代，保留用户明确的SKU和订单号。退款仅发起审批，不代表已经到账。
"""
async def route_plan(question,history,client=complete):
    attempts=[];feedback=""
    for attempt in range(2):
        raw=await client(PROMPT,json.dumps({"question":question,"history":history,"validation_feedback":feedback},ensure_ascii=False),schema=RoutePlan.model_json_schema(),max_tokens=400)
        attempts.append(raw)
        try:
            value=RoutePlan.model_validate(parse_json(raw["text"])).model_dump()
            required={"product":["sales"],"order":["aftersales"],"ticket":["aftersales","workorder"],"refund":["workorder"],"address":["workorder"],"out_of_scope":[]}[value["action"]]
            value["roles"]=list(dict.fromkeys(value["roles"]+required))[:3]
            if value["action"]=="out_of_scope":value["roles"]=[]
            value,scope_guard=scope_current_action(question,value)
            return value,{"text":raw["text"],"usage":{"total_tokens":sum(x.get("usage",{}).get("total_tokens",0) for x in attempts)},"router_attempts":attempts,"router_contract_v2":True,"current_action_guard":scope_guard}
        except Exception as exc:feedback=str(exc)[:600]
    # Preserve service availability with the already measured fixed workflow.
    return {"roles":["sales","aftersales","workorder"],"query":question,"order_id":"","action":"product"},{"text":"","usage":{"total_tokens":sum(x.get("usage",{}).get("total_tokens",0) for x in attempts)},"router_attempts":attempts,"router_contract_v2":True,"fallback":"fixed_after_invalid_route"}
