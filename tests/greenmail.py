"""Lokalny GreenMail: prawdziwy serwer IMAP/SMTP dla testów poczty, tylko adresy @test.local, nic nie wychodzi poza ten
komputer. Testy z serwerem idą tylko na życzenie (OPENKAMIL_TEST_GREENMAIL=1), gdy serwer odpowiada. Porty domyślnie
3143 (IMAP) i 3025 (SMTP); CI daje kontenerowi losowe porty i podaje je w OPENKAMIL_TEST_GREENMAIL_IMAP/_SMTP, żeby
dwa przebiegi na jednym komputerze nie dzieliły skrzynek. Jak uruchomić: CONTRIBUTING.md, „Mail tests”."""

import os
import socket

import pytest

HOST = "127.0.0.1"
IMAP = int(os.environ.get("OPENKAMIL_TEST_GREENMAIL_IMAP") or 3143)
SMTP = int(os.environ.get("OPENKAMIL_TEST_GREENMAIL_SMTP") or 3025)


def dziala() -> bool:
    if os.environ.get("OPENKAMIL_TEST_GREENMAIL") != "1":
        return False
    try:
        with socket.create_connection((HOST, IMAP), timeout=0.5):
            return True
    except OSError:
        return False


greenmail = pytest.mark.skipif(
    not dziala(), reason=f"GreenMail tylko z OPENKAMIL_TEST_GREENMAIL=1 i serwerem na {HOST}:{IMAP}"
)
