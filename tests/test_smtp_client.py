import socket
from email.mime.multipart import MIMEMultipart
from smtplib import SMTPServerDisconnected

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
