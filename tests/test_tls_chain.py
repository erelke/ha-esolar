"""AIA completion accepts only an intermediate that chains to a trusted root.

Run from the repo root:
    python tests/test_tls_chain.py
"""
from __future__ import annotations

import importlib.util
import unittest
import warnings
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import AuthorityInformationAccessOID, NameOID

_TLS_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "saj_esolar_air"
    / "tls.py"
)
_spec = importlib.util.spec_from_file_location("saj_tls_under_test", _TLS_PATH)
if _spec is None or _spec.loader is None:
    raise RuntimeError("Cannot load tls.py")
tls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tls)


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _cert(subject, issuer, subject_key, issuer_key, *, ca: bool, aia_url: str | None = None, days: int = 30):
    now = datetime.now(timezone.utc)
    not_after = now + timedelta(days=days)
    not_before = now - timedelta(days=1)
    if not_after <= not_before:
        not_before = not_after - timedelta(days=10)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(subject_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if aia_url:
        builder = builder.add_extension(
            x509.AuthorityInformationAccess(
                [
                    x509.AccessDescription(
                        AuthorityInformationAccessOID.CA_ISSUERS,
                        x509.UniformResourceIdentifier(aia_url),
                    )
                ]
            ),
            critical=False,
        )
    return builder.sign(issuer_key, hashes.SHA256())


class TlsChainTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root_key = _key()
        cls.intermediate_key = _key()
        cls.leaf_key = _key()
        cls.root_name = _name("Test Root")
        cls.intermediate_name = _name("Test Intermediate")
        cls.leaf_name = _name("portal.example")
        cls.root = _cert(
            cls.root_name, cls.root_name, cls.root_key, cls.root_key, ca=True
        )
        cls.intermediate = _cert(
            cls.intermediate_name,
            cls.root_name,
            cls.intermediate_key,
            cls.root_key,
            ca=True,
        )
        cls.leaf = _cert(
            cls.leaf_name,
            cls.intermediate_name,
            cls.leaf_key,
            cls.intermediate_key,
            ca=False,
            aia_url="http://certs.example/intermediate.cer",
        )

    def test_missing_issuer_messages(self) -> None:
        self.assertTrue(
            tls.is_missing_issuer(Exception("unable to get local issuer certificate"))
        )
        self.assertFalse(
            tls.is_missing_issuer(Exception("certificate has expired"))
        )
        self.assertFalse(tls.acceptable_aia_url("file:///tmp/ca.pem"))
        self.assertFalse(tls.acceptable_aia_url("https://user:pass@certs.example/ca.pem"))
        self.assertTrue(tls.acceptable_aia_url("http://certs.example/intermediate.cer"))

    def test_aia_url_comes_from_the_leaf(self) -> None:
        self.assertEqual(
            tls.aia_issuer_urls(self.leaf),
            ["http://certs.example/intermediate.cer"],
        )

    def test_public_intermediate_is_accepted(self) -> None:
        chosen = tls.select_trusted_intermediate(
            self.leaf, [self.intermediate], [self.root]
        )
        self.assertEqual(chosen, self.intermediate)

    def test_untrusted_intermediate_is_rejected(self) -> None:
        attacker_key = _key()
        attacker_name = _name("Attacker CA")
        attacker = _cert(
            attacker_name, attacker_name, attacker_key, attacker_key, ca=True
        )
        forged_leaf = _cert(
            self.leaf_name,
            attacker_name,
            self.leaf_key,
            attacker_key,
            ca=False,
        )
        self.assertIsNone(
            tls.select_trusted_intermediate(forged_leaf, [attacker], [self.root])
        )
        self.assertIsNone(
            tls.select_trusted_intermediate(self.leaf, [attacker], [self.root])
        )

    def test_non_ca_and_expired_certificates_are_rejected(self) -> None:
        not_ca = _cert(
            self.intermediate_name,
            self.root_name,
            self.intermediate_key,
            self.root_key,
            ca=False,
        )
        expired = _cert(
            self.intermediate_name,
            self.root_name,
            self.intermediate_key,
            self.root_key,
            ca=True,
            days=-2,
        )
        self.assertIsNone(
            tls.select_trusted_intermediate(self.leaf, [not_ca, expired], [self.root])
        )

    def test_pem_and_der_payloads_parse(self) -> None:
        pem = self.intermediate.public_bytes(serialization.Encoding.PEM)
        der = self.intermediate.public_bytes(serialization.Encoding.DER)
        self.assertEqual(tls.load_certificates(pem), [self.intermediate])
        self.assertEqual(tls.load_certificates(der), [self.intermediate])
        self.assertEqual(tls.load_certificates(b""), [])
        self.assertEqual(tls.load_certificates(b"not a certificate"), [])


class TrustStoreTest(unittest.TestCase):
    def test_non_positive_serials_are_not_loaded(self) -> None:
        tls._TRUST_ROOTS = None
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            roots = tls._trust_roots()
        serial_warnings = [
            item
            for item in caught
            if "wasn't positive" in str(item.message)
        ]
        self.assertEqual(serial_warnings, [])
        self.assertGreater(len(roots), 0)
        self.assertTrue(all(cert.serial_number > 0 for cert in roots))


class _Request:
    url = "https://portal.example/api"


class AiaAdapterTest(unittest.TestCase):
    def test_missing_issuer_retries_with_the_completed_bundle(self) -> None:
        seen = []

        def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
            seen.append(verify)
            if verify == "bundle.pem":
                return "response"
            raise tls.requests.exceptions.SSLError(
                "certificate verify failed: unable to get local issuer certificate"
            )

        with (
            patch.object(tls.HTTPAdapter, "send", fake_send),
            patch.object(tls, "complete_host_bundle", return_value="bundle.pem") as complete,
        ):
            adapter = tls.AiaHTTPAdapter()
            result = adapter.send(_Request())
        self.assertEqual(result, "response")
        self.assertEqual(seen, [True, "bundle.pem"])
        complete.assert_called_once_with("portal.example", 443)

    def test_failed_completion_is_a_certificate_error(self) -> None:
        def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
            raise tls.requests.exceptions.SSLError(
                "unable to get local issuer certificate"
            )

        with (
            patch.object(tls.HTTPAdapter, "send", fake_send),
            patch.object(tls, "complete_host_bundle", return_value=None) as complete,
        ):
            adapter = tls.AiaHTTPAdapter()
            with self.assertRaises(tls.CertificateChainError):
                adapter.send(_Request())
            with self.assertRaises(tls.CertificateChainError):
                adapter.send(_Request())
        complete.assert_called_once()

    def test_other_certificate_errors_are_not_completed(self) -> None:
        def fake_send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
            raise tls.requests.exceptions.SSLError("certificate has expired")

        with (
            patch.object(tls.HTTPAdapter, "send", fake_send),
            patch.object(tls, "complete_host_bundle") as complete,
        ):
            adapter = tls.AiaHTTPAdapter()
            with self.assertRaises(tls.CertificateChainError):
                adapter.send(_Request())
        complete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
