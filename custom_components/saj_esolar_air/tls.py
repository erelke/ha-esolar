"""Complete an incomplete TLS chain from the leaf certificate's AIA extension.

The downloaded intermediate is accepted only when it is a CA, it issued the
leaf, and it is itself signed by a root already in the default trust store.
The extra certificate is appended to that store. Verification is never disabled.
"""
from __future__ import annotations

import logging
import socket
import ssl
import tempfile
import urllib.parse
import warnings
from datetime import datetime, timezone
from pathlib import Path

import certifi
import requests
from cryptography import x509
from cryptography.utils import CryptographyDeprecationWarning
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from requests.adapters import HTTPAdapter

_LOGGER = logging.getLogger(__name__)

_MAX_AIA_BYTES = 100_000
_AIA_TIMEOUT = 10
_BUNDLE_DIR = Path(tempfile.gettempdir()) / "saj_esolar_air_ca"
_BUNDLE_PATHS: set[str] = set()
_TRUST_ROOTS: list[x509.Certificate] | None = None


class CertificateChainError(requests.exceptions.SSLError):
    """The portal certificate could not be verified."""


def is_missing_issuer(err: BaseException) -> bool:
    """True when OpenSSL failed because an intermediate certificate was absent."""
    text = str(err).lower()
    return (
        "unable to get local issuer certificate" in text
        or "unable to get issuer certificate" in text
        or "self-signed certificate in certificate chain" in text
    )


def acceptable_aia_url(url: str) -> bool:
    """Allow only http(s) AIA URLs without embedded credentials."""
    parsed = urllib.parse.urlsplit(url.strip())
    return (
        parsed.scheme in {"http", "https"}
        and not parsed.username
        and not parsed.password
        and bool(parsed.hostname)
    )


def aia_issuer_urls(cert: x509.Certificate) -> list[str]:
    """Return CA Issuers URLs from the certificate's AIA extension."""
    try:
        access = cert.extensions.get_extension_for_class(
            x509.AuthorityInformationAccess
        ).value
    except x509.ExtensionNotFound:
        return []
    urls = []
    for description in access:
        if description.access_method != x509.oid.AuthorityInformationAccessOID.CA_ISSUERS:
            continue
        location = description.access_location
        if not isinstance(location, x509.UniformResourceIdentifier):
            continue
        url = location.value
        if acceptable_aia_url(url):
            urls.append(url)
    return urls


def _is_ca(cert: x509.Certificate) -> bool:
    try:
        constraints = cert.extensions.get_extension_for_class(
            x509.BasicConstraints
        ).value
    except x509.ExtensionNotFound:
        return False
    return bool(constraints.ca)


def _currently_valid(cert: x509.Certificate) -> bool:
    now = datetime.now(timezone.utc)
    return cert.not_valid_before_utc <= now <= cert.not_valid_after_utc


def _signed_by(subject: x509.Certificate, issuer: x509.Certificate) -> bool:
    """True when issuer's key produced subject's signature."""
    if subject.issuer != issuer.subject:
        return False
    public_key = issuer.public_key()
    algorithm = subject.signature_hash_algorithm
    if algorithm is None:
        return False
    try:
        if isinstance(public_key, rsa.RSAPublicKey):
            public_key.verify(
                subject.signature,
                subject.tbs_certificate_bytes,
                padding.PKCS1v15(),
                algorithm,
            )
        elif isinstance(public_key, ec.EllipticCurvePublicKey):
            public_key.verify(
                subject.signature,
                subject.tbs_certificate_bytes,
                ec.ECDSA(algorithm),
            )
        else:
            return False
    except Exception:
        return False
    return True


def _positive_serial(cert: x509.Certificate) -> bool:
    """False for certificates cryptography will refuse in a future release."""
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Parsed a serial number which wasn't positive.*",
                category=CryptographyDeprecationWarning,
            )
            return cert.serial_number > 0
    except ValueError:
        return False


def _load_pem_certificates(payload: bytes) -> list[x509.Certificate]:
    """Load PEM certificates, skipping roots with a non-positive serial."""
    certificates = []
    marker = b"-----END CERTIFICATE-----"
    for chunk in payload.split(marker):
        if b"-----BEGIN CERTIFICATE-----" not in chunk:
            continue
        data = chunk.strip() + b"\n" + marker + b"\n"
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore",
                    message="Parsed a serial number which wasn't positive.*",
                    category=CryptographyDeprecationWarning,
                )
                loaded = x509.load_pem_x509_certificates(data)
        except ValueError:
            continue
        certificates.extend(cert for cert in loaded if _positive_serial(cert))
    return certificates


def load_certificates(payload: bytes) -> list[x509.Certificate]:
    """Parse one PEM or DER certificate payload."""
    data = payload.strip()
    if not data or len(data) > _MAX_AIA_BYTES:
        return []
    if b"-----BEGIN" in data:
        return _load_pem_certificates(data)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                message="Parsed a serial number which wasn't positive.*",
                category=CryptographyDeprecationWarning,
            )
            cert = x509.load_der_x509_certificate(data)
    except ValueError:
        return []
    return [cert] if _positive_serial(cert) else []


def select_trusted_intermediate(
    leaf: x509.Certificate,
    downloaded: list[x509.Certificate],
    roots: list[x509.Certificate],
) -> x509.Certificate | None:
    """Return the downloaded CA that issued the leaf and chains to a trusted root."""
    for candidate in downloaded:
        if not _is_ca(candidate) or not _currently_valid(candidate):
            continue
        if not _signed_by(leaf, candidate):
            continue
        if any(_signed_by(candidate, root) for root in roots):
            return candidate
    return None


def _trust_roots() -> list[x509.Certificate]:
    global _TRUST_ROOTS
    if _TRUST_ROOTS is None:
        pem = Path(certifi.where()).read_bytes()
        _TRUST_ROOTS = _load_pem_certificates(pem)
    return _TRUST_ROOTS


def _fetch_peer_certificate(host: str, port: int) -> x509.Certificate | None:
    """Read the leaf certificate without treating the connection as trusted."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=_AIA_TIMEOUT) as sock:
            with context.wrap_socket(sock, server_hostname=host) as wrapped:
                der = wrapped.getpeercert(True)
    except (OSError, ssl.SSLError) as err:
        _LOGGER.warning("Could not read the certificate from %s: %s", host, err)
        return None
    if not der:
        return None
    try:
        return x509.load_der_x509_certificate(der)
    except ValueError:
        return None


def _download_aia(url: str) -> bytes | None:
    try:
        response = requests.get(url, timeout=_AIA_TIMEOUT, stream=True)
        response.raise_for_status()
        payload = response.raw.read(_MAX_AIA_BYTES + 1, decode_content=True)
    except requests.exceptions.RequestException as err:
        _LOGGER.warning("Could not download the issuer certificate from %s: %s", url, err)
        return None
    if not payload or len(payload) > _MAX_AIA_BYTES:
        return None
    return payload


def _bundle_path(intermediate: x509.Certificate) -> str:
    fingerprint = intermediate.fingerprint(hashes.SHA256()).hex()
    _BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    path = _BUNDLE_DIR / f"{fingerprint}.pem"
    if not path.exists():
        pem = intermediate.public_bytes(serialization.Encoding.PEM)
        path.write_bytes(Path(certifi.where()).read_bytes() + b"\n" + pem)
    resolved = str(path)
    _BUNDLE_PATHS.add(resolved)
    return resolved


def complete_host_bundle(host: str, port: int = 443) -> str | None:
    """Build a trust bundle for host, or return None when the chain cannot be completed."""
    leaf = _fetch_peer_certificate(host, port)
    if leaf is None:
        return None
    urls = aia_issuer_urls(leaf)
    if not urls:
        _LOGGER.warning("Certificate for %s has no CA Issuers URL", host)
        return None
    roots = _trust_roots()
    for url in urls:
        payload = _download_aia(url)
        if payload is None:
            continue
        intermediate = select_trusted_intermediate(leaf, load_certificates(payload), roots)
        if intermediate is None:
            _LOGGER.warning("Issuer certificate from %s does not chain to a trusted root", url)
            continue
        bundle = _bundle_path(intermediate)
        _LOGGER.info("Completed the TLS chain for %s with the issuer from %s", host, url)
        return bundle
    return None


class AiaHTTPAdapter(HTTPAdapter):
    """Retry one HTTPS request after completing a missing issuer chain."""

    def __init__(self) -> None:
        super().__init__()
        self._session: requests.Session | None = None
        self._failed_hosts: set[str] = set()

    def attach(self, session: requests.Session) -> None:
        self._session = session

    def send(
        self,
        request,
        stream=False,
        timeout=None,
        verify=True,
        cert=None,
        proxies=None,
    ):
        try:
            return super().send(
                request,
                stream=stream,
                timeout=timeout,
                verify=verify,
                cert=cert,
                proxies=proxies,
            )
        except requests.exceptions.SSLError as err:
            host, port = _request_endpoint(request.url)
            if (
                not host
                or host in self._failed_hosts
                or not is_missing_issuer(err)
                or (isinstance(verify, str) and verify in _BUNDLE_PATHS)
            ):
                raise CertificateChainError(
                    f"Certificate verification failed for {host or request.url}: {err}"
                ) from err
            bundle = complete_host_bundle(host, port)
            if not bundle:
                self._failed_hosts.add(host)
                raise CertificateChainError(
                    f"Certificate verification failed for {host}: {err}"
                ) from err
            if self._session is not None:
                self._session.verify = bundle
            try:
                return super().send(
                    request,
                    stream=stream,
                    timeout=timeout,
                    verify=bundle,
                    cert=cert,
                    proxies=proxies,
                )
            except requests.exceptions.SSLError as retry_err:
                self._failed_hosts.add(host)
                raise CertificateChainError(
                    f"Certificate verification failed for {host}: {retry_err}"
                ) from retry_err


def _request_endpoint(url: str) -> tuple[str | None, int]:
    parsed = urllib.parse.urlsplit(url)
    return parsed.hostname, parsed.port or 443
