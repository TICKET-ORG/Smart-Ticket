import hashlib
import secrets


def generate_qr_token() -> str:
    """Generates a cryptographically random, unpredictable token for a ticket QR Code."""
    return secrets.token_urlsafe(48)


def hash_token(raw_token: str) -> str:
    """Computes SHA-256 hash of the ticket token for secure database storage."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()
