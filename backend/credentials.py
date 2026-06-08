import os
import re

from cryptography.fernet import Fernet, InvalidToken


class CredentialKeyMissing(RuntimeError):
    pass


def load_secret_key() -> str:
    key = os.environ.get("DUT_PULSE_SECRET_KEY", "").strip()
    if not key:
        raise CredentialKeyMissing("DUT_PULSE_SECRET_KEY not set")
    return key


def encrypt_secret(secret: str, key: str) -> str:
    if not secret:
        raise ValueError("secret must not be empty")
    return Fernet(key.encode()).encrypt(secret.encode()).decode()


def decrypt_secret(secret_enc: str, key: str) -> str:
    try:
        return Fernet(key.encode()).decrypt(secret_enc.encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise ValueError("decrypt credential failed") from exc


def redact_error(message: str, limit: int = 200) -> str:
    redacted = message.replace("\n", " | ")
    value_pattern = r"(?:'[^']*'|\"[^\"]*\"|\S+)"
    redacted = re.sub(
        rf"(sshpass\s+-p\s+){value_pattern}",
        r"\1***",
        redacted,
        flags=re.IGNORECASE,
    )
    redacted = re.sub(
        rf"\b(password|passwd|pw)(\s*[:=]\s*){value_pattern}",
        r"\1\2***",
        redacted,
        flags=re.IGNORECASE,
    )
    return redacted[:limit]
