"""The S3 connector: files in an S3 bucket, or in an S3-compatible store such as MinIO.

Uses ``boto3``; its client blocks, so every call runs in a worker thread. Files
are read and written only under the connection's ``prefix``::

    connector = S3Connector.from_values(
        {"bucket": "flight-logs", "endpoint_url": "http://minio:9000", "access_key_id": "…", "secret_access_key": "…"}
    )
    await connector.datasets()   # the .csv, .json and .jsonl files under the prefix

A new file is written with ``If-None-Match: *``, so a file another writer made
in the meantime is a ``Conflict``, never overwritten; one over ``PART`` bytes goes
up in parts, and a part upload that fails is aborted.

The keys are required, so a connection never borrows the engine host's own AWS
identity. A store that cannot be reached is ``SourceUnavailable``; one that
answers with an error (no such bucket, keys it does not accept) is
``SourceRefused``.
"""

import asyncio
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, HTTPClientError
from botocore.exceptions import ConnectionError as StoreConnectionError
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.datasets.files import FileConnector, StoredFile, readable
from invana.backend.core.errors import Conflict, SourceRefused, SourceUnavailable

CONNECT_TIMEOUT = 5  # seconds
READ_TIMEOUT = 10  # seconds
PART = 16_777_216  # bytes; a file larger than this goes up in parts of this size


def _status(error: ClientError) -> int:
    return int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))


class S3ConnectionSettings(BaseModel):
    """Which bucket, where its store is, and the keys to read it with."""

    bucket: str = Field(min_length=1, title="Bucket", description="The bucket's name, without s3://")
    prefix: str | None = Field(
        default=None, title="Prefix", description="Only files under this path; empty for the bucket"
    )
    region: str | None = Field(default=None, title="Region", description="Empty for the store's default")
    endpoint_url: str | None = Field(
        default=None, title="Endpoint URL", description="For S3-compatible stores such as MinIO; empty for AWS"
    )
    access_key_id: str = Field(
        min_length=1, title="Access key ID", description="A key that can list and read the bucket."
    )
    secret_access_key: SecretStr = Field(title="Secret access key", description="The key's secret.")


class S3Connector(FileConnector):
    """An S3 bucket's files, read as datasets."""

    config: S3ConnectionSettings

    def __init__(self, config: BaseModel) -> None:
        super().__init__(config)
        self._client: Any = None
        prefix = (self.config.prefix or "").strip("/")
        self._prefix = f"{prefix}/" if prefix else ""

    async def open(self) -> None:
        # Making a client reads no network, so a store that is down still opens.
        self._client = await asyncio.to_thread(
            boto3.session.Session().client,
            "s3",
            endpoint_url=self.config.endpoint_url or None,
            region_name=self.config.region or None,
            aws_access_key_id=self.config.access_key_id,
            aws_secret_access_key=self.config.secret_access_key.get_secret_value(),
            config=Config(
                connect_timeout=CONNECT_TIMEOUT,
                read_timeout=READ_TIMEOUT,
                retries={"max_attempts": 1},
                s3={"addressing_style": "path"} if self.config.endpoint_url else None,
            ),
        )

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    @contextmanager
    def _errors(self) -> Iterator[None]:
        """Tell a store that cannot be reached from one that answers with an error."""
        try:
            yield
        except (StoreConnectionError, HTTPClientError) as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error
        except (ClientError, BotoCoreError) as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error}") from error

    async def _call[T](self, call: Callable[[], T]) -> T:
        """Run blocking client calls in a worker thread, with store errors told apart."""
        if self._client is None:
            await self.open()
        with self._errors():
            return await asyncio.to_thread(call)

    async def version(self) -> str | None:
        response = await self._call(lambda: self._client.head_bucket(Bucket=self.config.bucket))
        return response["ResponseMetadata"]["HTTPHeaders"].get("server")

    async def _list(self, limit: int) -> list[StoredFile]:
        def walk() -> list[StoredFile]:
            files: list[StoredFile] = []
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self.config.bucket, Prefix=self._prefix
            )
            for page in pages:
                for item in page.get("Contents", []):
                    name = item["Key"][len(self._prefix) :]
                    if readable(name):
                        files.append(StoredFile(name=name, size=item["Size"]))
                        if len(files) == limit:
                            return files
            return files

        return await self._call(walk)

    async def _read(self, file: StoredFile, limit: int) -> bytes:
        if file.size == 0:  # a range of an empty object is refused
            return b""

        def get() -> bytes:
            response = self._client.get_object(
                Bucket=self.config.bucket, Key=self._prefix + file.name, Range=f"bytes=0-{limit - 1}"
            )
            return response["Body"].read()

        return await self._call(get)

    async def _stat(self, name: str) -> StoredFile | None:
        def head() -> StoredFile | None:
            try:
                found = self._client.head_object(Bucket=self.config.bucket, Key=self._prefix + name)
            except ClientError as error:
                if _status(error) == 404:
                    return None
                raise
            return StoredFile(name=name, size=found["ContentLength"])

        return await self._call(head)

    async def _get(self, name: str) -> BinaryIO:
        response = await self._call(lambda: self._client.get_object(Bucket=self.config.bucket, Key=self._prefix + name))
        return response["Body"]

    async def _put(self, name: str, source: BinaryIO, size: int, *, new: bool) -> None:
        key = self._prefix + name
        only_new = {"IfNoneMatch": "*"} if new else {}

        def whole() -> None:
            self._client.put_object(Bucket=self.config.bucket, Key=key, Body=source.read(), **only_new)

        def in_parts() -> None:
            upload = self._client.create_multipart_upload(Bucket=self.config.bucket, Key=key)["UploadId"]
            try:
                parts = []
                while body := source.read(PART):
                    number = len(parts) + 1
                    sent = self._client.upload_part(
                        Bucket=self.config.bucket, Key=key, UploadId=upload, PartNumber=number, Body=body
                    )
                    parts.append({"PartNumber": number, "ETag": sent["ETag"]})
                self._client.complete_multipart_upload(
                    Bucket=self.config.bucket, Key=key, UploadId=upload, MultipartUpload={"Parts": parts}, **only_new
                )
            except Exception:
                self._client.abort_multipart_upload(Bucket=self.config.bucket, Key=key, UploadId=upload)
                raise

        def write() -> None:
            try:
                whole() if size <= PART else in_parts()
            except ClientError as error:
                if new and _status(error) in (409, 412):
                    raise Conflict(f"{self.manifest.title} already holds {name!r}.") from error
                raise

        await self._call(write)

    async def _remove(self, name: str) -> None:
        await self._call(lambda: self._client.delete_object(Bucket=self.config.bucket, Key=self._prefix + name))
