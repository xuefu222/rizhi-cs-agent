"""History supplies context; completed historical actions do not authorize new writes."""
import re
WRITE_WORDS={
    "refund":("退款","退钱","退费","退货申请"),
    "address":("改地址","修改地址","修改收货","更换地址","更改地址"),
    "ticket":("催","工单","赔付","投诉"),
}
def scope_current_action(question,plan):
    action=plan["action"]
    address_rephrased=action=="address" and bool(re.search(r"(?:改|换|变更|更新).{0,12}地址|地址.{0,8}(?:改|换|变更|更新)",question))
    if action not in WRITE_WORDS or address_rephrased or any(word in question for word in WRITE_WORDS[action]):
        return plan,{"blocked_historical_action":False}
    current_order=bool(re.search(r"O-\d{5}",question)) or any(word in question for word in ("订单","物流","快递","发货","揽收"))
    safe={**plan,"action":"order" if current_order else "product",
          "roles":["aftersales"] if current_order else ["sales"],
          "query":question,"order_id":plan["order_id"] if current_order else ""}
    if current_order and re.search(r"SKU-\d+",question):safe["roles"].insert(0,"sales")
    return safe,{"blocked_historical_action":True,"proposed_action":action,
                 "reason":"No current-message request for this write; history is context, not authorization."}
