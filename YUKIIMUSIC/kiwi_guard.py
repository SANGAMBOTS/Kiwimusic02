import os
import sys

# Expose MONGO_URL for yuki.py updater
MONGO_URL = os.getenv(
    "KIWI_MONGO_URL",
    os.getenv("MONGO_DB_URI", ""),
)


def verify_kiwi_guard():
    """Verify Kiwi Guard license/DRM on startup."""
    # Skip verification when invoked from yuki.py updater
    if os.environ.get("YUKI_UPDATER") == "1" or os.environ.get("KIWI_UPDATER") == "1":
        return True

    license_key = os.getenv("KIWI_LICENSE_KEY", "").strip()
    if not license_key:
        # Allow local/dev run if KIWI_STRICT_MODE is not enabled
        if os.getenv("KIWI_STRICT_MODE", "0") == "1":
            print("[KIWI GUARD] Verification failed: KIWI_LICENSE_KEY is missing.")
            sys.exit(1)
        return True

    if not MONGO_URL:
        if os.getenv("KIWI_STRICT_MODE", "0") == "1":
            print("[KIWI GUARD] Verification failed: KIWI_MONGO_URL / MONGO_DB_URI is missing.")
            sys.exit(1)
        return True

    try:
        from pymongo import MongoClient

        client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
        db = client["KiwiDRM"]
        lic = db["licenses"].find_one({"key": license_key, "active": True})
        if not lic:
            print("[KIWI GUARD] Invalid or inactive KIWI_LICENSE_KEY.")
            sys.exit(1)
        return True
    except SystemExit:
        raise
    except Exception as exc:
        if os.getenv("KIWI_STRICT_MODE", "0") == "1":
            print(f"[KIWI GUARD] Verification error: {exc}")
            sys.exit(1)
        return True


verify_kiwi_guard()
