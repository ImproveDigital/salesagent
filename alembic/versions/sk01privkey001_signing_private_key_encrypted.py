"""add tenant_signing_credentials.private_key_encrypted

A ``local_pem`` webhook-signing key used to exist only as a file under
WEBHOOK_SIGNING_KEYS_DIR. That directory is on the container's own
filesystem: the file is gone after a deploy and is present on one instance
only, so signing silently stopped until an operator generated a new key.

The private key PEM is now also stored on the credential row, encrypted with
ENCRYPTION_KEY, and signing reads that copy. Existing rows keep NULL and
still depend on their file; generate a new key to move a tenant over.

Revision ID: sk01privkey001
Revises: cl01office001
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "sk01privkey001"
down_revision: str | Sequence[str] | None = "cl01office001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenant_signing_credentials", sa.Column("private_key_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenant_signing_credentials", "private_key_encrypted")
