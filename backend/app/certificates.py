"""The platform's own certificate authority for site collectors.

Run as a program, it makes the authority once and the broker's certificate when needed. `issue` makes the certificate
of one collector; its private key is handed over once and not kept.
"""

import base64
import ipaddress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.config import settings

COLLECTOR_DAYS = 730
BROKER_DAYS = 730


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _write(path: Path, data: bytes) -> None:
    path.touch(mode=0o600)
    path.write_bytes(data)


def _builder(name: str, issuer: x509.Name, key, days: int) -> x509.CertificateBuilder:
    start = datetime.now(UTC)
    return (x509.CertificateBuilder().subject_name(_name(name)).issuer_name(issuer).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start - timedelta(days=1)).not_valid_after(start + timedelta(days=days)))


def _leaf(name: str, usage, days: int, hosts: list[str] | None = None) -> tuple[bytes, bytes, datetime]:
    folder = Path(settings().ca_folder)
    authority = x509.load_pem_x509_certificate((folder / "ca.crt").read_bytes())
    signer = serialization.load_pem_private_key((folder / "ca.key").read_bytes(), None)
    key = ec.generate_private_key(ec.SECP256R1())
    builder = (_builder(name, authority.subject, key, days)
               .add_extension(x509.BasicConstraints(False, None), critical=True)
               .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()), critical=False))
    if hosts:
        builder = builder.add_extension(x509.SubjectAlternativeName([_host(h) for h in hosts]), critical=False)
    certificate = builder.sign(signer, hashes.SHA256())
    return _pem(key), certificate.public_bytes(serialization.Encoding.PEM), certificate.not_valid_after_utc


def _host(text: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(text))
    except ValueError:
        return x509.DNSName(text)


def issue(access_id: str) -> tuple[dict, datetime]:
    """Everything a collector needs to connect, as the file it reads, and when it stops working."""
    key, certificate, expires = _leaf(access_id, ExtendedKeyUsageOID.CLIENT_AUTH, COLLECTOR_DAYS)
    return {"id": access_id, "host": settings().collector_host, "port": settings().collector_port,
            "ca": (Path(settings().ca_folder) / "ca.crt").read_text(), "certificate": certificate.decode(),
            "key": key.decode()}, expires


def prepare(broker_folder: Path) -> None:
    folder = Path(settings().ca_folder)
    if not (folder / "ca.key").exists():
        key = ec.generate_private_key(ec.SECP256R1())
        name = "IoT platform collectors"
        certificate = (_builder(name, _name(name), key, 3650)
                       .add_extension(x509.BasicConstraints(True, 0), critical=True)
                       .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                                      critical=True)
                       .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                       .sign(key, hashes.SHA256()))
        _write(folder / "ca.crt", certificate.public_bytes(serialization.Encoding.PEM))
        _write(folder / "ca.key", _pem(key))
    # The broker's certificate is new at every start, so a changed address or a coming expiry needs no thought.
    key, certificate, _ = _leaf("broker", ExtendedKeyUsageOID.SERVER_AUTH, BROKER_DAYS,
                                list(dict.fromkeys([settings().collector_host, "mqtt", "localhost"])))
    _write(broker_folder / "server.key", key)
    _write(broker_folder / "server.crt", certificate)
    _write(broker_folder / "ca.crt", (folder / "ca.crt").read_bytes())


def push_key() -> None:
    """The key that signs notifications to phones. A new one would cut off every phone, so it is made only once."""
    folder = Path(settings().push_folder)
    if not (folder / "push.pub").exists():
        key = ec.generate_private_key(ec.SECP256R1())
        _write(folder / "push.key", _pem(key))
        public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        (folder / "push.pub").write_text(base64.urlsafe_b64encode(public).decode().rstrip("="))


if __name__ == "__main__":
    prepare(Path("/broker-tls"))
    push_key()
