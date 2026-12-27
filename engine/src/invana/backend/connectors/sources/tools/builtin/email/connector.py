"""The email connector: send over SMTP, search and read over IMAP, as one account.

Python's own ``smtplib`` and ``imaplib`` in a worker thread, so it reaches any
mail server (Exchange, Postfix, Gmail with an app password) and needs no driver.
Three tools::

    send_email   (write)  to, cc, subject, body           -> the message id
    search_mail  (read)   folder, from, subject, since, unseen, limit -> headers, newest first
    read_mail    (read)   folder, uid                     -> headers, plain-text body, attachment names

Without an IMAP host only ``send_email`` is offered. Search values are quoted
and may not hold line breaks, so they never become raw IMAP. Folders are opened
read-only and messages fetched with ``PEEK``, so reading marks nothing as seen.
"""

import asyncio
import email.utils
import imaplib
import re
import smtplib
import socket
import ssl
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as default_policy
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, ValidationError

from invana.backend.connectors.sources.tools.base import ToolConnector, ToolContent, ToolResult
from invana.backend.connectors.sources.tools.egress import check_egress, connect
from invana.backend.connectors.tools import Kind, Tool
from invana.backend.core.errors import SourceRefused, SourceUnavailable

TIMEOUT = 15  # seconds, for any one connection
MAX_BODY = 100 * 1024  # characters of a body returned
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class EmailSettings(BaseModel):
    """One mail account: where it sends, where it reads, and how it signs in."""

    smtp_host: str = Field(title="SMTP host", description="The server that sends mail, e.g. smtp.gmail.com")
    smtp_port: int = Field(default=587, ge=1, le=65535, title="SMTP port", description="587 for starttls, 465 for ssl.")
    smtp_security: Literal["starttls", "ssl", "none"] = Field(
        default="starttls", title="SMTP security", description="How mail to the SMTP server is encrypted."
    )
    imap_host: str | None = Field(default=None, title="IMAP host", description="Empty to send only.")
    imap_port: int = Field(default=993, ge=1, le=65535, title="IMAP port", description="993 over SSL, 143 without.")
    imap_ssl: bool = Field(default=True, title="IMAP over SSL", description="Off only for a local test server.")
    username: str = Field(title="Username", description="The mailbox to sign in as, usually its address.")
    password: SecretStr = Field(title="Password", description="An app password where the provider offers one.")
    from_address: str | None = Field(default=None, title="From address", description="Defaults to the username.")


class SendEmail(BaseModel):
    to: list[str] = Field(min_length=1)
    cc: list[str] = []
    subject: str
    body: str


class SearchMail(BaseModel):
    folder: str = "INBOX"
    sender: str | None = Field(default=None, alias="from")
    subject: str | None = None
    since: date | None = None
    unseen: bool = False
    limit: int = Field(default=20, ge=1, le=50)


class ReadMail(BaseModel):
    folder: str = "INBOX"
    uid: int = Field(ge=1)


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema(by_alias=True)


SEND = Tool(
    name="send_email",
    title="Send an email",
    description="Send a plain-text email from this account.",
    input_schema=_schema(SendEmail),
    kind=Kind.CREATE,
)
SEARCH = Tool(
    name="search_mail",
    title="Search mail",
    description="Find messages in a folder by sender, subject, date or unread; newest first.",
    input_schema=_schema(SearchMail),
    kind=Kind.READ,
    default_on=True,
)
READ = Tool(
    name="read_mail",
    title="Read an email",
    description="Read one message: its headers, plain-text body and attachment names.",
    input_schema=_schema(ReadMail),
    kind=Kind.READ,
    default_on=True,
)


def quote(value: str) -> str:
    """Quote a value for an IMAP command; a line break is refused, as it would end the command."""
    if "\r" in value or "\n" in value:
        raise ValueError("A search value may not hold a line break.")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _answered(answer: tuple[str, list[Any]]) -> list[Any]:
    """The data of an IMAP answer; ``imaplib`` returns a NO instead of raising it, so it is raised here, in the
    server's words."""
    status, data = answer
    if status != "OK":
        said = data[-1] if data else None
        raise imaplib.IMAP4.error(said.decode(errors="replace") if isinstance(said, bytes) else status)
    return data


def _text(message: EmailMessage) -> str:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    content = part.get_content()
    if part.get_content_subtype() == "html":
        content = re.sub(r"<[^>]+>", " ", content)
    return content[:MAX_BODY]


class _Smtp(smtplib.SMTP):
    """SMTP over a connection the egress rules checked."""

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return connect(host, port, timeout)


class _SmtpSsl(smtplib.SMTP_SSL):
    """SMTP over SSL, over a connection the egress rules checked."""

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return self.context.wrap_socket(connect(host, port, timeout), server_hostname=host)


class _Imap(imaplib.IMAP4):
    """IMAP over a connection the egress rules checked."""

    def _create_socket(self, timeout: float) -> socket.socket:
        return connect(self.host, self.port, timeout)


class _ImapSsl(imaplib.IMAP4_SSL):
    """IMAP over SSL, over a connection the egress rules checked."""

    def _create_socket(self, timeout: float) -> socket.socket:
        return self.ssl_context.wrap_socket(connect(self.host, self.port, timeout), server_hostname=self.host)


class EmailConnector(ToolConnector):
    """One mail account, over SMTP and IMAP."""

    config: EmailSettings

    async def open(self) -> None:
        """Nothing to start: each call signs in and out."""

    async def close(self) -> None:
        """Nothing held between calls."""

    @contextmanager
    def _errors(self) -> Any:
        title = self.manifest.title
        try:
            yield
        except (smtplib.SMTPException, imaplib.IMAP4.error) as error:  # before OSError: SMTPException is one
            raise SourceRefused(f"{title} refused the request: {error}") from error
        except (OSError, TimeoutError) as error:
            raise SourceUnavailable(f"{title} did not answer: {error or type(error).__name__}") from error

    async def _run[T](self, work: Callable[[], T]) -> T:
        with self._errors():
            return await asyncio.to_thread(work)

    def _smtp(self) -> smtplib.SMTP:
        c = self.config
        if c.smtp_security == "ssl":
            smtp: smtplib.SMTP = _SmtpSsl(
                c.smtp_host, c.smtp_port, timeout=TIMEOUT, context=ssl.create_default_context()
            )
        else:
            smtp = _Smtp(c.smtp_host, c.smtp_port, timeout=TIMEOUT)
            if c.smtp_security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
        smtp.login(c.username, c.password.get_secret_value())
        return smtp

    def _imap(self) -> imaplib.IMAP4:
        c = self.config
        assert c.imap_host is not None
        imap = (
            _ImapSsl(c.imap_host, c.imap_port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT)
            if c.imap_ssl
            else _Imap(c.imap_host, c.imap_port, timeout=TIMEOUT)
        )
        imap.login(c.username, c.password.get_secret_value())
        return imap

    async def _check_hosts(self) -> None:
        await check_egress(f"smtp://{self.config.smtp_host}:{self.config.smtp_port}")
        if self.config.imap_host:
            await check_egress(f"imap://{self.config.imap_host}:{self.config.imap_port}")

    async def version(self) -> str | None:
        """Sign in to SMTP, and to IMAP when set; mail servers report no version."""
        await self._check_hosts()

        def sign_in() -> None:
            self._smtp().quit()
            if self.config.imap_host:
                self._imap().logout()

        await self._run(sign_in)
        return None

    async def tools(self) -> list[Tool]:
        return [SEND, SEARCH, READ] if self.config.imap_host else [SEND]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        handlers = {SEND.name: self._send, SEARCH.name: self._search, READ.name: self._read}
        offered = {tool.name for tool in await self.tools()}
        if name not in offered:
            return ToolResult(content=[ToolContent(type="text", text=f"Unknown tool: {name}")], is_error=True)
        await self._check_hosts()
        try:
            data = await handlers[name](arguments)
        except (ValidationError, ValueError) as error:
            return ToolResult(content=[ToolContent(type="text", text=str(error))], is_error=True)
        return ToolResult(content=[ToolContent(type="json", data=data)])

    async def _send(self, arguments: dict[str, Any]) -> dict[str, Any]:
        send = SendEmail.model_validate(arguments)
        message = EmailMessage()
        message["From"] = self.config.from_address or self.config.username
        message["To"] = ", ".join(send.to)
        if send.cc:
            message["Cc"] = ", ".join(send.cc)
        message["Subject"] = send.subject
        message["Date"] = email.utils.formatdate(localtime=True)
        message["Message-ID"] = email.utils.make_msgid()
        message.set_content(send.body)

        def deliver() -> None:
            smtp = self._smtp()
            try:
                smtp.send_message(message)
            finally:
                smtp.quit()

        await self._run(deliver)
        return {"message_id": message["Message-ID"]}

    async def _search(self, arguments: dict[str, Any]) -> list[dict[str, Any]]:
        search = SearchMail.model_validate(arguments)
        criteria = ["ALL"]
        if search.sender:
            criteria += ["FROM", quote(search.sender)]
        if search.subject:
            criteria += ["SUBJECT", quote(search.subject)]
        if search.since:
            criteria += ["SINCE", f"{search.since.day:02d}-{MONTHS[search.since.month - 1]}-{search.since.year}"]
        if search.unseen:
            criteria.append("UNSEEN")
        folder = quote(search.folder)

        def find() -> list[dict[str, Any]]:
            imap = self._imap()
            try:
                _answered(imap.select(folder, readonly=True))
                found = _answered(imap.uid("SEARCH", *criteria))
                uids = (found[0] or b"").split()[-search.limit :][::-1]
                return [self._headers(imap, uid) for uid in uids]
            finally:
                imap.logout()

        return await self._run(find)

    @staticmethod
    def _headers(imap: imaplib.IMAP4, uid: bytes) -> dict[str, Any]:
        parts = _answered(imap.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])"))
        raw = next(part[1] for part in parts if isinstance(part, tuple))
        headers = BytesParser(policy=default_policy).parsebytes(raw, headersonly=True)
        return {
            "uid": int(uid),
            "from": str(headers["From"] or ""),
            "to": str(headers["To"] or ""),
            "subject": str(headers["Subject"] or ""),
            "date": str(headers["Date"] or ""),
        }

    async def _read(self, arguments: dict[str, Any]) -> dict[str, Any] | None:
        read = ReadMail.model_validate(arguments)
        folder = quote(read.folder)

        def fetch() -> dict[str, Any]:
            imap = self._imap()
            try:
                _answered(imap.select(folder, readonly=True))
                parts = _answered(imap.uid("FETCH", str(read.uid), "(BODY.PEEK[])"))
            finally:
                imap.logout()
            raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
            if raw is None:
                raise ValueError(f"No message {read.uid} in {read.folder}.")
            message = BytesParser(policy=default_policy).parsebytes(raw)
            assert isinstance(message, EmailMessage)
            return {
                "uid": read.uid,
                "from": str(message["From"] or ""),
                "to": str(message["To"] or ""),
                "cc": str(message["Cc"] or ""),
                "subject": str(message["Subject"] or ""),
                "date": str(message["Date"] or ""),
                "body": _text(message),
                "attachments": [
                    {"name": part.get_filename(), "size": len(part.get_payload(decode=True) or b"")}
                    for part in message.iter_attachments()
                ],
            }

        return await self._run(fetch)
