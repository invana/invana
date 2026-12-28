"""The evidence pack: a person's policies, their history and a period's activity, as a ZIP an auditor can verify.

Each file is hashed (SHA-256) into ``manifest.json``, and the manifest is signed with the install's Ed25519 key
(``manifest.sig``); the key pair is made on first use and its private half kept encrypted. A pack never holds a
value, a stand-in, sent text or a record id: a Which records filter keeps its property and op, without its value::

    pack = await evidence_pack(session, box, principal, since=day, until=today)  # bytes of the ZIP
    keys = await signing_keys(session)                                 # the public keys that signed packs
    verify(pack, keys[0].public_key)                                   # True; False once any file changed
"""

import base64
import csv
import hashlib
import io
import json
import uuid
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessEvent
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.activity import window
from invana.backend.policies.models import InstallKey, RunStep
from invana.backend.policies.store import list_policies

FILES = ("policies.json", "history.csv", "activity.csv")
# What a policy's Which records filters compare with: a value from the data, which can be a record's id.
FILTER_VALUES = {"records": {"__all__": {"where": {"__all__": {"value"}}}}}


class SigningKey(BaseModel):
    """A public key that signs evidence packs."""

    id: uuid.UUID
    public_key: str  # PEM
    created_at: datetime


async def _install_key(session: AsyncSession, box: SecretBox) -> tuple[InstallKey, Ed25519PrivateKey]:
    """The newest install key with its private half, made when there is none."""
    row = await session.scalar(select(InstallKey).order_by(InstallKey.created_at.desc()).limit(1))
    if row is None:
        private = Ed25519PrivateKey.generate()
        pem = private.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ).decode()
        public = private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        row = InstallKey(public_key=public.decode(), private_key=box.encrypt({"pem": pem}))
        session.add(row)
        await session.flush()
        await session.refresh(row)
        return row, private
    loaded = serialization.load_pem_private_key(box.decrypt(row.private_key)["pem"].encode(), password=None)
    assert isinstance(loaded, Ed25519PrivateKey)
    return row, loaded


async def signing_keys(session: AsyncSession) -> list[SigningKey]:
    """Every public key that has signed packs, newest first."""
    rows = await session.scalars(select(InstallKey).order_by(InstallKey.created_at.desc()))
    return [SigningKey(id=r.id, public_key=r.public_key, created_at=r.created_at) for r in rows]


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode()


async def evidence_pack(
    session: AsyncSession,
    box: SecretBox,
    principal: Principal,
    *,
    since: date | None = None,
    until: date | None = None,
    tz: ZoneInfo | None = None,
) -> bytes:
    """The caller's ZIP for a period: their policies as they stand, their policy changes and their steps by day. The
    days are the person's in ``tz`` (UTC without one), named in the manifest."""
    local = tz or ZoneInfo("UTC")
    since, until, start, end = window(since, until, local)
    policies = [p.model_dump(mode="json", exclude=FILTER_VALUES) for p in await list_policies(session, principal)]
    history = await session.scalars(
        select(AccessEvent)
        .where(
            AccessEvent.action == AccessAction.POLICY_CHANGED,
            AccessEvent.user_id == principal.user_id,
            AccessEvent.occurred_at >= start,
            AccessEvent.occurred_at < end,
        )
        .order_by(AccessEvent.id)
    )
    # Steps by the hour since the window's first midnight, then each hour's day in ``local``: the person's days,
    # with no zone name the database must know.
    hour = func.floor(func.extract("epoch", RunStep.created_at - start) / 3600)
    by_hour = await session.execute(
        select(hour, RunStep.connection_id, RunStep.private, RunStep.kind, RunStep.state, func.count())
        .where(RunStep.user_id == principal.user_id, RunStep.created_at >= start, RunStep.created_at < end)
        .group_by(hour, RunStep.connection_id, RunStep.private, RunStep.kind, RunStep.state)
    )
    days: Counter[tuple[date, str, str, str, str]] = Counter()
    for h, connection, private, kind, state, n in by_hour:
        day = (start + timedelta(hours=int(h))).astimezone(local).date()
        days[(day, str(connection or ""), "" if private is None else str(private), kind.value, state.value)] += n
    activity = [(*key, n) for key, n in sorted(days.items())]
    files = {
        "policies.json": json.dumps(policies, indent=2, sort_keys=True).encode(),
        "history.csv": _csv(
            ["occurred_at", "username", "change", "policy", "showed_more"],
            [
                [
                    e.occurred_at.isoformat(),
                    e.username,
                    e.detail.get("change"),
                    e.detail.get("policy"),
                    e.detail.get("showed_more"),
                ]
                for e in history
            ],
        ),
        "activity.csv": _csv(
            ["day", "destination_id", "private", "kind", "state", "steps"],
            [[d, c, p, k, s, n] for d, c, p, k, s, n in activity],
        ),
    }
    key, private = await _install_key(session, box)
    manifest = json.dumps(
        {
            "since": since.isoformat(),
            "until": until.isoformat(),
            "tz": local.key,
            "key_id": str(key.id),
            "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        },
        indent=2,
        sort_keys=True,
    ).encode()
    signature = base64.b64encode(private.sign(manifest))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, data in files.items():
            pack.writestr(name, data)
        pack.writestr("manifest.json", manifest)
        pack.writestr("manifest.sig", signature)
    return out.getvalue()


def verify(pack: bytes, public_key: str) -> bool:
    """Whether ``pack``'s manifest is signed by ``public_key`` and every file matches its hash."""
    with zipfile.ZipFile(io.BytesIO(pack)) as z:
        manifest = z.read("manifest.json")
        signature = base64.b64decode(z.read("manifest.sig"))
        key = serialization.load_pem_public_key(public_key.encode())
        assert isinstance(key, Ed25519PublicKey)
        try:
            key.verify(signature, manifest)
        except InvalidSignature:
            return False
        hashes = json.loads(manifest)["files"]
        return all(hashlib.sha256(z.read(name)).hexdigest() == hashes[name] for name in FILES)
