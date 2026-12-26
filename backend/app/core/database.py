from __future__ import annotations

from typing import Any

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING

from app.core.config import get_settings


class DatabaseManager:
    """Manages async Motor client lifecycle and MongoDB index creation."""

    def __init__(self) -> None:
        self.client: AsyncIOMotorClient[Any] | None = None
        self.db: AsyncIOMotorDatabase[Any] | None = None

    async def connect(self) -> None:
        if self.db is not None:
            return
        settings = get_settings()
        self.client = AsyncIOMotorClient(
            settings.mongodb_uri,
            serverSelectionTimeoutMS=5000,
        )
        self.db = self.client[settings.mongodb_db_name]
        await self.ensure_indexes()

    async def disconnect(self) -> None:
        if self.client is not None:
            self.client.close()
        self.client = None
        self.db = None

    def set_database(self, db: AsyncIOMotorDatabase[Any]) -> None:
        """Inject an explicit database instance (useful for testing)."""
        self.db = db

    async def ensure_indexes(self) -> None:
        if self.db is None:
            return
        await self.db.users.create_index([("email", ASCENDING)], unique=True)
        await self.db.master_profiles.create_index([("userId", ASCENDING)], unique=True)
        await self.db.resumes.create_index([("userId", ASCENDING), ("updatedAt", DESCENDING)])

    async def ping(self) -> bool:
        if self.db is None:
            return False
        try:
            await self.db.command("ping")
            return True
        except Exception:
            return False


db_manager = DatabaseManager()


def get_db() -> AsyncIOMotorDatabase[Any]:
    if db_manager.db is None:
        raise RuntimeError("Database has not been initialized.")
    return db_manager.db
