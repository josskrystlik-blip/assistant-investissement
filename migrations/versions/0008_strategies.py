"""Plan de stratégies, essais sur le passé et dividendes des cours, en ajout seul."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TABLES = {
    "strategy_plan": """
        id         UUID PRIMARY KEY,
        document   JSONB NOT NULL,
        digest     TEXT NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
        created_at TIMESTAMPTZ NOT NULL
    """,
    "strategy_run": """
        id          UUID PRIMARY KEY,
        plan_id     UUID NOT NULL REFERENCES strategy_plan,
        engine      TEXT NOT NULL CHECK (engine <> ''),
        data_digest TEXT NOT NULL CHECK (data_digest ~ '^[0-9a-f]{64}$'),
        report      JSONB NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL
    """,
}


def upgrade() -> None:
    # Vide : le fournisseur n'a rien dit. Zéro : aucun dividende ce jour-là.
    op.execute("ALTER TABLE price_bar ADD COLUMN dividend NUMERIC(38, 18) CHECK (dividend >= 0)")
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    names = ", ".join(TABLES)
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    # Seul l'utilisateur choisit ses stratégies et lance un essai : ni agent, ni Internet.
    op.execute(f"GRANT INSERT ON {names} TO ta_approve")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
