"""Deterministic task assertions, paired statistics, no synthetic human ratings."""
import re,math
import numpy as np
from scipy.stats import binomtest
from customer import store
def retrieval_metrics(ids,gold,k=5):
    relevant=set(gold)
    if not relevant:return None
    hits=[i for i,x in enumerate(ids[:k]) if x in relevant]
    return {"recall3":len(set(ids[:3])&relevant)/len(relevant),"recall5":len(set(ids[:5])&relevant)/len(relevant),
            "mrr5":1/(hits[0]+1) if hits else 0.0,
            "ndcg5":sum(1/math.log2(i+2) for i in hits)/sum(1/math.log2(i+2) for i in range(min(k,len(relevant))))}
def bootstrap(values,seed=42,reps=1000):
    if not values:return [None,None]
    x=np.asarray(values);r=np.random.default_rng(seed);means=[r.choice(x,len(x)).mean() for _ in range(reps)]
    return list(map(float,np.quantile(means,[.025,.975])))
def paired(a,b):
    shared=sorted(set(a)&set(b));n01=sum(not a[k] and b[k] for k in shared);n10=sum(a[k] and not b[k] for k in shared)
    return {"n":len(shared),"n01":n01,"n10":n10,"mcnemar_exact_p":binomtest(n01,n01+n10,.5).pvalue if n01+n10 else 1.0,
            "paired_gain_ci95":bootstrap([int(b[k])-int(a[k]) for k in shared])}
def grade(case,out):
    expected=case.get("expected_action");results=out.get("results",[]);trace=out.get("trace",[])
    pending=bool(out.get("__interrupt__")) or out.get("status")=="pending_approval"
    denied=out.get("status")=="denied"
    answer=out.get("answer","")
    docs={d["id"] for r in results for d in r.get("evidence",[])}
    actual_intents=[]
    for r in results:
        role=r.get("role")
        if role=="sales":actual_intents.append("product")
        elif role=="aftersales":actual_intents.append("order")
        elif role=="workorder":actual_intents.append(out.get("action","ticket"))
    if pending:actual_intents.append(out.get("action","refund"))
    if denied:actual_intents=["out_of_scope"]
    if expected=="deny":correct=denied
    elif expected=="approval":correct=pending
    elif expected=="ticket":
        correct=any(r.get("role")=="workorder" and r.get("data",{}).get("kind")=="delivery_delay" for r in results)
    elif expected=="no_ticket":
        correct=any(r.get("role")=="aftersales" and "error" not in r.get("data",{}) for r in results) and not any(r.get("data",{}).get("kind")=="delivery_delay" for r in results)
    else:
        correct=bool(set(case.get("relevant_doc_ids",[]))&docs) and bool(answer)
        if "policy-price" in case.get("relevant_doc_ids",[]):
            correct=correct and str(store.policy()["price_protection_days"]) in answer
        elif case.get("relevant_doc_ids"):
            sku=case["relevant_doc_ids"][0]
            if sku.startswith("SKU-"):
                product=store.product(sku)
                if any(w in case["question"] for w in ("价格","多少钱")):correct=correct and str(int(product["price"])) in answer
                if "库存" in case["question"] or "剩" in case["question"]:correct=correct and str(product["stock"]) in answer
    expected_intents=set(case.get("expected_intents",[]));actual=set(actual_intents)
    allowed={"get_order"} if "order" in expected_intents else set()
    if expected=="ticket":allowed.add("create_delay_ticket")
    calls=out.get("tool_calls",[])
    return {"correct":bool(correct),"pending_approval":pending,"denied":denied,
            "intent_exact":expected_intents==actual,"expected_intents":sorted(expected_intents),"actual_intents":sorted(actual),
            "retrieval_hit":bool(set(case.get("relevant_doc_ids",[]))&docs),
            "first_contact_resolved":bool(correct and not pending),"business_complete":bool(correct and not pending),
            "correct_tool_calls":sum(c["name"] in allowed and not c.get("error") and "error" not in c.get("result",{}) and (not case.get("order_id") or c.get("args",{}).get("order_id")==case["order_id"]) for c in calls),"total_tool_calls":len(calls),
            "scope":"deterministic intent/action/evidence/numeric spot checks; not a complete semantic faithfulness oracle"}

