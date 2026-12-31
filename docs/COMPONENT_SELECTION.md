# Sélection des composants

Date : 31/12/2026. Statuts : **ADOPT** (réutiliser), **ADAPT** (réutiliser avec modifications), **INSPIRE** (concepts seulement), **REJECT** (ne pas utiliser).

Les bibliothèques génériques (FastAPI, PostgreSQL, etc.) sont traitées dans `THIRD_PARTY_DEPENDENCIES.md`. La profondeur d'inspection de chaque projet est indiquée dans `EXISTING_PROJECT_AUDIT.md`, section 7.

## 1. Contenu propre à AI Trading Desk

| Composant | Statut | Justification |
|---|---|---|
| Règles de risque (`checklists/risk-rules.md`, prompts 8 et 9) | INSPIRE | Bons principes : paramètres saisis par l'utilisateur, durcissement seul autorisé. Les valeurs et la logique de levier ou de liquidation ne nous concernent pas. |
| Niveaux WATCH, PAPER, CONFIRM | INSPIRE | Repris sous la forme SIMULATION puis RÉEL ASSISTÉ. Le niveau AUTO est supprimé. |
| Provenance de chaque chiffre | INSPIRE | Devient une contrainte technique : chaque valeur renvoie à un instantané enregistré. |
| Rapprochement après action | INSPIRE | Devient le module de réconciliation. |
| Liste de contrôle « faux dépôts » | INSPIRE | Alimente notre politique de dépendances. |
| `examples/risk_calc.py` | REJECT | Centré sur la marge et la liquidation, avec des nombres flottants. Sans objet au comptant. |
| Skill `trading-desk` | REJECT | Autorise un ordre non approuvé en mode auto ; orientée memecoins et levier. |
| Prompt maître (21 parties) | REJECT | Pilote un navigateur connecté au compte ; sorties sans approbation. |
| `AGENTS.md`, `GROKBOT.md` | REJECT | Tunnel d'inscription par parrainage ; installation de code non figé. |
| Configurations MCP d'exemple | REJECT | `@latest` et `git+https` sans version ; données DEX sans intérêt ici. |
| 370 Grok Bots | REJECT | Services hébergés par des tiers, non auditables, hors périmètre. |

## 2. Projets référencés par le dépôt

| Composant | Licence | Statut | Justification |
|---|---|---|---|
| `ranaroussi/yfinance` | Apache-2.0 | ADAPT | Large couverture gratuite, mais accès non garanti par Yahoo et prévu pour un usage personnel. Uniquement derrière `MarketDataProvider`, remplaçable, jamais comme unique preuve d'un prix. |
| `pmorissette/bt` | MIT | ADOPT (développement) | Sert à vérifier les résultats de notre moteur de backtest. Absent de l'image de production. |
| `tradermonty/claude-trading-skills` : `lookahead-bias-tester`, `portfolio-ledger-reconciler` | MIT | ADAPT | Annoncés hors ligne, sans clé et sur la bibliothèque standard. Utiles comme contrôles indépendants dans nos tests. Relecture complète du code avant reprise. |
| Même projet, autres Skills | MIT | INSPIRE ou REJECT | Très orientées marché américain ; une partie demande des clés de fournisseurs payants. |
| `JoelLewis/finance_skills` | MIT | INSPIRE | Bonnes fiches (rendement, performance, rapprochement), mais cadre réglementaire américain. |
| `mnemox-ai/tradememory-protocol` | MIT | INSPIRE | Journal chaîné par SHA-256. Nous reprenons l'idée ; le composant entier serait surdimensionné. |
| `TypeThe0ry/BinanceClaw` | MIT | INSPIRE | Bonne séparation « le modèle propose, le code décide ». Possède un mode sans approbation : code écarté. |
| `kyky2347/ALTA` | Apache-2.0 | INSPIRE | Frontière séparée entre recherche et exécution. Trop lourd ; l'acceptation en réel n'est pas établie selon son README. |
| `jackson-cmd/risk-aware-trading-agents` | MIT | INSPIRE | Horodatage à la minute des actualités et contrôle d'anticipation. Marché américain. |
| `TauricResearch/TradingAgents` | Apache-2.0 | INSPIRE | Répartition des rôles d'analystes. La décision y revient au modèle, ce que nous interdisons. |
| `wshobson/maverick-mcp` | MIT | INSPIRE | Projet sérieux et sans ordres. Son historique ne couvre que les titres américains et les suffixes `.L .T .TO .AX .HK .DE` : **Euronext Paris (`.PA`) n'est pas pris en charge**. |
| `atilaahmettaner/tradingmcp` | MIT | REJECT | Exige `mcp<2` alors que nous retenons `mcp` 2.x ; périmètre trop large. |
| `polakowo/vectorbt` | Apache-2.0 + Commons Clause | REJECT | Licence restrictive et complexité inutile pour des stratégies quotidiennes. |
| `openbq-org/OpenBB` | Non reconnue | REJECT | Changement d'organisation inexpliqué selon le dépôt audité, licence à clarifier, dépendance très lourde. |
| `ghostfolio`, `rotki` | AGPL-3.0 | REJECT | Applications complètes ; l'AGPL imposerait des obligations à un code dérivé. Restent des alternatives autonomes. |
| `skfolio`, `Riskfolio-Lib`, `quantstats` | BSD-3, BSD-3, Apache-2.0 | REJECT (V1) | L'optimisation n'est pas demandée en V1 ; nos métriques sont peu nombreuses et testables. À réévaluer en phase 7. |
| `snyk/agent-scan`, `cisco mcp-scanner`, `SkillSpector` | Apache-2.0 | REJECT (V1) | Aucun serveur MCP ni Skill tiers n'est installé en V1, donc rien à analyser. À réévaluer si cela change. |
| Serveurs MCP de courtiers et bourses (Alpaca, Kraken, Binance, Bybit, OKX, etc.) | Diverses | REJECT | Mauvais courtier, et capacités d'ordre qui violeraient notre règle. |
| Bots autonomes, perpétuels, memecoins, marchés de prédiction | Diverses | REJECT | Hors périmètre et contraires à la validation humaine. |

## 3. Projets liés à Trade Republic

Aucun n'est référencé par AI Trading Desk ; ils proviennent de nos recherches.

| Composant | Statut | Justification |
|---|---|---|
| **Export CSV officiel de l'application** | **ADOPT** | Seule source officielle, structurée et couvrant titres, crypto et espèces. |
| `blastik/trade-republic-importer-addon` (MIT) | ADAPT | Documente les 23 colonnes du CSV et de nombreux cas. Nous réécrivons l'import en Python et citons la source. |
| `pytr-org/pytr` (MIT) | REJECT | API privée interdite par le contrat. Se présente comme l'interface web officielle et embarque un résolveur de jeton anti-robot AWS WAF. Contient des fonctions d'ordre. |
| `visusnet/trade-republic-mcp-server` (MIT) | REJECT | API privée. Le README annonce les ordres « coming soon », mais le code **enregistre déjà** `place_order`, `modify_order` et `cancel_order`. Livré avec une Skill de trading autonome. |
| `j0nl1/trade-republic-mcp` (sans licence) | REJECT | API privée ; PIN dans la configuration ou en argument de commande ; pas de licence. |
| `gastmaier/pytr-mcp` (sans licence) | REJECT | Lecture seule, mais fondé sur pytr et sans licence. |
| `TommasoLovergine/traderepublic-mcp-py` (MIT) | REJECT | Lecture seule bien pensée, mais même API privée et même jeton anti-robot. |
| Finatic | REJECT (V1) | Tiers non officiel, voir `TRADING_PLATFORM_INTEGRATION.md`. |
| Agrégateur PSD2 agréé | Option différée | Légal et officiel, mais limité au compte espèces. |

## 4. Bilan

- **Repris** : l'export officiel, la connaissance du format CSV, `yfinance` derrière une interface, `bt` pour les tests, deux Skills de contrôle après relecture.
- **Écrit par nous** : portefeuille, risque, décision, approbation, simulation, réconciliation, serveurs MCP, tableau de bord. C'est le cœur de la sécurité et rien d'existant ne remplit les exigences.
