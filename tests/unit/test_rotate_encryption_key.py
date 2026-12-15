"""Re-encrypting stored secrets from an old ENCRYPTION_KEY to a new one."""

import pytest
from cryptography.fernet import Fernet

from scripts.ops.rotate_encryption_key import (
    ALREADY_NEW,
    NOT_ENCRYPTED,
    ROTATED,
    UNDECRYPTABLE,
    rotate_json,
    rotate_value,
)


@pytest.fixture
def old() -> Fernet:
    return Fernet(Fernet.generate_key())


@pytest.fixture
def new() -> Fernet:
    return Fernet(Fernet.generate_key())


class TestRotateValue:
    def test_value_under_old_key_is_readable_with_new_key(self, old, new):
        rotated, status = rotate_value(old.encrypt(b"s3cret").decode(), old, new)

        assert status == ROTATED
        assert new.decrypt(rotated.encode()) == b"s3cret"

    def test_enc_prefix_is_kept(self, old, new):
        rotated, status = rotate_value("enc:" + old.encrypt(b"s3cret").decode(), old, new)

        assert status == ROTATED
        assert rotated.startswith("enc:")
        assert new.decrypt(rotated.removeprefix("enc:").encode()) == b"s3cret"

    def test_value_already_under_new_key_is_untouched(self, old, new):
        stored = "enc:" + new.encrypt(b"s3cret").decode()

        assert rotate_value(stored, old, new) == (stored, ALREADY_NEW)

    def test_value_under_an_unknown_key_is_reported_not_changed(self, old, new):
        stored = Fernet(Fernet.generate_key()).encrypt(b"s3cret").decode()

        assert rotate_value(stored, old, new) == (stored, UNDECRYPTABLE)

    @pytest.mark.parametrize("stored", [None, "", "plain-client-id", 42, True])
    def test_unencrypted_value_is_untouched(self, old, new, stored):
        assert rotate_value(stored, old, new) == (stored, NOT_ENCRYPTED)


class TestRotateJson:
    def test_only_ciphertext_leaves_change(self, old, new):
        config = {
            "client_id": "abc",
            "client_secret": old.encrypt(b"s3cret").decode(),
            "office_id": 5068,
            "connections": [{"password": old.encrypt(b"pw").decode(), "host": "example.test"}],
        }

        rotated, found = rotate_json(config, old, new)

        assert found == [("client_secret", ROTATED), ("connections[0].password", ROTATED)]
        assert new.decrypt(rotated["client_secret"].encode()) == b"s3cret"
        assert new.decrypt(rotated["connections"][0]["password"].encode()) == b"pw"
        assert rotated["client_id"] == "abc"
        assert rotated["office_id"] == 5068
        assert rotated["connections"][0]["host"] == "example.test"

    def test_config_without_secrets_reports_nothing(self, old, new):
        config = {"network_code": "1015413", "nested": {"flag": True}}

        assert rotate_json(config, old, new) == (config, [])

    def test_undecryptable_leaf_is_reported_with_its_path(self, old, new):
        stranger = Fernet(Fernet.generate_key()).encrypt(b"x").decode()

        rotated, found = rotate_json({"a": {"api_key": stranger}}, old, new)

        assert found == [("a.api_key", UNDECRYPTABLE)]
        assert rotated == {"a": {"api_key": stranger}}
