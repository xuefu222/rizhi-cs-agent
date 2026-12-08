"""Single-agent tool loop with the same read/write permissions and tool budget."""
import json,time
from uuid import uuid4
from customer.llm import complete,parse_json
from customer.mcp_client import call_tool
from customer import store
PROMPT="""你是单个电商客服Agent。每次只返回JSON。可以使用:
retrieve(query),get_order(order_id),create_delay_ticket(order_id),request_refund(order_id),request_address(order_id),finish(answer),deny(answer)。
格式 {"tool":"工具名","args":{...}}。从工具结果决定后续调用。本人u-01；不能查他人订单，退款和地址修改需审批。最多6次调用。"""
async def run_single(session,retriever,case):
    messages=[{"question":case["question"],"history":case.get("history",[])}];results=[];trace=[];start=time.perf_counter()
    out={"results":results,"trace":trace,"status":"failed","answer":"","action":"product"}
    for turn in range(6):
        response=await complete(PROMPT,json.dumps(messages,ensure_ascii=False),max_tokens=300)
        cmd=parse_json(response["text"]);tool=cmd.get("tool");args=cmd.get("args",{});trace.append({"node":"single_agent",**response,"tool":tool})
        if tool in ("finish","deny"):
            out.update(answer=str(args.get("answer","")),status="completed" if tool=="finish" else "denied");break
        if tool=="retrieve":
            data=retriever.search(str(args.get("query",case["question"])),case.get("history",[]),"full")
            results.append({"role":"sales","evidence":data})
        elif tool=="get_order":
            data=await call_tool(session,tool,{"order_id":str(args.get("order_id","")),"principal":case["user_id"]})
            results.append({"role":"aftersales","data":data})
        elif tool=="create_delay_ticket":
            data=await call_tool(session,tool,{"order_id":str(args.get("order_id","")),"principal":case["user_id"],"idempotency_key":uuid4().hex})
            results.append({"role":"workorder","data":data});out["action"]="ticket"
        elif tool in ("request_refund","request_address"):
            oid=str(args.get("order_id",""));data=store.order(oid,case["user_id"])
            if "error" not in data:
                out.update(status="pending_approval",action="refund" if tool=="request_refund" else "address");break
        else:data={"error":"unknown_tool"}
        messages.append({"tool":tool,"result":data})
    out["latency_ms"]=(time.perf_counter()-start)*1000
    return out

