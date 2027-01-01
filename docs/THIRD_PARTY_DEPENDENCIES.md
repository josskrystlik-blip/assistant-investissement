# Dépendances tierces

Mise à jour : 31/12/2026, lot L5. Une dépendance n'est installée qu'au lot qui l'utilise. **Installées** : alembic, fastapi, httpx, jinja2, psycopg, pydantic, pydantic-settings, sqlalchemy, structlog, uvicorn, webauthn et les outils de développement sauf schemathesis et bt.

## 1. Vérification effectuée

- Versions, dates et licences relevées sur PyPI le 31/12/2026.
- Résolution conjointe avec `uv pip compile` pour **Python 3.12, Linux, binaires seulement** : elle aboutit (78 paquets en production, 140 avec les outils de développement, dépendances transitives comprises).
- Recherche de vulnérabilités connues via les données publiques de PyPI sur les 140 paquets : **une** alerte, traitée en section 5.

**Limite** : la résolution prouve que les contraintes de versions sont compatibles, pas que l'ensemble fonctionne. Les tests du lot 1 le prouveront.

## 2. Production

| Dépendance | Version | Licence | Rôle et justification |
|---|---|---|---|
| Python | 3.12 | PSF | Version demandée ; minimum exigé par NumPy 2.6 |
| PostgreSQL | 18, image figée par empreinte | PostgreSQL | Transactions, contraintes, droits par rôle |
| fastapi | 0.170.1 | MIT | Console d'approbation. Amène `opentelemetry-api`, inactif : aucun envoi n'est configuré |
| jinja2 | 3.1.6 | BSD-3 | Pages de la console, avec échappement automatique |
| uvicorn | 0.58.0 | BSD-3 | Serveur ASGI |
| pydantic | 2.14.4 | MIT | Contrats stricts, y compris réponses des agents |
| pydantic-settings | 2.16.4 | MIT | Configuration externalisée |
| sqlalchemy | 2.1.10 | MIT | Accès aux données typé |
| alembic | 1.20.1 | MIT | Migrations versionnées |
| psycopg | 3.3.11 | LGPL-3.0 | Pilote PostgreSQL, utilisé sans modification |
| mcp | 2.4.1 | MIT | SDK officiel des serveurs MCP, entrée et sortie standard seulement. Amène un client HTTP et `pyjwt`, non utilisés |
| webauthn | 3.1.0 | BSD-3 | Vérification des clés d'accès (passkeys) |
| pandas | 3.1.2 | BSD-3 | Séries temporelles |
| numpy | 2.6.0 | BSD-3 et autres permissives | Calcul des indicateurs |
| streamlit | 1.69.0 | Apache-2.0 | Tableau de bord en lecture seule, dans une image à part. Amène altair (BSD-3, graphiques), pandas, numpy, pyarrow, protobuf et pillow |
| httpx | 0.29.0 | BSD-3 | Appels aux fournisseurs de données |
| exchange-calendars | 4.13.5 | Apache-2.0 | Jours et heures d'ouverture des marchés |
| structlog | 26.1.0 | MIT ou Apache-2.0 | Journaux structurés et masquage des secrets |

## 3. Développement seulement

| Dépendance | Version | Licence | Rôle |
|---|---|---|---|
| pytest, pytest-cov | 9.2.0, 7.1.0 | MIT | Tests et couverture |
| hypothesis | 6.179.0 | MPL-2.0 | Tests par propriétés (comptabilité, transitions) |
| detect-secrets | figée dans `uv.lock` | Apache-2.0 | Refuse un secret ajouté à Git |
| schemathesis | 4.36.5 | MIT | Tests de l'API à partir de son contrat |
| ruff | 0.17.8 | MIT | Style et erreurs courantes |
| mypy | 2.5.0 | MIT | Typage strict |
| import-linter | 2.18 | BSD-2 | Interdit au domaine d'importer l'infrastructure |
| pip-audit | 2.10.1 | Apache-2.0 | Vulnérabilités, à chaque CI |
| bt | 1.4.1 | MIT | Contre-vérification des backtests, dans les tests seulement. Amène ffn, scipy, scikit-learn et matplotlib, absents des images Docker |

## 4. Écartées

| Dépendance | Raison |
|---|---|
| testcontainers | Remplacé par un serveur PostgreSQL de test désigné par `TA_TEST_ADMIN_URL` : pas besoin de Docker pour tester. |
| Redis | Inutile pour un seul utilisateur : PostgreSQL suffit pour le cache, les verrous et l'anti-rejeu. À réévaluer sur mesure de performance. |
| TA-Lib | Bibliothèque native à installer pour quatre ou cinq indicateurs simples à écrire et à tester. |
| vectorbt | Commons Clause. |
| pytr, Finatic | Voir `TRADING_PLATFORM_INTEGRATION.md`. |
| LangChain et autres cadres d'agents | Claude Code orchestre déjà les agents. |
| SDK Anthropic | Pas nécessaire si les agents tournent dans Claude Code. À reconsidérer pour des analyses planifiées. |

## 5. Alerte de sécurité ouverte

**pillow 13.0.0**, dépendance indirecte de Streamlit : `GHSA-rr9w-vmjp-9cg9` (CVE-2026-137940), plantage possible lors d'une division ImageMath sur une image TIFF piégée. Aucune version corrigée n'est indiquée à ce jour.

**Exposition jugée faible** : le tableau de bord n'accepte aucun envoi d'image et n'utilise pas ImageMath. Mesures du lot L9 : exception nommée dans `make audit`, à retirer dès qu'un correctif paraît ; pillow absent de la console et des serveurs MCP ; conteneur sans Internet. Revérifié le 01/01/2027 : toujours sans correctif.

## 6. Politique

1. Versions et empreintes figées dans `uv.lock` ; jamais `latest` ni `git+https` sans révision.
2. Images Docker figées par empreinte.
3. Ajout d'une dépendance : justification, licence, activité, vulnérabilités, puis décision consignée.
4. Licences admises : MIT, BSD, Apache-2.0, PSF, MPL-2.0, et LGPL sans modification. AGPL, GPL, Commons Clause et absence de licence sont refusées.
5. Mise à jour mensuelle, et immédiate pour une vulnérabilité exploitable.
6. Aucun serveur MCP ou Skill tiers dans l'environnement qui contient les données du portefeuille.

## 7. Services externes

| Service | Usage | Coût relevé | Données transmises |
|---|---|---|---|
| EODHD | Cours quotidiens | Offre gratuite : 20 appels par jour, un an d'historique. Usage personnel seulement | Symboles consultés, adresse IP, compte du fournisseur. Jamais de quantité ni de montant |
| EODHD | Alternative payante pour les prix historiques mondiaux | 19,99 $/mois (offre historique) ; offre gratuite limitée à 20 appels/jour et 1 an | Symboles et clé d'API |
| CoinGecko | Candidat pour les cryptomonnaies | **Non vérifié** : page de tarifs inaccessible pendant l'étude | Identifiants d'actifs |

Les symboles consultés révèlent la composition du portefeuille au fournisseur, mais ni les quantités ni les montants ne sont envoyés.

Sources : [tarifs EODHD](https://eodhd.com/pricing?via=ben), pages PyPI de chaque paquet.
