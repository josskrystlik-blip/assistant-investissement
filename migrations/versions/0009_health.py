"""Le contrôle de santé lit la version de la base avec le compte de l'utilisateur."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON alembic_version TO ta_approve")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
