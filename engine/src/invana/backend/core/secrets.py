"""Encrypting the secrets Invana stores, such as a connection's password.

``SecretBox`` encrypts a dict of strings with ``INVANA_ENCRYPTION_KEY`` (a Fernet
key: AES with an HMAC, so tampering is detected). Changing the key makes what
was stored with the old one unreadable::

    box = SecretBox(settings.encryption_key)
    token = box.encrypt({"password": "…"})
    box.decrypt(token)  # {"password": "…"}

Generate a production key with
``python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"``.
"""

import json

from cryptography.fernet import Fernet, InvalidToken

from invana.backend.core.errors import InvanaError


class SecretBox:
    """Encrypts and decrypts dicts of secrets with one key."""

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode())

    def encrypt(self, secrets: dict[str, str]) -> bytes:
        """Return ``secrets`` encrypted."""
        return self._fernet.encrypt(json.dumps(secrets).encode())

    def decrypt(self, token: bytes) -> dict[str, str]:
        """Return the secrets in ``token``; a token from another key is an error."""
        try:
            return json.loads(self._fernet.decrypt(token))
        except InvalidToken as error:
            raise InvanaError("Stored secrets cannot be read with the current INVANA_ENCRYPTION_KEY.") from error
