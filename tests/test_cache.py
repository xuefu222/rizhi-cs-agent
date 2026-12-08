import numpy as np
import pytest
from customer.cache import SemanticCache
class Encoder:
    def embedding(self,text):return np.array([1.,0.])
def test_cache_version_and_entity_guards_even_with_identical_embeddings():
    cache=SemanticCache(Encoder(),"semantic",.9)
    cache.put("SKU-001价格",1,"价格100元")
    assert cache.get("SKU-001多少钱",1)
    assert cache.get("SKU-002价格",1) is None
    assert cache.get("SKU-001价格",2) is None
@pytest.mark.parametrize("q",["我的订单到了吗","查询物流","退款","服务器密钥","O-01011","收货地址"])
def test_private_or_write_requests_never_cached(q):
    cache=SemanticCache(Encoder())
    cache.put(q,1,"private")
    assert cache.get(q,1) is None

