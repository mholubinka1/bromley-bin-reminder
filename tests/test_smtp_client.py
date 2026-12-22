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


def answer_all_but_quit(server: socket.socket, delivered: list[str]) -> None:
    """Accept one email as a mail server does, then never answer the client's QUIT."""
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
            if command != b"QUIT":
                stream.write(b"250 ok\r\n")


def test_email_is_sent_when_the_mail_server_accepts_it_but_never_says_goodbye(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Given a mail server that accepts an email and then goes silent
    monkeypatch.setattr("notify.SMTP_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(SMTP, "starttls", lambda self: None)
    delivered: list[str] = []
    with socket.create_server(("127.0.0.1", 0)) as server:
        Thread(
            target=answer_all_but_quit, args=(server, delivered), daemon=True
        ).start()
        port = server.getsockname()[1]
        client = SMTPClient("bins@example.com", None, "127.0.0.1", port)

        # When an email is sent, then it succeeds, so that it is not sent again
        client.send_mail("bins@example.com", "resident@example.com", MIMEMultipart())

    assert delivered == ["email"]
