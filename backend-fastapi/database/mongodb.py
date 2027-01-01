import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient


@lru_cache(maxsize=1)
def get_database():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    client = MongoClient(os.environ["MONGODB_URI"])
    client.admin.command("ping")
    # MONGODB_DB picks a database per environment (staging/prod); default is the one in the URI.
    return client.get_database(os.getenv("MONGODB_DB") or None)


def get_collection(name="judgements"):
    return get_database()[name]
