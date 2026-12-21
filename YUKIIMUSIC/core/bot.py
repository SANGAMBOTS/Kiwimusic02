# Copyright (c) 2025 @SUDEEPBOTS <HellfireDevs>
# Location: delhi,noida
#
# All rights reserved.
#
# This code is the intellectual SUDEEPBOTS.
# You are not allowed to copy, modify, redistribute, or use this
# code for commercial or personal projects without explicit permission.
#
# Allowed:
# - Forking for personal learning
# - Submitting improvements via pull requests
#
# Not Allowed:
# - Claiming this code as your own
# - Re-uploading without credit or permission
# - Selling or using commercially
#
# Contact for permissions:
# Email: sudeepgithub@gmail.com

import asyncio
import hashlib
import os
import YUKIIMUSIC.kiwi_guard
from pyrogram import Client, errors
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import FloodWait
from pyrogram.storage import SQLiteStorage

import config

from ..logging import LOGGER


def _token_key() -> str:
    return hashlib.sha256((config.BOT_TOKEN or "").encode("utf-8")).hexdigest()[:24]


def _load_cached_session_sync():
    env_sess = (os.getenv("BOT_SESSION_STRING") or "").strip()
    if env_sess:
        return env_sess, "env"
    if not getattr(config, "MONGO_DB_URI", None) or not getattr(config, "BOT_TOKEN", None):
        return None, None
    client = None
    try:
        from pymongo import MongoClient

        client = MongoClient(config.MONGO_DB_URI, serverSelectionTimeoutMS=4000)
        doc = client.Anon.bot_session_store.find_one({"_id": _token_key()})
        if doc and doc.get("session_string"):
            return doc["session_string"], "mongo"
    except Exception as exc:
        LOGGER(__name__).warning(f"Bot session RAM cache read skipped: {type(exc).__name__}")
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
    return None, None


async def _save_cached_session(session_string: str):
    if not session_string or not getattr(config, "BOT_TOKEN", None):
        return
    try:
        from .mongo import mongodb

        await mongodb.bot_session_store.update_one(
            {"_id": _token_key()},
            {"$set": {"session_string": session_string}},
            upsert=True,
        )
        LOGGER(__name__).info("Bot session string cached in MongoDB (RAM-only, no more token logins).")
    except Exception as exc:
        LOGGER(__name__).warning(f"Bot session cache save skipped: {type(exc).__name__}")


async def _clear_cached_session():
    if not getattr(config, "BOT_TOKEN", None):
        return
    try:
        from .mongo import mongodb

        await mongodb.bot_session_store.delete_one({"_id": _token_key()})
    except Exception:
        pass


class YUKII(Client):
    def __init__(self):
        LOGGER(__name__).info("Starting Bot...")
        saved_session, source = _load_cached_session_sync()
        self._loaded_session_source = source
        if saved_session:
            LOGGER(__name__).info(f"Loaded cached bot session into RAM (source={source}) — skipping bot_token login.")
        super().__init__(
            name="TIDALXMUSIC",
            api_id=config.API_ID,
            api_hash=config.API_HASH,
            bot_token=config.BOT_TOKEN,
            session_string=saved_session,
            in_memory=True,
            max_concurrent_transmissions=7,
        )

    async def start(self):
        auth_reset_done = False
        while True:
            try:
                await super().start()
                break
            except (
                errors.AuthKeyUnregistered,
                errors.AuthKeyDuplicated,
                errors.SessionRevoked,
                errors.SessionExpired,
                errors.UserDeactivated,
                errors.Unauthorized,
            ) as auth_err:
                if self._loaded_session_source and not auth_reset_done:
                    auth_reset_done = True
                    LOGGER(__name__).warning(
                        f"Cached bot session invalid ({type(auth_err).__name__}); clearing cache and logging in once with bot_token."
                    )
                    await _clear_cached_session()
                    self._loaded_session_source = None
                    self.session_string = None
                    self.storage = SQLiteStorage(self.name, workdir=self.workdir, in_memory=True)
                    continue
                raise
            except FloodWait as e:
                wait_sec = int(getattr(e, "value", 60)) + 5
                LOGGER(__name__).warning(
                    f"FloodWait on bot login: waiting {wait_sec} seconds before retrying..."
                )
                await asyncio.sleep(wait_sec)

        # Persist fresh session string to MongoDB so restarts never hit ImportBotAuthorization again.
        if self._loaded_session_source is None:
            try:
                sess = await self.export_session_string()
                await _save_cached_session(sess)
                self._loaded_session_source = "mongo"
            except Exception as exc:
                LOGGER(__name__).warning(f"Failed to export bot session string: {type(exc).__name__}")

        self.id = self.me.id
        self.name = self.me.first_name + " " + (self.me.last_name or "")
        self.username = self.me.username
        self.mention = self.me.mention

        try:
            await self.send_message(
                chat_id=config.LOGGER_ID,
                text=f"<u><b>» {self.mention} ʙᴏᴛ sᴛᴀʀᴛᴇᴅ :</b><u>\n\nɪᴅ : <code>{self.id}</code>\nɴᴀᴍᴇ : {self.name}\nᴜsᴇʀɴᴀᴍᴇ : @{self.username}",
            )
        except (errors.ChannelInvalid, errors.PeerIdInvalid):
            LOGGER(__name__).error(
                "Bot has failed to access the log group/channel. Make sure that you have added your bot to your log group/channel."
            )
            exit()
        except Exception as ex:
            LOGGER(__name__).error(
                f"Bot has failed to access the log group/channel.\n  Reason : {type(ex).__name__}."
            )
            exit()

        a = await self.get_chat_member(config.LOGGER_ID, self.id)
        if a.status != ChatMemberStatus.ADMINISTRATOR:
            LOGGER(__name__).error(
                "Please promote your bot as an admin in your log group/channel."
            )
            exit()
        LOGGER(__name__).info(f"Music Bot Started as {self.name}")

    async def stop(self):
        await super().stop()
