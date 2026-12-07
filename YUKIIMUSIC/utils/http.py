import aiohttp

_SESSION: aiohttp.ClientSession | None = None


def get_http_session() -> aiohttp.ClientSession:
    """Return a shared aiohttp ClientSession with connection pooling."""
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        connector = aiohttp.TCPConnector(limit=100, ttl_dns_cache=300)
        _SESSION = aiohttp.ClientSession(connector=connector)
    return _SESSION


async def close_http_session() -> None:
    """Close the shared aiohttp ClientSession on shutdown."""
    global _SESSION
    if _SESSION is not None and not _SESSION.closed:
        await _SESSION.close()
        _SESSION = None
