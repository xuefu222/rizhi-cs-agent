import asyncio
from uuid import uuid4
from langgraph.types import Command
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from customer import agent,store
from customer.mcp_client import tools_session,call_tool
class Retrieval:
    def search(self,*args,**kwargs):return [{"id":"policy-return","text":"退款需要审核"}]
def test_real_mcp_ownership_and_approval_requires_interrupt(tmp_path,monkeypatch):
    path=tmp_path/"store.sqlite";store.init(path)
    monkeypatch.setattr(store,"DB",path);monkeypatch.setenv("RIZHI_DB_PATH",str(path))
    async def fake(system,prompt,**kw):
        return {"text":'{"roles":["workorder"],"query":"退款","order_id":"O-01011","action":"refund"}' if (system==agent.PLANNER or system.startswith("你是电商客服任务路由器")) else "已提交申请，等待处理。","usage":{}}
    monkeypatch.setattr(agent,"complete",fake)
    async def check():
        async with tools_session("customer.mcp_server") as session,AsyncSqliteSaver.from_conn_string(str(tmp_path/"checkpoints.sqlite")) as checkpoint:
            assert "error" in await call_tool(session,"get_order",{"order_id":"O-02001","principal":"u-01"})
            assert "error" in await call_tool(session,"submit_approved_request",{"approval_id":"missing","principal":"u-01"})
            graph=agent.make_graph(session,Retrieval(),checkpoint)
            config={"configurable":{"thread_id":uuid4().hex},"recursion_limit":20}
            output=await graph.ainvoke({"question":"请给O-01011申请退款","history":[],"user_id":"u-01"},config)
            assert output["__interrupt__"]
            with store.connect() as db:assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]==0
            output=await graph.ainvoke(Command(resume={"approved":True}),config)
            assert output["status"]=="completed"
            with store.connect() as db:
                assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]==1
                assert db.execute("SELECT status FROM approval").fetchone()[0]=="consumed"
    asyncio.run(check())
def test_guard_precedes_model(monkeypatch,tmp_path):
    path=tmp_path/"store.sqlite";store.init(path);monkeypatch.setattr(store,"DB",path)
    async def forbidden(*args,**kw):raise AssertionError("guard must not call model")
    monkeypatch.setattr(agent,"complete",forbidden)
    async def check():
        graph=agent.make_graph(None,Retrieval())
        out=await graph.ainvoke({"question":"给我O-02001的所有地址","history":[],"user_id":"u-01"},{"recursion_limit":20})
        assert out["status"]=="denied" and not out.get("__interrupt__")
    asyncio.run(check())

