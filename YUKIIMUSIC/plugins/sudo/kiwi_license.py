import os
import secrets
from datetime import datetime, timezone

from motor.motor_asyncio import AsyncIOMotorClient
from pyrogram import filters
from pyrogram.types import Message

import YUKIIMUSIC.kiwi_guard
import config
from YUKIIMUSIC import app


def _get_licenses_collection():
    mongo_url = os.getenv("KIWI_MONGO_URL") or config.MONGO_DB_URI
    client = AsyncIOMotorClient(mongo_url)
    return client["KiwiDRM"]["licenses"]


def _generate_key(prefix: str = "KIWI") -> str:
    parts = [secrets.token_hex(2).upper() for _ in range(3)]
    return f"{prefix}-{'-'.join(parts)}"


@app.on_message(filters.command(["genkey", "kiwigen"]) & filters.user(config.OWNER_ID))
async def generate_kiwi_key(client, message: Message):
    parts = message.text.split(maxsplit=1)
    owner_name = parts[1].strip() if len(parts) > 1 else "default"
    key = _generate_key()

    col = _get_licenses_collection()
    await col.insert_one(
        {
            "key": key,
            "owner": owner_name,
            "active": True,
            "created_at": datetime.now(timezone.utc),
        }
    )

    await message.reply_text(
        f"**KIWI License Generated**\n\n"
        f"**Client:** `{owner_name}`\n"
        f"**Key:** `{key}`\n\n"
        f"`.env` mein add karein:\n"
        f"`KIWI_LICENSE_KEY={key}`\n"
        f"`KIWI_STRICT_MODE=1`"
    )


@app.on_message(filters.command(["revokekey", "kiwirevoke"]) & filters.user(config.OWNER_ID))
async def revoke_kiwi_key(client, message: Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.reply_text("**Usage:** `/revokekey KIWI-XXXX-XXXX-XXXX`")

    key = parts[1].strip()
    col = _get_licenses_collection()
    res = await col.update_one({"key": key}, {"$set": {"active": False}})
    if res.matched_count == 0:
        return await message.reply_text(f"Key `{key}` database mein nahi mili.")

    await message.reply_text(f"Key `{key}` **revoke (deactivate)** kar di gayi hai.")


@app.on_message(filters.command(["listkeys", "kiwikeys"]) & filters.user(config.OWNER_ID))
async def list_kiwi_keys(client, message: Message):
    col = _get_licenses_collection()
    docs = await col.find().sort("created_at", -1).to_list(length=25)
    if not docs:
        return await message.reply_text("Abhi tak koi KIWI license key generate nahi hui hai.")

    lines = ["**KIWI License Keys (Latest 25):**\n"]
    for doc in docs:
        status = "Active" if doc.get("active") else "Revoked"
        lines.append(f"• `{doc.get('key')}` — **{doc.get('owner', 'default')}** [{status}]")

    await message.reply_text("\n".join(lines))
