import base64
import binascii
import hashlib
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings

_TOKEN_AAD = b"miveralta-google-refresh-token-v1"


class TokenDecryptionError(Exception):
    pass


def encrypt_refresh_token(settings: Settings, token: str) -> str:
    nonce = secrets.token_bytes(12)
    key = hashlib.sha256(b"google-refresh-token\x00" + settings.signing_key).digest()
    encrypted = AESGCM(key).encrypt(nonce, token.encode(), _TOKEN_AAD)
    return base64.urlsafe_b64encode(nonce + encrypted).decode()


def decrypt_refresh_token(settings: Settings, value: str) -> str:
    try:
        payload = base64.urlsafe_b64decode(value.encode())
        nonce, encrypted = payload[:12], payload[12:]
        key = hashlib.sha256(b"google-refresh-token\x00" + settings.signing_key).digest()
        return AESGCM(key).decrypt(nonce, encrypted, _TOKEN_AAD).decode()
    except (InvalidTag, binascii.Error, UnicodeDecodeError, ValueError):
        raise TokenDecryptionError("Google refresh token cannot be decrypted") from None
