# Copyright (C) 2021-2022 by Oyekanhaa@Github, < https://github.com/Oyekanhaa>.
#
# This file is part of < https://github.com/Oyekanhaa/KanhaMusic > project,
# and is released under the "GNU v3.0 License Agreement".
# Please see < https://github.com/Oyekanhaa/KanhaMusic/blob/master/LICENSE >
#
# All rights reserved

import asyncio
import logging
import os
import re
import time
from typing import Union
import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from youtubesearchpython.__future__ import VideosSearch, Playlist
import aiohttp
import config
from YUKIIMUSIC.utils.http import get_http_session

try:
    from pytgcalls import velox as _velox_mod
except Exception:
    _velox_mod = None

_yt_log = logging.getLogger("YUKIIMUSIC.platforms.Youtube")

DEFAULT_VELOX_API = bool(getattr(config, "DEFAULT_VELOX_API", True))
VELOX_API_KEY = (
    os.environ.get("VELOX_API_KEY", "").strip()
    or getattr(config, "VELOX_API_KEY", "").strip()
)
VELOX_READY = bool(DEFAULT_VELOX_API and VELOX_API_KEY and _velox_mod is not None)

if DEFAULT_VELOX_API:
    if VELOX_READY:
        _yt_log.info("YouTube Engine: VELOX API (instant direct stream + fastvc prebuf)")
    else:
        _yt_log.warning(
            "YouTube Engine: DEFAULT_VELOX_API=True but VELOX_API_KEY missing — falling back to Yuki API/yt-dlp"
        )
else:
    _yt_log.info("YouTube Engine: DEFAULT (Yuki API / yt-dlp)")

YUKI_API_ENV = os.environ.get("YUKI_API", "").strip()
YUKI_API_URL = os.environ.get("YUKI_API_URL", "").strip() or (
    YUKI_API_ENV if YUKI_API_ENV.startswith(("http://", "https://")) else "https://music.yukiapi.site"
)
YUKI_BACKUP_API_URL = os.environ.get("YUKI_BACKUP_API_URL", "https://play.yukiapi.site").strip()
YUKI_API_KEY = os.environ.get("YUKI_API_KEY", "").strip() or (
    YUKI_API_ENV if (YUKI_API_ENV and not YUKI_API_ENV.startswith(("http://", "https://"))) else ""
)

# Backward-compatible module globals
API_URL = YUKI_API_URL
API_KEY = YUKI_API_KEY

DOWNLOAD_DIR = "downloads"


def _get_api_candidates():
    """Return ordered (url, key) pairs for Yuki Primary & Backup gateways."""
    candidates = []
    if YUKI_API_URL and YUKI_API_KEY:
        candidates.append((YUKI_API_URL, YUKI_API_KEY))
    if YUKI_BACKUP_API_URL and YUKI_API_KEY:
        pair = (YUKI_BACKUP_API_URL, YUKI_API_KEY)
        if pair not in candidates:
            candidates.append(pair)
    return candidates


def _format_duration_str(seconds) -> str:
    if not seconds:
        return "0:00"
    seconds = int(seconds)
    mins, secs = divmod(seconds, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def _ytdlp_search_sync(query: str, limit: int = 1):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    search_target = query if query.startswith(("http://", "https://")) else f"ytsearch{limit}:{query}"
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(search_target, download=False)
    entries = info.get("entries") if isinstance(info, dict) and "entries" in info else [info]
    results = []
    for entry in entries or []:
        if not entry:
            continue
        vid = entry.get("id") or ""
        duration_sec = entry.get("duration") or 0
        thumb = entry.get("thumbnail") or (f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else "")
        results.append(
            {
                "title": entry.get("title") or "Unknown Title",
                "duration": entry.get("duration_string") or _format_duration_str(duration_sec),
                "id": vid,
                "link": entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={vid}",
                "thumbnails": [{"url": thumb}],
            }
        )
    return results


_SEARCH_CACHE: dict[tuple[str, int], tuple[float, list]] = {}
_SEARCH_CACHE_TTL = 300.0
_SEARCH_CACHE_MAX = 250
_VELOX_BY_ID: dict[str, tuple[float, dict]] = {}
_VELOX_BY_ID_TTL = 600.0


def _cache_velox_payload(payload: dict):
    if not isinstance(payload, dict):
        return
    vid = str(payload.get("id") or "").strip()
    if vid:
        if len(_VELOX_BY_ID) >= 512:
            _VELOX_BY_ID.pop(next(iter(_VELOX_BY_ID)))
        _VELOX_BY_ID[vid] = (time.monotonic() + _VELOX_BY_ID_TTL, payload)


async def _search_real_video_id(query: str):
    """Find a real widescreen YouTube music video ID fast (direct ytInitialData parse)."""
    q = (query or "").strip()
    if not q:
        return None
    # 1. PulseRustMusic-style direct HTTP scrape of YouTube search HTML (~100-350ms, no subprocess)
    try:
        import urllib.parse
        session = get_http_session()
        search_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}&hl=en"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        async with session.get(search_url, headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as resp:
            if resp.status == 200:
                html = await resp.text()
                m = re.search(r'"videoRenderer":\{"videoId":"([A-Za-z0-9_-]{11})"', html)
                if m:
                    return m.group(1)
    except Exception:
        pass
    # 2. Fallback: VideosSearch
    try:
        results = VideosSearch(q, limit=5)
        items = (await results.next()).get("result") or []
        for item in items:
            vid = item.get("id")
            channel_name = str((item.get("channel") or {}).get("name") or "").lower()
            title = str(item.get("title") or "").lower()
            if vid and not channel_name.endswith("- topic") and "auto-generated" not in title:
                return vid
        if items and items[0].get("id"):
            return items[0]["id"]
    except Exception:
        pass
    try:
        items = await asyncio.to_thread(_ytdlp_search_sync, q, 3)
        if items and items[0].get("id"):
            return items[0]["id"]
    except Exception:
        pass
    return None


def _is_square_art_track(payload: dict) -> bool:
    """Detect YouTube Music static square Art Tracks (e.g. 360x360, 1080x1080)."""
    for key in ("best_muxed", "best_video"):
        obj = payload.get(key)
        if isinstance(obj, dict):
            res = str(obj.get("resolution") or "").lower()
            if "x" in res:
                parts = res.split("x", 1)
                if parts[0].isdigit() and parts[1].isdigit():
                    w, h = int(parts[0]), int(parts[1])
                    if w > 0 and h > 0 and w == h:
                        return True
    artist = str(payload.get("artist") or "").lower()
    return artist.endswith("- topic")


async def _velox_search_single(query: str, for_video: bool = False):
    """Single-hop PulseRustMusic-style search + stream resolve via inbuilt Velox API.

    For `/vplay` text queries (`for_video=True`), resolve a real YouTube video ID
    first so Velox doesn't return a static square Art Track thumbnail video.
    """
    if not VELOX_READY:
        return None
    try:
        if not os.environ.get("VELOX_API_KEY") and VELOX_API_KEY:
            os.environ["VELOX_API_KEY"] = VELOX_API_KEY
        q = (query or "").strip()
        vid = _extract_video_id(q) if ("youtube.com" in q or "youtu.be" in q) else None
        if for_video and not (vid and len(vid) == 11):
            real_vid = await _search_real_video_id(q)
            if real_vid:
                vid = real_vid
        if vid and len(vid) == 11:
            cached = _VELOX_BY_ID.get(vid)
            if cached and cached[0] > time.monotonic():
                payload = cached[1]
            else:
                payload = await _velox_mod.resolve(video_id=vid)
        else:
            payload = await _velox_mod.resolve(q)
        if not isinstance(payload, dict) or not payload.get("ok", True):
            return None
        pid = str(payload.get("id") or "").strip()
        if not pid:
            return None
        _cache_velox_payload(payload)
        dur_raw = payload.get("duration") or 0
        dur_str = dur_raw if isinstance(dur_raw, str) else _format_duration_str(dur_raw)
        thumb = payload.get("thumbnail") or f"https://i.ytimg.com/vi/{pid}/hqdefault.jpg"
        artist = payload.get("artist") or payload.get("channel") or "Unknown Artist"
        return [
            {
                "title": payload.get("title") or "Unknown Title",
                "duration": dur_str,
                "id": pid,
                "link": f"https://www.youtube.com/watch?v={pid}",
                "channel": {"name": artist if isinstance(artist, str) else "Unknown Artist"},
                "thumbnails": [{"url": thumb}],
            }
        ]
    except Exception as exc:
        _yt_log.warning("Velox search failed for %r: %s — falling back", query, exc)
        return None


async def _oembed_metadata(url: str):
    """Fetch basic YouTube metadata via oEmbed (works on datacenter IPs without cookies)."""
    if not url.startswith(("http://", "https://")):
        return []
    try:
        session = get_http_session()
        oembed_url = f"https://www.youtube.com/oembed?url={url}&format=json"
        async with session.get(oembed_url, timeout=aiohttp.ClientTimeout(total=8)) as resp:
            if resp.status != 200:
                return []
            info = await resp.json()
            vid = url.split("v=")[-1].split("&")[0] if "v=" in url else url.rstrip("/").split("/")[-1]
            return [
                {
                    "title": info.get("title") or "Unknown Title",
                    "duration": "0:00",
                    "id": vid,
                    "link": url,
                    "channel": {"name": info.get("author_name") or "Unknown Artist"},
                    "thumbnails": [{"url": info.get("thumbnail_url") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}],
                }
            ]
    except Exception:
        return []


async def _search_youtube(query: str, limit: int = 1, for_video: bool = False):
    cache_key = (query, limit, for_video)
    now = time.monotonic()
    cached = _SEARCH_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _SEARCH_CACHE_TTL:
        return cached[1]

    data = []
    # 1. Single-hop Velox resolve (PulseRustMusic-style: search + stream URL in 1 call!)
    if VELOX_READY and limit == 1:
        data = await _velox_search_single(query, for_video=for_video) or []
    if not data:
        try:
            results = VideosSearch(query, limit=limit)
            data = (await results.next()).get("result") or []
        except Exception:
            pass
    if not data:
        try:
            data = await asyncio.to_thread(_ytdlp_search_sync, query, limit)
        except Exception:
            data = []
    if not data:
        data = await _oembed_metadata(query)

    if data:
        if len(_SEARCH_CACHE) >= _SEARCH_CACHE_MAX:
            _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)))
        _SEARCH_CACHE[cache_key] = (now, data)
    return data


def time_to_seconds(time):
    stringt = str(time)
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(stringt.split(":"))))


def _ytdlp_download_sync(video_id: str, file_path: str, media_type: str) -> str:
    """Fallback downloader using yt-dlp when Yuki API fails."""
    url = video_id if video_id.startswith(("http://", "https://")) else f"https://www.youtube.com/watch?v={video_id}"
    if media_type == "video":
        ydl_opts = {
            "format": "best[height<=480][ext=mp4]/best[ext=mp4]/best",
            "outtmpl": file_path,
            "merge_output_format": "mp4",
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
        }
    else:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(DOWNLOAD_DIR, f"{video_id}.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "128",
                }
            ],
        }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
    if os.path.exists(file_path) and os.path.getsize(file_path) > 10000:
        return file_path
    return None


async def _download_via_api(
    video_id: str,
    file_path: str,
    media_type: str,
    quality: str,
    timeout_total: int,
) -> str:
    # 1. Try Yuki API (Primary & Backup)
    session = get_http_session()
    for base_url, key in _get_api_candidates():
        try:
            stream_url = f"{base_url}/stream/{video_id}?key={key}&type={media_type}&quality={quality}"
            async with session.get(stream_url, timeout=aiohttp.ClientTimeout(total=timeout_total)) as resp:
                if resp.status != 200:
                    continue
                with open(file_path, "wb") as f:
                    async for chunk in resp.content.iter_chunked(131072):
                        f.write(chunk)

            if os.path.exists(file_path) and os.path.getsize(file_path) > 10000:
                return file_path
        except Exception:
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except Exception:
                    pass

    # 2. Fallback to yt-dlp
    try:
        return await asyncio.to_thread(_ytdlp_download_sync, video_id, file_path, media_type)
    except Exception:
        return None


def _extract_video_id(link: str) -> str:
    raw = (link or "").strip()
    if "v=" in raw:
        return raw.split("v=")[-1].split("&")[0]
    if "youtu.be/" in raw:
        return raw.split("youtu.be/")[-1].split("?")[0].split("&")[0]
    return raw


def _pick_muxed_velox_video_url(payload: dict):
    """Pick a muxed (video+audio) MP4 URL so AudioVideoPiped(url) plays with sound."""
    bm = payload.get("best_muxed")
    if isinstance(bm, dict):
        url = bm.get("url") or bm.get("proxy_url")
        if url:
            return url
    streams = payload.get("video_streams") or []
    for preferred_itag in (22, 18):
        for s in streams:
            if not isinstance(s, dict):
                continue
            if int(s.get("itag") or 0) == preferred_itag:
                url = s.get("url") or s.get("proxy_url")
                if url:
                    return url
    for s in streams:
        if not isinstance(s, dict):
            continue
        mime = str(s.get("mime") or "").lower()
        acodec = s.get("acodec") or s.get("audio_codec")
        if ("mp4" in mime and (s.get("has_audio") or acodec)) and (s.get("url") or s.get("proxy_url")):
            return s.get("url") or s.get("proxy_url")
    return None


async def _resolve_velox_stream(video_id: str, media_type: str):
    if not VELOX_READY:
        return None
    try:
        # Ensure py-calls inbuilt velox sees the exact VELOX_API_KEY
        if not os.environ.get("VELOX_API_KEY") and VELOX_API_KEY:
            os.environ["VELOX_API_KEY"] = VELOX_API_KEY
        cached = _VELOX_BY_ID.get(video_id)
        if cached and cached[0] > time.monotonic():
            payload = cached[1]
        else:
            payload = await _velox_mod.resolve(video_id=video_id)
            if isinstance(payload, dict) and payload.get("ok", True):
                _cache_velox_payload(payload)
        if not isinstance(payload, dict) or not payload.get("ok", True):
            return None
        if media_type == "audio":
            return _velox_mod.extract_audio_url(payload)
        # If cached payload is a static square Art Track, swap to a real music video ID!
        if _is_square_art_track(payload):
            title = str(payload.get("title") or "").strip()
            artist = str(payload.get("artist") or "").strip()
            if title:
                real_vid = await _search_real_video_id(f"{title} {artist} official video".strip())
                if real_vid and real_vid != video_id:
                    real_payload = await _velox_mod.resolve(video_id=real_vid)
                    if isinstance(real_payload, dict) and real_payload.get("ok", True):
                        _cache_velox_payload(real_payload)
                        real_url = _pick_muxed_velox_video_url(real_payload)
                        if real_url:
                            return real_url
        return _pick_muxed_velox_video_url(payload)
    except Exception as exc:
        _yt_log.warning("Velox resolve failed for %s (%s): %s — falling back", video_id, media_type, exc)
        return None


async def download_song(link: str) -> str:
    video_id = _extract_video_id(link)
    if not video_id or len(video_id) < 3:
        return None

    # 1. Instant direct stream via inbuilt Velox API when DEFAULT_VELOX_API=True
    if VELOX_READY:
        direct_url = await _resolve_velox_stream(video_id, "audio")
        if direct_url:
            return direct_url

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp3")

    if os.path.exists(file_path) and os.path.getsize(file_path) > 10000:
        return file_path

    return await _download_via_api(video_id, file_path, "audio", "128", 300)


async def download_video(link: str) -> str:
    video_id = _extract_video_id(link)
    if not video_id or len(video_id) < 3:
        return None

    # 1. Instant direct muxed MP4 via Velox when available
    if VELOX_READY:
        direct_url = await _resolve_velox_stream(video_id, "video")
        if direct_url:
            return direct_url

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")

    if os.path.exists(file_path) and os.path.getsize(file_path) > 10000:
        return file_path

    return await _download_via_api(video_id, file_path, "video", "480", 600)


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return bool(re.search(self.regex, link))

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        for message in messages:
            if message.entities:
                for entity in message.entities:
                    if entity.type == MessageEntityType.URL:
                        text = message.text or message.caption
                        return text[entity.offset: entity.offset + entity.length]
            elif message.caption_entities:
                for entity in message.caption_entities:
                    if entity.type == MessageEntityType.TEXT_LINK:
                        return entity.url
        return None

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        for result in await _search_youtube(link, limit=1):
            title = result["title"]
            duration_min = result["duration"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
            vidid = result["id"]
            duration_sec = int(time_to_seconds(duration_min)) if duration_min else 0
            return title, duration_min, duration_sec, thumbnail, vidid
        raise ValueError("No results found")

    async def title(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        for result in await _search_youtube(link, limit=1):
            return result["title"]

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        for result in await _search_youtube(link, limit=1):
            return result["duration"]

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        for result in await _search_youtube(link, limit=1):
            return result["thumbnails"][0]["url"].split("?")[0]

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            downloaded_file = await download_video(link)
            if downloaded_file:
                return 1, downloaded_file
            return 0, "Video download failed"
        except Exception as e:
            return 0, f"Video download error: {e}"

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            plist = await Playlist.get(link)
        except Exception:
            return []
        videos = plist.get("videos") or []
        ids = []
        for data in videos[:limit]:
            if not data:
                continue
            vid = data.get("id")
            if not vid:
                continue
            ids.append(vid)
        return ids

    async def track(self, link: str, videoid: Union[bool, str] = None, for_video: bool = False):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        for result in await _search_youtube(link, limit=1, for_video=for_video):
            title = result["title"]
            duration_min = result["duration"]
            vidid = result["id"]
            yturl = result["link"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
            track_details = {
                "title": title,
                "link": yturl,
                "vidid": vidid,
                "duration_min": duration_min,
                "thumb": thumbnail,
            }
            return track_details, vidid
        raise ValueError("No track found")

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        ytdl_opts = {"quiet": True}
        ydl = yt_dlp.YoutubeDL(ytdl_opts)
        with ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for format in r["formats"]:
                try:
                    if "dash" not in str(format["format"]).lower():
                        formats_available.append(
                            {
                                "format": format["format"],
                                "filesize": format.get("filesize"),
                                "format_id": format["format_id"],
                                "ext": format["ext"],
                                "format_note": format["format_note"],
                                "yturl": link,
                            }
                        )
                except Exception:
                    continue
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        result = await _search_youtube(link, limit=10)
        title = result[query_type]["title"]
        duration_min = result[query_type]["duration"]
        vidid = result[query_type]["id"]
        thumbnail = result[query_type]["thumbnails"][0]["url"].split("?")[0]
        return title, duration_min, thumbnail, vidid

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
    ) -> str:
        if videoid:
            link = self.base + link
        try:
            if video:
                downloaded_file = await download_video(link)
            else:
                downloaded_file = await download_song(link)
            if downloaded_file:
                # For http(s) direct stream URLs, mark direct=False so queued tracks
                # re-resolve via Velox cache (never stalling on expired CDN URLs).
                is_local = not downloaded_file.startswith(("http://", "https://"))
                return downloaded_file, is_local
            return None, False
        except Exception:
            return None, False


YouTube = YouTubeAPI()
