# Assistant d'investissement

Assistant personnel d'analyse d'un portefeuille Trade Republic (actions, ETF, cryptomonnaies). **Les agents proposent, des règles fixes filtrent, l'utilisateur approuve et passe lui-même l'ordre.** Aucun composant ne peut se connecter à Trade Republic.

[Page de présentation](https://josskrystlik-blip.github.io/assistant-investissement/)

État : lot L10. Le portefeuille se reconstruit et se valorise, une proposition passe par des règles fixes, vous l'approuvez avec une clé d'accès, puis elle est simulée ou recopiée par vous et vérifiée dans l'export. Claude Code peut lire le portefeuille en pourcentages et proposer un ordre, sans pouvoir l'approuver. Six agents spécialisés déposent des analyses dont le code vérifie les chiffres ; leur comportement avec un modèle réel reste à évaluer. Un tableau de bord local montre le tout, en lecture seule. Vous pouvez essayer vos propres stratégies sur les cours passés, coûts compris. Voir [docs/BACKLOG.md](docs/BACKLOG.md).

## Ce qui existe

- Import de l'export officiel de Trade Republic, positions, prix de revient et espèces : voir [docs/IMPORT_GUIDE.md](docs/IMPORT_GUIDE.md).
- Cours quotidiens, valorisation, répartition, performance et indicateurs : voir [docs/PRICES_GUIDE.md](docs/PRICES_GUIDE.md).
- Limites de risque choisies par l'utilisateur et propositions contrôlées : voir [docs/TRADING_RULES.md](docs/TRADING_RULES.md).
- Console locale où l'utilisateur approuve chaque proposition avec son visage, son empreinte ou le code de son appareil : voir [docs/APPROVAL_GUIDE.md](docs/APPROVAL_GUIDE.md).
- Simulation, fiche d'ordre à recopier et vérification dans l'export : voir [docs/EXECUTION_GUIDE.md](docs/EXECUTION_GUIDE.md).
- Actualités datées et sourcées, et agents d'analyse : voir [docs/AGENTS_GUIDE.md](docs/AGENTS_GUIDE.md).
- Tableau de bord local à cinq vues, en lecture seule : voir [docs/DASHBOARD_GUIDE.md](docs/DASHBOARD_GUIDE.md).
- Sept familles de stratégies, essayées sur le passé en trois périodes : voir [docs/STRATEGIES_GUIDE.md](docs/STRATEGIES_GUIDE.md).
- Deux serveurs MCP pour Claude Code, à ouvrir depuis `assistant/` : voir [docs/MCP_TOOLS.md](docs/MCP_TOOLS.md).
- Types exacts pour les montants et les quantités, horloge injectable, erreurs à code stable.
- Journal d'audit chaîné dans PostgreSQL, en ajout seul.
- Comptes SQL séparés par service.
- Journaux JSON qui masquent les données sensibles.

## Développer

Il faut [uv](https://docs.astral.sh/uv/) et les binaires serveur de PostgreSQL 16 ou plus.

```sh
uv sync
export TA_TEST_ADMIN_URL=postgresql+psycopg://postgres:motdepasse@127.0.0.1:5432/postgres
make check
```

`TA_TEST_ADMIN_URL` désigne un serveur **réservé aux tests** : ils y créent des comptes et des bases temporaires.

## Démarrer la base

```sh
./deploy/create-secrets.sh
docker compose up -d --wait db
docker compose run --rm migrate
docker compose run --rm audit-verify
```

La dernière commande affiche `SEQUENCE:EMPREINTE`. Conservez cette valeur hors de la machine, puis repassez-la avec `--anchor` : c'est le seul moyen de détecter un journal entièrement réécrit.

## Avertissement

Outil personnel, sans conseil en investissement. Les résultats passés ne garantissent rien.
