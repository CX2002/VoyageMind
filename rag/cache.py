"""只缓存景点编号，键由资料版本、模型、排序方式、问题共同决定。"""
import json
import os
import threading
import time
from collections import OrderedDict

from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

TTL = 900
_lock = threading.Lock()
_local = OrderedDict()
_retry_at = 0
_client = Redis.from_url(os.getenv("SMARTVOYAGE_REDIS_URL", "redis://127.0.0.1:6379/0"),
                         socket_timeout=0.25, socket_connect_timeout=0.25,
                         retry=Retry(NoBackoff(), 0))


def cached_ids(digest, size, lookup):
    global _retry_at
    key = "voyage:rag:v1:" + digest
    now = time.monotonic()
    with _lock:
        item = _local.get(key)
        if item and item[0] > now:
            _local.move_to_end(key)
            return item[1]
    if now >= _retry_at:
        try:
            raw = _client.get(key)
            if raw:
                ids = json.loads(raw)
                if isinstance(ids, list) and len(ids) <= 3 and all(type(i) is int and 0 <= i < size for i in ids):
                    return ids
        except RedisError:
            _retry_at = now + 30
        except (ValueError, TypeError):
            pass
    ids = lookup()
    if now >= _retry_at:
        try:
            _client.setex(key, TTL, json.dumps(ids))
        except RedisError:
            _retry_at = now + 30
    with _lock:
        _local[key] = time.monotonic() + TTL, ids
        if len(_local) > 512:
            _local.popitem(last=False)
    return ids
