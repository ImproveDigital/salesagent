"""A generated webhook-signing key keeps working after its file is gone.

The key file is written to the container's own filesystem, which a deploy
replaces. Signing must keep working from the encrypted copy on the row.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from src.services.webhook_signing import (
    SIGNING_MODE_RFC9421,
    invalidate_credential_cache,
    load_active_signing_credential,
)

pytestmark = [pytest.mark.integration, pytest.mark.requires_db, pytest.mark.admin]

_SAME_ORIGIN_HEADERS = {"Origin": "http://localhost"}


def test_generated_key_signs_after_the_key_file_is_lost(
    authenticated_admin_session, test_tenant_with_data, tmp_path, monkeypatch
):
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("WEBHOOK_SIGNING_KEYS_DIR", str(tmp_path))
    tenant_id = test_tenant_with_data["tenant_id"]

    response = authenticated_admin_session.post(
        f"/tenant/{tenant_id}/signing-keys/generate", headers=_SAME_ORIGIN_HEADERS, follow_redirects=False
    )
    assert response.status_code == 302

    key_files = list(tmp_path.glob("*.pem"))
    assert len(key_files) == 1
    key_files[0].unlink()  # what a deploy does to the container's filesystem
    invalidate_credential_cache()

    credential = load_active_signing_credential(tenant_id=tenant_id, signing_mode=SIGNING_MODE_RFC9421)

    assert credential is not None
    private_key = serialization.load_pem_private_key(credential.pem_bytes, password=None)
    assert isinstance(private_key, Ed25519PrivateKey)
    assert credential.key_id
