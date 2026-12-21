"""RAM TTL cache for MongoDB `player_settings` documents.

Eliminates 3-6 blocking MongoDB Atlas `find_one()` round trips on every `/play`.
Writes through `/player` invalidate/update RAM immediately.
"""

import asyncio
import time
from typing import Any, Dict, Optional, Tuple

from YUKIIMUSIC.misc import mongodb

playerdb = mongodb.player_settings

_TTL_SECS = 60.0
_MAX_ENTRIES = 1024
_CACHE: Dict[Any, Tuple[float, Optional[dict]]] = {}
_INFLIGHT: Dict[Any, asyncio.Task] = {}


def invalidate_player_cache(chat_id: Any = None) -> None:
    if chat_id is None:
        _CACHE.clear()
    else:
        _CACHE.pop(chat_id, None)


async def get_player_doc(chat_id: Any) -> Optional[dict]:
    now = time.monotonic()
    entry = _CACHE.get(chat_id)
    if entry is not None and entry[0] > now:
        return entry[1]

    existing = _INFLIGHT.get(chat_id)
    if existing is not None and not existing.done():
        return await asyncio.shield(existing)

    async def _fetch() -> Optional[dict]:
        doc = await playerdb.find_one({"chat_id": chat_id})
        if len(_CACHE) >= _MAX_ENTRIES:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[chat_id] = (time.monotonic() + _TTL_SECS, doc)
        return doc

    task = asyncio.create_task(_fetch())
    _INFLIGHT[chat_id] = task
    try:
        return await asyncio.shield(task)
    finally:
        if _INFLIGHT.get(chat_id) is task:
            _INFLIGHT.pop(chat_id, None)


async def get_player_setting(chat_id: Any, key: str, default: Any) -> Any:
    if chat_id == "GLOBAL":
        global_doc = await get_player_doc("GLOBAL")
        if global_doc and key in global_doc:
            return global_doc[key]
        return default
    doc = await get_player_doc(chat_id)
    if doc and key in doc:
        return doc[key]
    global_doc = await get_player_doc("GLOBAL")
    if global_doc and key in global_doc:
        return global_doc[key]
    return default


async def set_player_setting(chat_id: Any, key: str, value: Any) -> None:
    await playerdb.update_one({"chat_id": chat_id}, {"$set": {key: value}}, upsert=True)
    # Refresh RAM cache immediately (preserve existing keys if present).
    entry = _CACHE.get(chat_id)
    if entry is not None and isinstance(entry[1], dict):
        updated = dict(entry[1])
        updated[key] = value
        _CACHE[chat_id] = (time.monotonic() + _TTL_SECS, updated)
    else:
        _CACHE.pop(chat_id, None)
