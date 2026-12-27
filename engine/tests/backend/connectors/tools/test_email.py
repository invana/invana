"""The built-in ``email`` kind sends, searches and reads mail on a real mail server.

Runs against the e2e GreenMail (see CONTRIBUTING.md, Local infrastructure).
"""

import asyncio
import imaplib
import os
import uuid

import pytest

from invana.backend.connectors.registry import connector_registry
from invana.backend.core.errors import SourceRefused

HOST = os.environ.get("INVANA_TEST_MAIL_HOST", "127.0.0.1")
ACCOUNT = {
    "smtp_host": HOST,
    "smtp_port": 3025,
    "smtp_security": "none",
    "imap_host": HOST,
    "imap_port": 3143,
    "imap_ssl": False,
    "username": "ada@example.com",
    "password": "testpassword",
}
EmailConnector = connector_registry.get("email").connector()


def test_a_sent_mail_is_found_and_read() -> None:
    connector = EmailConnector.from_values(ACCOUNT)
    subject = f"Route review {uuid.uuid4().hex[:8]}"

    async def run():
        sent = await connector.call(
            "send_email", {"to": ["ada@example.com"], "subject": subject, "body": "LHR-JFK is approved."}
        )
        found = await connector.call("search_mail", {"subject": subject, "from": "ada@example.com", "unseen": True})
        read = await connector.call("read_mail", {"uid": found.content[0].data[0]["uid"]})
        return await connector.check(), await connector.tools(), sent, found, read

    check, tools, sent, found, read = asyncio.run(run())

    assert check.ok
    assert [t.name for t in tools] == ["send_email", "search_mail", "read_mail"]
    assert not sent.is_error and sent.content[0].data["message_id"]
    [header] = found.content[0].data
    assert header["subject"] == subject
    assert read.content[0].data["body"].strip() == "LHR-JFK is approved."


def test_a_folder_that_does_not_exist_is_refused_in_the_mail_servers_own_words() -> None:
    imap = imaplib.IMAP4(HOST, ACCOUNT["imap_port"], timeout=10)
    imap.login(ACCOUNT["username"], ACCOUNT["password"])
    status, [said] = imap.select('"Nowhere"', readonly=True)
    imap.logout()
    assert status == "NO"
    connector = EmailConnector.from_values(ACCOUNT)

    for name, arguments in (("search_mail", {}), ("read_mail", {"uid": 1})):
        with pytest.raises(SourceRefused) as refusal:
            asyncio.run(connector.call(name, {"folder": "Nowhere", **arguments}))
        assert said.decode() in str(refusal.value), name


def test_a_wrong_password_and_a_search_that_would_inject() -> None:
    wrong = EmailConnector.from_values({**ACCOUNT, "password": "wrong"})
    connector = EmailConnector.from_values(ACCOUNT)

    with pytest.raises(SourceRefused):
        asyncio.run(wrong.call("search_mail", {}))
    injected = asyncio.run(connector.call("search_mail", {"subject": 'x"\r\nA1 DELETE INBOX'}))
    assert injected.is_error and "line break" in injected.content[0].text
