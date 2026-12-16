"""Cryptographic helpers: DPAPI secrets, TLS certificates, tokens."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import hmac
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


class SecretProtectionError(RuntimeError):
    pass


# ----------------------------------------------------------------------
# DPAPI
# ----------------------------------------------------------------------
class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wt.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _make_blob(data: bytes) -> _DataBlob:
    buffer = ctypes.create_string_buffer(data)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def dpapi_protect(data: bytes) -> bytes:
    if not data:
        data = b"{}"
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in = _make_blob(data)
        blob_out = _DataBlob()
        if not crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "QQ Bots Launcher",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        ):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except OSError as exc:
        raise SecretProtectionError("Windows DPAPI 加密失败") from exc


def dpapi_unprotect(blob: bytes) -> bytes:
    if not blob:
        raise SecretProtectionError("凭据文件为空")
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in = _make_blob(blob)
        blob_out = _DataBlob()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(blob_out),
        ):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except OSError as exc:
        raise SecretProtectionError("Windows DPAPI 解密失败") from exc


# ----------------------------------------------------------------------
# Tokens and passwords
# ----------------------------------------------------------------------
def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def generate_password(length: int = 24) -> str:
    """Generate a password accepted by AstrBot's dashboard policy."""
    if length < 16:
        length = 16
    alphabets = [
        string.ascii_lowercase,
        string.ascii_uppercase,
        string.digits,
    ]
    chars = [secrets.choice(alphabet) for alphabet in alphabets]
    pool = "".join(alphabets)
    chars.extend(secrets.choice(pool) for _ in range(length - len(chars)))
    # Fisher-Yates with a cryptographic RNG.
    for index in range(len(chars) - 1, 0, -1):
        swap = secrets.randbelow(index + 1)
        chars[index], chars[swap] = chars[swap], chars[index]
    return "".join(chars)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def constant_time_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


# ----------------------------------------------------------------------
# TLS
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class TLSMaterial:
    cert_pem: str
    key_pem: str
    spki_b64: str


def generate_tls_material() -> TLSMaterial:
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "QQ Bots Launcher")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return TLSMaterial(cert_pem, key_pem, spki_fingerprint(cert))


def spki_fingerprint(cert: x509.Certificate) -> str:
    der = cert.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return b64url(hashlib.sha256(der).digest())


def inspect_tls_material(cert_pem: str, key_pem: str) -> TLSMaterial:
    cert = x509.load_pem_x509_certificate(cert_pem.encode("ascii"))
    key = serialization.load_pem_private_key(key_pem.encode("ascii"), password=None)
    try:
        public_numbers = cert.public_key().public_numbers()
        private_public = key.public_key().public_numbers()
        if public_numbers != private_public:
            raise ValueError("certificate and key do not match")
    except AttributeError as exc:
        raise ValueError("unexpected TLS key type") from exc
    return TLSMaterial(cert_pem, key_pem, spki_fingerprint(cert))


def cert_not_after(cert_pem: str) -> datetime:
    cert = x509.load_pem_x509_certificate(cert_pem.encode("ascii"))
    try:
        return cert.not_valid_after_utc
    except AttributeError:  # older cryptography
        return cert.not_valid_after.replace(tzinfo=timezone.utc)
