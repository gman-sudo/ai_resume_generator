from __future__ import annotations

import asyncio
import re
import uuid
from abc import ABC, abstractmethod
from pathlib import Path

import boto3

from app.core.config import get_settings

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(filename: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", Path(filename).name).strip("._")
    return cleaned or "file"


class StorageBackend(ABC):
    @abstractmethod
    async def save(
        self,
        user_id: str,
        folder: str,
        filename: str,
        data: bytes,
        content_type: str,
    ) -> str:
        """Persist bytes and return an opaque storage key."""

    @abstractmethod
    async def read(self, storage_key: str) -> bytes:
        """Read bytes for a stored object key."""

    @abstractmethod
    async def delete(self, storage_key: str) -> None:
        """Delete a stored object if present."""


class LocalStorageBackend(StorageBackend):
    def __init__(self, base_dir: str) -> None:
        self.base_path = Path(base_dir).resolve()
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _resolve_key(self, storage_key: str) -> Path:
        candidate = (self.base_path / storage_key).resolve()
        if not candidate.is_relative_to(self.base_path):
            raise ValueError("Invalid storage path traversal attempt.")
        return candidate

    async def save(
        self,
        user_id: str,
        folder: str,
        filename: str,
        data: bytes,
        content_type: str,
    ) -> str:
        key = f"{user_id}/{folder}/{uuid.uuid4().hex}_{_safe_filename(filename)}"
        target = self._resolve_key(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(target.write_bytes, data)
        return key

    async def read(self, storage_key: str) -> bytes:
        target = self._resolve_key(storage_key)
        return await asyncio.to_thread(target.read_bytes)

    async def delete(self, storage_key: str) -> None:
        target = self._resolve_key(storage_key)
        if target.exists():
            await asyncio.to_thread(target.unlink)


class S3StorageBackend(StorageBackend):
    """S3-compatible storage backend (AWS S3 or Cloudflare R2)."""

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.s3_bucket_name:
            raise RuntimeError("S3_BUCKET_NAME must be configured when STORAGE_BACKEND=s3.")
        self.bucket = settings.s3_bucket_name
        client_kwargs: dict[str, str] = {"region_name": settings.s3_region}
        if settings.s3_endpoint_url:
            client_kwargs["endpoint_url"] = settings.s3_endpoint_url
        if settings.aws_access_key_id and settings.aws_secret_access_key:
            client_kwargs["aws_access_key_id"] = settings.aws_access_key_id
            client_kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
        self._client = boto3.client("s3", **client_kwargs)

    async def save(
        self,
        user_id: str,
        folder: str,
        filename: str,
        data: bytes,
        content_type: str,
    ) -> str:
        key = f"{user_id}/{folder}/{uuid.uuid4().hex}_{_safe_filename(filename)}"
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return key

    async def read(self, storage_key: str) -> bytes:
        def _get() -> bytes:
            resp = self._client.get_object(Bucket=self.bucket, Key=storage_key)
            return resp["Body"].read()

        return await asyncio.to_thread(_get)

    async def delete(self, storage_key: str) -> None:
        await asyncio.to_thread(
            self._client.delete_object,
            Bucket=self.bucket,
            Key=storage_key,
        )


def get_storage_backend() -> StorageBackend:
    settings = get_settings()
    if settings.storage_backend == "s3":
        return S3StorageBackend()
    return LocalStorageBackend(settings.local_storage_dir)
