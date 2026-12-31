"""Encryption at rest for every credential, and single-user session login."""
import hashlib, hmac, json, os, secrets, time

from cryptography.fernet import Fernet, InvalidToken

from . import config


def _master_key() -> bytes:
    env = os.getenv("MASTER_KEY")
    if env:
        return env.encode()
    path = config.DATA_DIR / "master.key"
    if not path.exists():
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        except FileExistsError:
            time.sleep(0.2)
    return path.read_bytes()


_fernet = Fernet(_master_key())


def encrypt(value) -> str:
    return _fernet.encrypt(json.dumps(value).encode()).decode()


def decrypt(token: str | None):
    if not token:
        return None
    try:
        return json.loads(_fernet.decrypt(token.encode()))
    except InvalidToken:
        raise RuntimeError("Stored credentials cannot be decrypted. The master key has changed; enter them again.")


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(pw.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def check_password(pw: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    got = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26)
    return hmac.compare_digest(got.hex(), digest)


def new_session(pw_hash: str) -> str:
    # Binding to the password hash logs every session out when the password changes.
    return encrypt({"exp": time.time() + config.SESSION_HOURS * 3600, "v": pw_hash[-12:]})


def valid_session(token: str | None, pw_hash: str | None) -> bool:
    if not token or not pw_hash:
        return False
    try:
        data = decrypt(token)
        return data["exp"] > time.time() and data["v"] == pw_hash[-12:]
    except Exception:
        return False


def redact(text: str, *values: str | None) -> str:
    """Strip known secrets out of an error before it is stored, logged or shown."""
    for v in values:
        if v and len(v) >= 4:
            text = text.replace(v, "[hidden]")
    return text[:600]
