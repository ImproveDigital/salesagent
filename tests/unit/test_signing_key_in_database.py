"""The webhook-signing private key is kept encrypted in the database.

The key file under ``WEBHOOK_SIGNING_KEYS_DIR`` lives on the container's own
filesystem, so it is gone after a deploy and exists on one instance only. The
credential row carries the key as well, encrypted with ``ENCRYPTION_KEY``, and
the loader signs from that.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from adcp.signing.keygen import generate_signing_keypair
from cryptography.fernet import Fernet

from scripts.ops import rotate_encryption_key
from src.core.database.repositories.tenant_signing_credentials import TenantSigningCredentialRepository
from src.services.webhook_signing import (
    SIGNING_MODE_RFC9421,
    SigningConfigurationError,
    encrypt_private_key_pem,
    invalidate_credential_cache,
    load_active_signing_credential,
)


@pytest.fixture(autouse=True)
def _environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("WEBHOOK_SIGNING_KEYS_DIR", str(tmp_path))
    invalidate_credential_cache()
    yield
    invalidate_credential_cache()


def _row(tmp_path, *, private_key_encrypted):
    pem_bytes, jwk = generate_signing_keypair(alg="ed25519", purpose="webhook-signing")
    row = MagicMock()
    row.backend = "local_pem"
    # The file a deploy wiped: the path is recorded, nothing is there.
    row.backend_ref = str(tmp_path / "wiped-by-deploy.pem")
    row.public_jwk = jwk
    row.key_id = jwk["kid"]
    row.private_key_encrypted = private_key_encrypted(pem_bytes) if callable(private_key_encrypted) else None
    return row, pem_bytes


def _load(row):
    with (
        patch("src.core.database.repositories.TenantSigningCredentialRepository") as repo_cls,
        patch("src.core.database.database_session.get_db_session"),
    ):
        repo_cls.return_value.get_active.return_value = row
        return load_active_signing_credential(tenant_id="t1", signing_mode=SIGNING_MODE_RFC9421)


class TestLoadingTheKey:
    def test_key_loads_from_the_database_when_the_file_is_gone(self, tmp_path):
        row, pem_bytes = _row(tmp_path, private_key_encrypted=encrypt_private_key_pem)

        snapshot = _load(row)

        assert snapshot.key_id == row.key_id
        assert snapshot.pem_bytes == pem_bytes

    def test_stored_key_is_not_readable_without_the_encryption_key(self, tmp_path):
        row, pem_bytes = _row(tmp_path, private_key_encrypted=encrypt_private_key_pem)

        assert pem_bytes.decode() not in row.private_key_encrypted
        assert "PRIVATE KEY" not in row.private_key_encrypted

    def test_key_stored_under_another_encryption_key_fails_closed(self, tmp_path, monkeypatch):
        row, _ = _row(tmp_path, private_key_encrypted=encrypt_private_key_pem)
        monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())

        with pytest.raises(SigningConfigurationError, match="ENCRYPTION_KEY"):
            _load(row)

    def test_stored_key_must_match_the_published_public_key(self, tmp_path):
        row, _ = _row(tmp_path, private_key_encrypted=encrypt_private_key_pem)
        other_pem, _ = generate_signing_keypair(alg="ed25519", purpose="webhook-signing")
        row.private_key_encrypted = encrypt_private_key_pem(other_pem)

        with pytest.raises(SigningConfigurationError):
            _load(row)

    def test_key_created_before_this_change_still_needs_its_file(self, tmp_path):
        row, _ = _row(tmp_path, private_key_encrypted=None)

        with pytest.raises(SigningConfigurationError, match="failed to read PEM"):
            _load(row)


def test_repository_stores_the_encrypted_key_on_the_row():
    session = MagicMock()

    row = TenantSigningCredentialRepository(session, tenant_id="t1").create(
        purpose="webhook-signing",
        backend="local_pem",
        backend_ref="/app/signing_keys/t1-kid.pem",
        public_jwk={"kid": "kid"},
        key_id="kid",
        private_key_encrypted="ciphertext",
    )

    assert row.private_key_encrypted == "ciphertext"


def test_encryption_key_rotation_covers_the_signing_keys():
    covered = {(table, column) for table, _, column in rotate_encryption_key.SECRET_COLUMNS}

    assert ("tenant_signing_credentials", "private_key_encrypted") in covered
