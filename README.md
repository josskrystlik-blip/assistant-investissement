# Assistant d'investissement

Assistant personnel d'analyse d'un portefeuille Trade Republic (actions, ETF, cryptomonnaies). **Les agents proposent, des règles fixes filtrent, l'utilisateur approuve et passe lui-même l'ordre.** Aucun composant ne peut se connecter à Trade Republic.

[Page de présentation](https://josskrystlik-blip.github.io/assistant-investissement/)

**Version 1.0.0rc1, candidate.** Le système est complet et ses tests passent. Il reste à l'essayer avec un export, une clé d'accès, une clé EODHD et des agents réels : voir [docs/TEST_STRATEGY.md](docs/TEST_STRATEGY.md) §5.

## Commencer

1. [Installer](docs/DEPLOYMENT.md), puis suivre les premiers pas dans l'ordre.
2. [Utiliser au quotidien, sauvegarder, réparer](docs/OPERATIONS.md).
3. [Lire les risques restants](docs/SECURITY.md) avant tout ordre réel.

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
- Sauvegarde chiffrée, restauration vérifiée et contrôle de santé : voir [docs/OPERATIONS.md](docs/OPERATIONS.md).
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

Documents techniques : [architecture](docs/ARCHITECTURE.md), [décisions](docs/ARCHITECTURE_DECISIONS.md), [données](docs/DATA_MODEL.md), [interfaces](docs/API.md), [exigences et preuves](docs/REQUIREMENTS_TRACEABILITY.md).

## Avertissement

Outil personnel, sans conseil en investissement. Les résultats passés ne garantissent rien.
