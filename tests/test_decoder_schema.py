from copy import deepcopy

import jsonschema
import pytest

from customer.decoder_schema import decoder_schema


def test_route_enum_survives_decoder_subset_conversion():
    original = {
        "type": "object",
        "properties": {"role": {"type": "string", "enum": ["sales", "aftersales", "workorder"]}},
        "required": ["role"],
        "additionalProperties": False,
    }
    frozen = deepcopy(original)
    adapted = decoder_schema(original)
    assert original == frozen
    jsonschema.validate({"role": "workorder"}, adapted)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"role": "refund"}, adapted)

