import os
import secrets
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()


def generate_key(prefix: str = "KIWI") -> str:
    parts = [secrets.token_hex(2).upper() for _ in range(3)]
    return f"{prefix}-{'-'.join(parts)}"


def main():
    mongo_url = os.getenv("KIWI_MONGO_URL") or os.getenv("MONGO_DB_URI")
    if not mongo_url:
        print("Error: KIWI_MONGO_URL ya MONGO_DB_URI .env mein set nahi hai.")
        sys.exit(1)

    owner = input("Client/User ka naam (optional): ").strip() or "default"
    key = generate_key()

    client = MongoClient(mongo_url, serverSelectionTimeoutMS=5000)
    db = client["KiwiDRM"]
    db["licenses"].insert_one(
        {
            "key": key,
            "owner": owner,
            "active": True,
            "created_at": datetime.now(timezone.utc),
        }
    )

    print("\nLicense Key Generated & Saved to MongoDB (KiwiDRM.licenses):")
    print(f"KIWI_LICENSE_KEY={key}")


if __name__ == "__main__":
    main()
