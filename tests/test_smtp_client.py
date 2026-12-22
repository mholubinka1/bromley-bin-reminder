import logging
import socket
from email.mime.multipart import MIMEMultipart
from smtplib import SMTP, SMTPServerDisconnected
from threading import Thread

import pytest
from notify import SMTPClient


def test_mail_server_that_never_answers_does_not_hold_up_the_run_for_ever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given a mail server that accepts connections and then says nothing
    monkeypatch.setattr("notify.SMTP_TIMEOUT_SECONDS", 0.1)
    with socket.create_server(("127.0.0.1", 0)) as silent_server:
        port = silent_server.getsockname()[1]
        client = SMTPClient("bins@example.com", None, "127.0.0.1", port)

        # When an email is sent, then it fails instead of waiting for ever
        with pytest.raises(SMTPServerDisconnected, match="timed out"):
            client.send_mail(
                "bins@example.com", "resident@example.com", MIMEMultipart()
            )


def accept_one_email(
    server: socket.socket, delivered: list[str], quit_reply: bytes
) -> None:
    """Accept one email as a mail server does, then answer QUIT with this reply."""
    connection, _ = server.accept()
    with connection, connection.makefile("rwb", buffering=0) as stream:
        stream.write(b"220 ready\r\n")
        while line := stream.readline():
            command = line.strip().upper()
            if command == b"DATA":
                stream.write(b"354 go ahead\r\n")
                while stream.readline() != b".\r\n":
                    pass
                delivered.append("email")
            stream.write(quit_reply if command == b"QUIT" else b"250 ok\r\n")


NO_REPLY = b""


@pytest.mark.parametrize(
    ("quit_reply", "logged"), [(NO_REPLY, [logging.WARNING]), (b"421 closing\r\n", [])]
)
def test_email_is_sent_when_the_mail_server_accepts_it_but_ends_badly(
    quit_reply: bytes,
    logged: list[int],
    monkeypatch: pytest.MonkeyPatch,
    app_log: pytest.LogCaptureFixture,
) -> None:
    # Given a mail server that accepts an email, then goes silent or reports an error
    monkeypatch.setattr("notify.SMTP_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(SMTP, "starttls", lambda self: None)
    delivered: list[str] = []
    with socket.create_server(("127.0.0.1", 0)) as server:
        Thread(
            target=accept_one_email, args=(server, delivered, quit_reply), daemon=True
        ).start()
        port = server.getsockname()[1]
        client = SMTPClient("bins@example.com", None, "127.0.0.1", port)

        # When an email is sent, then it succeeds, so that it is not sent again
        client.send_mail("bins@example.com", "resident@example.com", MIMEMultipart())

    # and a server that went silent is noted in the log
    assert delivered == ["email"]
    assert [r.levelno for r in app_log.records] == logged
