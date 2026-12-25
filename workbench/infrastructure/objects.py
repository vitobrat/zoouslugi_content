"""Publish immutable version assets in MinIO and verify every restored file."""

import hashlib
import os
import tempfile
import threading
from pathlib import Path
from typing import BinaryIO

import urllib3
from minio import Minio
from minio.error import S3Error


class ObjectStoreError(RuntimeError):
    """The object store cannot durably publish or restore the requested bytes."""


def _secret(name: str) -> str:
    filename = os.getenv(f"{name}_FILE")
    return Path(filename).read_text().strip() if filename else os.getenv(name, "")


def _object_key(key: str) -> None:
    if not key or len(key.encode()) > 1024 or any(
        not part or part in {".", ".."} or "\\" in part or not part.isprintable()
        for part in key.split("/")
    ):
        raise ValueError("Недопустимый ключ объекта.")


class MinioObjects:
    """Use a content digest per logical key, never a mutable «latest» object."""

    def __init__(self, client: Minio | None, bucket: str):
        self.client = client
        self.bucket = bucket
        self._ready = False
        self._lock = threading.Lock()

    def _connected(self) -> Minio:
        if self.client is None:
            raise ObjectStoreError("Не настроены учётные данные MinIO.")
        return self.client

    def _ensure_bucket(self, client: Minio) -> None:
        with self._lock:
            if self._ready:
                return
            if not client.bucket_exists(self.bucket):
                try:
                    client.make_bucket(self.bucket)
                except S3Error as error:
                    if error.code not in {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}:
                        raise
            self._ready = True

    def put(self, path: Path, key: str, name: str) -> dict:
        """Verify metadata and readable bytes before confirming an upload."""
        _object_key(key)
        if not name or Path(name).name != name or "\\" in name or not name.isprintable():
            raise ValueError("Недопустимое имя файла.")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Нужен обычный файл.")
        client = self._connected()
        try:
            self._ensure_bucket(client)
            with path.open("rb") as stream:
                size = os.fstat(stream.fileno()).st_size
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
                remote = f"{key}/{digest}"
                _object_key(remote)
                stream.seek(0)
                client.put_object(self.bucket, remote, stream, size, metadata={"sha256": digest})
            saved = client.stat_object(self.bucket, remote)
            if saved.size != size or saved.metadata.get("x-amz-meta-sha256") != digest:
                raise ObjectStoreError("MinIO не подтвердил файл.")
            descriptor = {"name": name, "key": remote, "size": size, "sha256": digest}
            self._read_verified(descriptor)
        except (S3Error, urllib3.exceptions.HTTPError, OSError) as error:
            raise ObjectStoreError("MinIO не сохранил файл. Проверьте подключение и доступ к хранилищу.") from error
        return descriptor

    def _read_verified(self, descriptor: dict, handle: BinaryIO | None = None) -> None:
        """Hash a bounded stream, optionally staging verified downloads."""
        response = self._connected().get_object(self.bucket, descriptor["key"])
        try:
            digest, size = hashlib.sha256(), 0
            for chunk in response.stream(1024 * 1024):
                size += len(chunk)
                if size > descriptor["size"]:
                    raise ObjectStoreError("Размер сохранённого файла не совпадает.")
                digest.update(chunk)
                if handle is not None:
                    handle.write(chunk)
        finally:
            response.close()
            response.release_conn()
        if size != descriptor["size"] or digest.hexdigest() != descriptor["sha256"]:
            raise ObjectStoreError("Проверка содержимого сохранённого файла не прошла.")

    def fetch(self, descriptor: dict, destination: Path) -> None:
        """Atomically restore verified bytes; a partial transfer is never published."""
        key = descriptor["key"]
        _object_key(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
                temp = Path(handle.name)
                self._read_verified(descriptor, handle)
            temp.replace(destination)
        except (S3Error, urllib3.exceptions.HTTPError, OSError) as error:
            raise ObjectStoreError("Файл из MinIO недоступен. Проверьте подключение к хранилищу.") from error
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def from_env() -> MinioObjects:
    """Build the process-local adapter without network or implicit cloud credentials."""
    endpoint = os.getenv("PI_MINIO_ENDPOINT", "127.0.0.1:9000")
    bucket = os.getenv("PI_MINIO_BUCKET", "pi-studio")
    access = _secret("PI_MINIO_ACCESS_KEY")
    secret = _secret("PI_MINIO_SECRET_KEY")
    client = None
    if access and secret:
        client = Minio(
            endpoint, access_key=access, secret_key=secret,
            secure=os.getenv("PI_MINIO_SECURE", "false").lower() in {"1", "true", "yes"},
            http_client=urllib3.PoolManager(
                timeout=urllib3.Timeout(connect=5, read=90), maxsize=16,
                retries=urllib3.Retry(total=2, allowed_methods={"GET", "HEAD"}, backoff_factor=0.25),
            ),
        )
    return MinioObjects(client, bucket)
