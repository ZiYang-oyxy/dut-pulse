import pytest
from cryptography.fernet import Fernet

from backend.credentials import (
    CredentialKeyMissing,
    decrypt_secret,
    encrypt_secret,
    load_secret_key,
    redact_error,
)


def test_encrypt_decrypt_roundtrip_with_fernet_key() -> None:
    key = Fernet.generate_key().decode()

    secret_enc = encrypt_secret("s3cr3t", key)

    assert secret_enc != "s3cr3t"
    assert decrypt_secret(secret_enc, key) == "s3cr3t"


def test_decrypt_with_wrong_key_raises_value_error() -> None:
    secret_enc = encrypt_secret("s3cr3t", Fernet.generate_key().decode())

    with pytest.raises(ValueError, match="decrypt credential failed"):
        decrypt_secret(secret_enc, Fernet.generate_key().decode())


def test_load_secret_key_raises_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DUT_PULSE_SECRET_KEY", raising=False)

    with pytest.raises(CredentialKeyMissing, match="DUT_PULSE_SECRET_KEY not set"):
        load_secret_key()


def test_load_secret_key_raises_when_env_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", "  \t  ")

    with pytest.raises(CredentialKeyMissing, match="DUT_PULSE_SECRET_KEY not set"):
        load_secret_key()


def test_load_secret_key_returns_env_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DUT_PULSE_SECRET_KEY", "test-key")

    assert load_secret_key() == "test-key"


def test_redact_error_removes_password_and_sshpass_secret_values() -> None:
    message = "password=hunter2\nSSHPASS -p opensesame ssh host passwd=letmein pw=abc"

    redacted = redact_error(message)

    assert redacted == "password=*** | SSHPASS -p *** ssh host passwd=*** pw=***"
    assert "hunter2" not in redacted
    assert "opensesame" not in redacted
    assert "letmein" not in redacted
    assert "abc" not in redacted


def test_redact_error_removes_spaced_and_colon_credential_values() -> None:
    message = "password = hunter2 passwd: letmein PW : abc"

    redacted = redact_error(message)

    assert redacted == "password = *** passwd: *** PW : ***"
    assert "hunter2" not in redacted
    assert "letmein" not in redacted
    assert "abc" not in redacted


def test_redact_error_removes_quoted_secret_values_with_spaces() -> None:
    message = "sshpass -p 'open sesame' ssh host password='hunter two' passwd=\"let me in\""

    redacted = redact_error(message)

    assert redacted == "sshpass -p *** ssh host password=*** passwd=***"
    assert "open sesame" not in redacted
    assert "hunter two" not in redacted
    assert "let me in" not in redacted
