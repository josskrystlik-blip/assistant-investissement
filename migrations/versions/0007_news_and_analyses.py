"""Actualités collectées et analyses des agents, en ajout seul."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TABLES = {
    "news_fetch": """
        id             UUID PRIMARY KEY,
        provider       TEXT NOT NULL CHECK (provider <> ''),
        feed           TEXT NOT NULL CHECK (feed <> ''),
        instrument_id  UUID REFERENCES instrument,
        fetched_at     TIMESTAMPTZ NOT NULL,
        content_digest TEXT NOT NULL CHECK (content_digest ~ '^[0-9a-f]{64}$')
    """,
    "news_item": """
        id            UUID PRIMARY KEY,
        fetch_id      UUID NOT NULL REFERENCES news_fetch,
        url           TEXT NOT NULL UNIQUE CHECK (url ~ '^https://' AND length(url) <= 1000),
        title         TEXT NOT NULL CHECK (title <> '' AND length(title) <= 300),
        content       TEXT NOT NULL CHECK (length(content) <= 4000),
        published_at  TIMESTAMPTZ,
        first_seen_at TIMESTAMPTZ NOT NULL
    """,
    "news_mention": """
        news_id       UUID NOT NULL REFERENCES news_item,
        instrument_id UUID NOT NULL REFERENCES instrument,
        PRIMARY KEY (news_id, instrument_id)
    """,
    "analysis": """
        id            UUID PRIMARY KEY,
        agent         TEXT NOT NULL CHECK (agent IN ('market_analyst', 'news_analyst',
                          'portfolio_analyst', 'risk_manager', 'strategy_analyst',
                          'execution_analyst')),
        scope         TEXT NOT NULL CHECK (scope IN ('INSTRUMENT', 'PORTFOLIO', 'STRATEGY')),
        instrument_id UUID REFERENCES instrument,
        document      JSONB NOT NULL,
        digest        TEXT NOT NULL UNIQUE CHECK (digest ~ '^[0-9a-f]{64}$'),
        created_at    TIMESTAMPTZ NOT NULL,
        CHECK ((scope = 'INSTRUMENT') = (instrument_id IS NOT NULL))
    """,
    # Copie de ce que l'agent a lu : l'analyse reste vérifiable quand les cours ont changé.
    "analysis_reading": """
        analysis_id UUID NOT NULL REFERENCES analysis,
        snapshot_id TEXT NOT NULL CHECK (snapshot_id ~ '^[0-9a-f]{16}$'),
        tool        TEXT NOT NULL CHECK (tool <> ''),
        arguments   JSONB NOT NULL,
        content     JSONB NOT NULL,
        PRIMARY KEY (analysis_id, snapshot_id, tool)
    """,
    "analysis_news": """
        analysis_id UUID NOT NULL REFERENCES analysis,
        news_id     UUID NOT NULL REFERENCES news_item,
        PRIMARY KEY (analysis_id, news_id)
    """,
}


def upgrade() -> None:
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    op.execute("CREATE INDEX news_mention_instrument ON news_mention (instrument_id)")
    op.execute("CREATE INDEX analysis_recent ON analysis (created_at)")
    names = ", ".join(TABLES)
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    # Le compte relié à Internet n'écrit pas d'analyse ; celui des agents n'écrit pas d'actualité.
    op.execute("GRANT INSERT ON news_fetch, news_item, news_mention TO ta_worker")
    op.execute("GRANT INSERT ON analysis, analysis_reading, analysis_news TO ta_propose")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
