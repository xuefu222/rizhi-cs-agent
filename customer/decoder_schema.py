"""vLLM 0.7.3 decoder subset; full application validation remains mandatory."""
from copy import deepcopy
_REMOVED={"pattern","minLength","maxLength","minimum","maximum","exclusiveMinimum","exclusiveMaximum","multipleOf","uniqueItems","contains","minContains","maxContains","minItems","maxItems"}
def decoder_schema(schema):
    def visit(value):
        if isinstance(value,list):return [visit(x) for x in value]
        if not isinstance(value,dict):return value
        out={k:visit(v) for k,v in value.items() if k not in _REMOVED and k!="enum"}
        if "enum" in value:
            alternatives=[{"const":deepcopy(item)} for item in value["enum"]]
            if "anyOf" in out:out.setdefault("allOf",[]).append({"anyOf":alternatives})
            else:out["anyOf"]=alternatives
        return out
    return visit(deepcopy(schema))

