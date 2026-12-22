#!/usr/bin/env python3
"""Re-encrypt every stored secret from OLD_ENCRYPTION_KEY to ENCRYPTION_KEY.

The app reads secrets with a single Fernet key, so changing ENCRYPTION_KEY
alone leaves every stored credential unreadable. Run this with the app
stopped, between taking a database snapshot and starting the app on the new key.

Environment:
    DATABASE_URL         database to rotate
    OLD_ENCRYPTION_KEY   key the stored values are encrypted with today
    ENCRYPTION_KEY       new key

Usage:
    python scripts/ops/rotate_encryption_key.py            # dry run, changes nothing
    python scripts/ops/rotate_encryption_key.py --apply    # re-encrypt and commit

All updates happen in one transaction. The run aborts without changing
anything if a stored value cannot be decrypted with either key. Values already
under the new key are left alone, so a second run is a no-op. Secrets and
ciphertext are never printed.
"""

import argparse
import json
import os
import sys
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

CIPHERTEXT_PREFIX = "enc:"
FERNET_TOKEN_PREFIX = "gAAAAA"

# (table, primary key column, secret column) holding one ciphertext per row.
SECRET_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("tenants", "tenant_id", "gemini_api_key"),
    ("tenant_auth_configs", "id", "oidc_client_secret_encrypted"),
    ("adapter_config", "tenant_id", "gam_service_account_json"),
    ("creative_agents", "id", "auth_credentials"),
    ("signals_agents", "id", "auth_credentials"),
    # Composite primary key, so the row is addressed by an expression.
    ("tenant_signing_credentials", "tenant_id || '/' || purpose || '/' || key_id", "private_key_encrypted"),
)

# (table, primary key column, JSON column) whose string leaves may be ciphertext.
SECRET_JSON_COLUMNS: tuple[tuple[str, str, str], ...] = (("adapter_config", "tenant_id", "config_json"),)

ROTATED = "rotated"
ALREADY_NEW = "already_new"
NOT_ENCRYPTED = "not_encrypted"
UNDECRYPTABLE = "undecryptable"


def rotate_value(value: Any, old: Fernet, new: Fernet) -> tuple[Any, str]:
    """Return ``value`` re-encrypted under ``new`` and what happened to it."""
    if not isinstance(value, str) or not value:
        return value, NOT_ENCRYPTED
    prefix = CIPHERTEXT_PREFIX if value.startswith(CIPHERTEXT_PREFIX) else ""
    token = value[len(prefix) :]
    if not token.startswith(FERNET_TOKEN_PREFIX):
        return value, NOT_ENCRYPTED
    try:
        new.decrypt(token.encode())
        return value, ALREADY_NEW
    except InvalidToken:
        pass
    try:
        plaintext = old.decrypt(token.encode())
    except InvalidToken:
        return value, UNDECRYPTABLE
    return f"{prefix}{new.encrypt(plaintext).decode()}", ROTATED


def rotate_json(node: Any, old: Fernet, new: Fernet, path: str = "") -> tuple[Any, list[tuple[str, str]]]:
    """Re-encrypt every ciphertext string inside a JSON value.

    Returns the new value and ``(path, status)`` for each ciphertext found.
    """
    if isinstance(node, dict):
        found: list[tuple[str, str]] = []
        rotated_dict = {}
        for key, child in node.items():
            rotated_dict[key], child_found = rotate_json(child, old, new, f"{path}.{key}" if path else str(key))
            found.extend(child_found)
        return rotated_dict, found
    if isinstance(node, list):
        found = []
        rotated_list = []
        for index, child in enumerate(node):
            rotated_child, child_found = rotate_json(child, old, new, f"{path}[{index}]")
            rotated_list.append(rotated_child)
            found.extend(child_found)
        return rotated_list, found
    rotated, status = rotate_value(node, old, new)
    return rotated, ([] if status == NOT_ENCRYPTED else [(path, status)])


def _rotate_columns(cur: Any, old: Fernet, new: Fernet, apply: bool) -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    for table, key_column, column in SECRET_COLUMNS:
        cur.execute(f"SELECT {key_column}, {column} FROM {table} ORDER BY {key_column}")
        for key, value in cur.fetchall():
            rotated, status = rotate_value(value, old, new)
            if status == NOT_ENCRYPTED and not value:
                continue
            results.append((f"{table}.{column} [{key}]", status))
            if apply and status == ROTATED:
                cur.execute(f"UPDATE {table} SET {column} = %s WHERE {key_column} = %s", (rotated, key))
    return results


def _rotate_json_columns(cur: Any, old: Fernet, new: Fernet, apply: bool) -> list[tuple[str, str]]:
    from psycopg2.extras import Json

    results: list[tuple[str, str]] = []
    for table, key_column, column in SECRET_JSON_COLUMNS:
        cur.execute(f"SELECT {key_column}, {column} FROM {table} ORDER BY {key_column}")
        for key, raw in cur.fetchall():
            document = json.loads(raw) if isinstance(raw, str) else raw
            rotated, found = rotate_json(document, old, new)
            results.extend((f"{table}.{column}.{path} [{key}]", status) for path, status in found)
            if apply and any(status == ROTATED for _, status in found):
                cur.execute(f"UPDATE {table} SET {column} = %s WHERE {key_column} = %s", (Json(rotated), key))
    return results


def _load_keys() -> tuple[Fernet, Fernet]:
    old_key = os.environ.get("OLD_ENCRYPTION_KEY")
    new_key = os.environ.get("ENCRYPTION_KEY")
    if not old_key or not new_key:
        raise SystemExit("Set OLD_ENCRYPTION_KEY (current key) and ENCRYPTION_KEY (new key).")
    if old_key == new_key:
        raise SystemExit("OLD_ENCRYPTION_KEY and ENCRYPTION_KEY are the same; nothing to rotate.")
    try:
        return Fernet(old_key.encode()), Fernet(new_key.encode())
    except ValueError as exc:
        raise SystemExit(f"Invalid Fernet key: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="Commit the re-encrypted values (default: dry run)")
    args = parser.parse_args()

    old, new = _load_keys()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("Set DATABASE_URL.")

    import psycopg2

    conn = psycopg2.connect(database_url, connect_timeout=10)
    conn.set_session(readonly=not args.apply)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_database()")
            print(f"Database: {cur.fetchone()[0]}   Mode: {'APPLY' if args.apply else 'dry run'}")
            results = _rotate_columns(cur, old, new, args.apply) + _rotate_json_columns(cur, old, new, args.apply)
            for label, status in results:
                print(f"  {status:<14} {label}")
            counts = {
                s: sum(1 for _, st in results if st == s) for s in (ROTATED, ALREADY_NEW, NOT_ENCRYPTED, UNDECRYPTABLE)
            }
            print(
                f"Summary: {counts[ROTATED]} to rotate, {counts[ALREADY_NEW]} already on the new key, "
                f"{counts[NOT_ENCRYPTED]} stored unencrypted (left as is), {counts[UNDECRYPTABLE]} undecryptable"
            )
            if counts[UNDECRYPTABLE]:
                conn.rollback()
                print("ABORTED: some values decrypt with neither key. Nothing was changed.")
                return 1
            if args.apply:
                # Re-read inside the transaction: everything must now be on the new key.
                check = _rotate_columns(cur, old, new, False) + _rotate_json_columns(cur, old, new, False)
                if any(status in (ROTATED, UNDECRYPTABLE) for _, status in check):
                    conn.rollback()
                    print("ABORTED: verification after re-encrypting failed. Nothing was changed.")
                    return 1
            if not args.apply:
                conn.rollback()
                print("Dry run: nothing was changed. Re-run with --apply to commit.")
                return 0
            conn.commit()
            print("Committed. Start the app with the new ENCRYPTION_KEY.")
            return 0
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
