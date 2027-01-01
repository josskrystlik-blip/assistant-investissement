# Traçabilité des exigences

Mise à jour : 01/01/2027, lot L11. `test_documents.py` vérifie que chaque essai cité existe et que chaque exigence a un statut et une preuve.

**Statuts** : Hors périmètre, Implémentée, Vérifiée. « Implémentée » : le code existe et est testé, mais une preuve dépend d'un élément réel, précisé à la fin. Une exigence ne devient « Vérifiée » qu'avec la preuve d'un test réussi.
**§ source** renvoie à la section du cahier des charges. **Référence** renvoie à un document du dossier `docs/`.

**Préfixes des tests** : UNIT unitaire, INT intégration, FUNC fonctionnel, E2E bout en bout, SEC sécurité, EVAL évaluation d'agent, ARCH architecture, CI contrôle automatique, OPS exploitation, DOC contrôle documentaire.

## Règle absolue et approbation

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-001 | 2 | Aucune transaction réelle sans validation humaine explicite | Approval | `approval/`, `execution/`, migrations 0005 et 0006 | SEC-001 `test_approval_postgres.py`, `test_execution_postgres.py` ; E2E-001 `test_full_journey.py` | L5, L6 | Vérifiée | ARCHITECTURE.md §7 |
| REQ-002 | 2 | Aucun contournement par agent, MCP, tâche planifiée ou API | Approval, MCP | `approval/`, `entrypoints/`, droits SQL | SEC-002 `test_approval_postgres.py` ; SEC-003 `test_mcp.py` | L5, L7 | Vérifiée | SECURITY.md §3 |
| REQ-003 | 2 | Proposition précise : instrument, sens, quantité, montant maximum, validité | Decision | `risk/domain/operation.py`, `decision/domain/proposal.py` | UNIT-001 `test_proposal.py`, `test_risk.py` | L4 | Vérifiée | TRADING_RULES.md §3 |
| REQ-004 | 2 | Toute modification invalide l'approbation | Approval | `decision/domain/proposal.py`, `approval/domain/signing.py` | UNIT-002 `test_proposal.py`, SEC-004 `test_approval_postgres.py` | L5 | Vérifiée | ARCHITECTURE.md §6 |
| REQ-005 | 4 | Aucun code d'exécution réelle ; interface d'ordre non enregistrable | Execution | aucune interface réelle ; contrat d'import sans réseau | SEC-005 `test_execution_postgres.py`, ARCH-001 `make imports` | L6 | Vérifiée | TRADING_PLATFORM_INTEGRATION.md §6 |
| REQ-006 | 7 | États contrôlés, aucune transition non prévue | Decision | `decision/domain/state.py`, migration 0004 | UNIT-003 `test_proposal.py`, INT-001 `test_decision_postgres.py` | L4 | Vérifiée | ARCHITECTURE.md §6 |
| REQ-007 | 7 | Proposition approuvée non modifiable | Decision | migrations 0004 et 0005, ajout seul | INT-002 `test_portfolio_postgres.py`, SEC-004 `test_approval_postgres.py` | L4 | Vérifiée | DATA_MODEL.md §3 |
| REQ-008 | 8 | Utilisateur authentifié par une action explicite sur une interface de confiance | Approval | `entrypoints/console`, `approval/` | SEC-006 `test_console.py`, `test_approval_postgres.py` | L5 | Implémentée | ARCHITECTURE.md §7 |
| REQ-009 | 8 | Approbation liée cryptographiquement à la proposition exacte | Approval | `approval/adapters/webauthn.py` | SEC-007 `test_approval_postgres.py` | L5 | Vérifiée | ARCHITECTURE.md §7 |
| REQ-010 | 8 | Protection contre le rejeu | Approval | `challenge`, `signature` | SEC-008 `test_approval_postgres.py` | L5 | Vérifiée | DATA_MODEL.md §3 |
| REQ-011 | 5.1, 8 | Protection contre les doubles validations et doublons | Approval, Risk | R-13 ; clé primaire d'`approval` | UNIT-004 `test_risk.py`, SEC-009 `test_approval_postgres.py`, SEC-054 `test_concurrency.py` | L5 | Vérifiée | DATA_MODEL.md §3 |
| REQ-012 | 5.1, 7 | Expiration des propositions | Decision | `decision/application/service.py`, à chaque page et proposition | UNIT-005, INT-003 `test_decision_postgres.py`, `test_approval_postgres.py` | L5 | Vérifiée | ARCHITECTURE.md §6 |
| REQ-013 | 5.1 | Historique des validations | Approval | `proposal_event`, `approval`, `signature`, journal d'audit | INT-004 `test_approval_postgres.py` | L5 | Vérifiée | DATA_MODEL.md §3 |
| REQ-014 | 11 | Aucune double exécution d'une proposition | Execution | clé primaire d'`execution`, migration 0006 | SEC-010 `test_execution_postgres.py`, SEC-054 `test_concurrency.py` | L6 | Vérifiée | DATA_MODEL.md §3 |

## Portefeuille et intégration

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-015 | 2 | Récupérer les données du portefeuille par une voie autorisée | Portfolio | `portfolio/adapters/trade_republic.py` | INT-010, INT-011 `test_portfolio_csv.py` | L2 | Implémentée | TRADING_PLATFORM_INTEGRATION.md §4.1 |
| REQ-016 | 4 | Import CSV de secours | Portfolio | `portfolio/adapters/manual_csv.py` | INT-012 `test_portfolio_csv.py` | L2 | Vérifiée | TRADING_PLATFORM_INTEGRATION.md §6 |
| REQ-017 | 4 | `BrokerAdapter` remplaçable sans toucher au métier | Portfolio | `portfolio/ports.py` | INT-013 `test_portfolio_csv.py`, ARCH-001 `make imports` | L2 | Vérifiée | TRADING_PLATFORM_INTEGRATION.md §6 |
| REQ-018 | 4 | Capacités déclarées, aucune capacité artificielle | Portfolio | `capabilities()` | UNIT-010 `test_portfolio_csv.py` | L2 | Vérifiée | TRADING_PLATFORM_INTEGRATION.md §6 |
| REQ-019 | 5.1 | Positions, espèces et historique exacts | Portfolio | `portfolio/domain/ledger.py`, `control.py`, `cli/review.py` | UNIT-011 `test_portfolio_ledger.py`, INT-014 `test_portfolio_postgres.py` | L2 | Implémentée | DATA_MODEL.md §4 |
| REQ-020 | 16 | Actions, ETF et cryptos correctement représentés | Portfolio | `portfolio/domain/instrument.py` | UNIT-012 `test_portfolio_ledger.py`, INT-015 `test_portfolio_postgres.py` | L2 | Vérifiée | TRADING_PLATFORM_INTEGRATION.md §5 |
| REQ-021 | 5.2 | Imports idempotents et atomiques | Portfolio | `portfolio/application/service.py`, migration 0002 | INT-016 `test_portfolio_postgres.py` | L2 | Vérifiée | ARCHITECTURE.md §8 |
| REQ-022 | 5.1 | Valorisation, répartition et performance | Portfolio | `portfolio/domain/valuation.py`, `performance.py` | UNIT-013 `test_portfolio_value.py`, INT-053 `test_market_data_postgres.py` | L3 | Implémentée | DATA_MODEL.md §4 |
| REQ-023 | 2, 5.1 | Suivi et réconciliation des opérations | Execution | `execution/domain/reconciliation.py`, `execution/application/service.py` | INT-017 `test_execution_postgres.py`, E2E-001 `test_full_journey.py` ; export de l'utilisateur à essayer | L6 | Implémentée | ARCHITECTURE.md §8 |
| REQ-024 | 4 | Simulation des ordres | Execution | `execution/adapters/paper.py` | UNIT-014 `test_execution.py`, FUNC-001 `test_execution_postgres.py` | L6 | Vérifiée | EXECUTION_GUIDE.md §1 |
| REQ-025 | 4 | Exécution réelle par l'humain dans l'application | Execution | fiche d'ordre de la console | FUNC-002 `test_full_journey.py` ; ordre réel jamais essayé | L6 | Implémentée | EXECUTION_GUIDE.md §2 |

## Marché, actualités et stratégies

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-026 | 2, 5.1 | Prix, historique, volumes, indicateurs | Market Data | `market_data/`, migration 0003 | UNIT-020, INT-020 `test_market_data.py`, INT-051 à INT-053 `test_market_data_postgres.py` | L3 | Implémentée | ARCHITECTURE.md §11 |
| REQ-027 | 5.1 | Données fondamentales | Market Data | aucun : abonnement payant requis | Aucun | Aucun | Hors périmètre | ARCHITECTURE.md §11 |
| REQ-028 | 9 | Données manquantes, anciennes ou incertaines signalées | Market Data | `shared/data_state.py`, `market_data/domain/prices.py`, R-10 | UNIT-021 `test_market_data.py`, FUNC-003 `test_decision_postgres.py` | L3, L4 | Vérifiée | ARCHITECTURE.md §11 |
| REQ-029 | 2, 5.1 | Actualités, résultats, événements économiques et crypto, horodatés et sourcés | News | `news/` ; pas de calendrier des résultats (offre payante) | UNIT-042 `test_news.py`, INT-022 `test_agents.py` | L8 | Implémentée | AGENTS_GUIDE.md §2 |
| REQ-030 | 2 | Détecter des opportunités | Strategy | `strategy/domain/signals.py`, `get_signals` | FUNC-004 `test_strategies.py` | L10 | Implémentée | STRATEGIES_GUIDE.md §4 |
| REQ-031 | 10 | Stratégies isolées et configurables | Strategy | `strategy/domain/rules.py`, `strategy/adapters/plan_json.py`, migration 0008 | UNIT-022 `test_strategy.py`, INT-024 `test_strategies.py` | L10 | Vérifiée | STRATEGIES_GUIDE.md §2 |
| REQ-032 | 10 | Coûts, liquidité, disponibilité et dividendes dans les backtests | Strategy | `strategy/domain/engine.py`, dividendes dans `market_data/adapters/eodhd.py` | UNIT-023 `test_strategy.py`, INT-023 `test_strategy_cross_check.py` | L10 | Vérifiée | STRATEGIES_GUIDE.md §1 |
| REQ-033 | 10 | Absence d'anticipation ; biais du survivant signalé | Strategy | `strategy/domain/engine.py` ; biais du survivant affiché, non corrigé | UNIT-024 `test_strategy.py`, FUNC-012 `test_strategies.py` | L10 | Vérifiée | STRATEGIES_GUIDE.md §5 |
| REQ-034 | 10 | Huit métriques demandées | Strategy | `strategy/domain/metrics.py` | UNIT-025 `test_strategy.py`, INT-023 `test_strategy_cross_check.py` | L10 | Vérifiée | STRATEGIES_GUIDE.md §4 |
| REQ-035 | 10 | Séparation entraînement, validation et test | Strategy | `strategy/domain/evaluation.py` | UNIT-026 `test_strategy.py` | L10 | Vérifiée | STRATEGIES_GUIDE.md §4 |
| REQ-036 | 10 | Aucune promesse de performance future | Dashboard | avertissement près de chaque performance | FUNC-005 `test_dashboard.py`, FUNC-012 `test_strategies.py` | L9, L10 | Vérifiée | ARCHITECTURE.md §12 |

## Risque et décision

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-037 | 5.2, 7 | Contrôles déterministes dans le backend, sans IA | Risk | `risk/domain/rules.py` | UNIT-030 `test_risk.py`, ARCH-001 | L4 | Vérifiée | TRADING_RULES.md §2 |
| REQ-038 | 7 | Huit paramètres configurables et versionnés | Risk | `risk/domain/profile.py`, `risk_profile` | UNIT-031 `test_risk.py`, `test_decision_postgres.py` | L4 | Vérifiée | TRADING_RULES.md §1 |
| REQ-039 | 7 | Valeurs provisoires identifiées ; configuration exigée avant le réel | Risk | R-00, statut PLACEHOLDER | UNIT-032 `test_risk.py`, FUNC-006 `test_decision_postgres.py` | L4 | Vérifiée | TRADING_RULES.md §1 |
| REQ-040 | 7 | Rejet possible malgré l'avis de tous les agents | Decision | `decision/application/service.py` | FUNC-007 `test_decision_postgres.py` | L4 | Vérifiée | ARCHITECTURE.md §9 |
| REQ-041 | 5.1 | Concentration, volatilité, drawdown et cohérence | Risk | R-00 à R-13 | UNIT-033 `test_risk.py` | L4 | Vérifiée | TRADING_RULES.md §2 |
| REQ-042 | 5.1 | Propositions justifiées et détaillées | Decision | `decision/domain/proposal.py`, `analysis_ids` | FUNC-008 `test_decision_postgres.py`, `test_agents.py` | L4, L8 | Vérifiée | TRADING_RULES.md §3 |

## Agents

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-043 | 6 | Six agents avec responsabilités et outils limités | Agents | `assistant/.claude/agents/` | SEC-020 `test_analysis.py` ; **EVAL-001 non réalisé**, faute de modèle | L8 | Implémentée | AGENTS_SPECIFICATION.md §2 |
| REQ-044 | 6 | Réponse structurée et validable | Agents | `analysis/`, schéma JSON | UNIT-040 `test_agents.py` | L8 | Vérifiée | AGENTS_SPECIFICATION.md §5 |
| REQ-045 | 6 | Aucune donnée inventée | Agents, Decision | `analysis/domain/citation.py`, `numbers.py` | UNIT-041 `test_analysis.py`, EVAL-002 `test_agents.py` ; un nombre en toutes lettres passe | L8 | Implémentée | MCP_TOOLS.md §6 |
| REQ-046 | 6 | L'Execution Analyst ne peut pas exécuter | Agents | droits SQL et outils | SEC-003 `test_mcp.py`, SEC-020 `test_analysis.py` | L8 | Vérifiée | AGENTS_SPECIFICATION.md §2 |
| REQ-047 | 11, 12 | Résistance à l'injection dans les contenus externes | Agents | `news/domain/article.py`, `submit_analysis` | SEC-021 `test_agents.py` ; **EVAL-003 non réalisé**, faute de modèle | L8 | Implémentée | SECURITY.md §3 |

## MCP

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-048 | 8 | `trading-read-mcp` et ses neuf fonctions | MCP | `entrypoints/mcp/read.py` | INT-030 `test_mcp.py`, INT-024 `test_strategies.py` | L7 | Vérifiée | MCP_TOOLS.md §5 |
| REQ-049 | 8 | `trading-approval-mcp` et ses six fonctions | MCP | `entrypoints/mcp/approval.py`, `decision/domain/sizing.py` | INT-031 `test_mcp.py`, UNIT-034 `test_sizing.py` | L7 | Vérifiée | MCP_TOOLS.md §6 |
| REQ-050 | 8 | Séparation des permissions entre serveurs | MCP | comptes `ta_read` et `ta_propose`, `compose.yaml` | SEC-022 `test_mcp.py` | L7 | Vérifiée | MCP_TOOLS.md |
| REQ-051 | 8 | Outils documentés : paramètres, réponses, erreurs, permissions | MCP | `docs/MCP_TOOLS.md` | DOC-001 `test_mcp.py` | L7 | Vérifiée | MCP_TOOLS.md |

## Tableau de bord

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-052 | 9 | Cinq vues : générale, portefeuille, analyses, propositions, performances | Dashboard | `entrypoints/dashboard` | FUNC-010, FUNC-012 `test_strategies.py`, SEC-040 à SEC-043 `test_dashboard.py` | L9, L10 | Vérifiée | DASHBOARD_GUIDE.md |
| REQ-053 | 9 | Valeurs traçables vers leur source ; données manquantes, anciennes ou incertaines affichées | Dashboard | source, date et état de chaque cours | FUNC-011 `test_dashboard.py` | L9 | Vérifiée | DATA_MODEL.md §1 |
| REQ-054 | 9 | Comparaison à des indices, frais et coûts | Dashboard | `portfolio/domain/results.py`, `market_data/domain/benchmark.py` | UNIT-050 `test_results.py` | L9 | Vérifiée | DATA_MODEL.md §4 |

## Sécurité et exploitation

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-055 | 12 | Aucun secret dans Git, prompts ou journaux | Transverse | detect-secrets, `shared/logging.py` | SEC-030 `make secrets` ; SEC-031 `test_secrets.py` | L1 | Vérifiée | SECURITY.md §3 |
| REQ-056 | 12 | Aucun identifiant Trade Republic dans le système | Transverse | `shared/config.py` | SEC-032 `test_secrets.py` | L1 | Vérifiée | SECURITY.md §1 |
| REQ-057 | 12 | Moindre privilège et contrôle d'accès | Transverse | `deploy/postgres/roles.sql`, migration 0001, `compose.yaml` | SEC-033 `test_database_rights.py`, SEC-022 `test_mcp.py`, SEC-050 `test_deployment.py`, SEC-051 `test_surface.py` | L1, L7 | Vérifiée | SECURITY.md §2 |
| REQ-058 | 12 | Chiffrement des données sensibles et sauvegardes | Exploitation | `deploy/backup.sh` ; disque chiffré par le système de l'utilisateur | OPS-001 `ci.yml` ; le chiffrement du disque ne se vérifie pas d'ici | L11 | Implémentée | OPERATIONS.md §2 |
| REQ-059 | 12 | Restauration éprouvée | Exploitation | `deploy/restore.sh`, `docs/OPERATIONS.md` | OPS-002 `ci.yml` | L11 | Vérifiée | OPERATIONS.md §3 |
| REQ-060 | 12, 16 | Journal d'audit complet et altération détectable | Audit | `audit/`, migration 0001 | SEC-034 `test_database_rights.py`, `test_audit_chain.py`, `test_audit_postgres.py` | L1 | Vérifiée | DATA_MODEL.md §3 |
| REQ-061 | 12 | Sessions protégées et interfaces locales | Console | `entrypoints/console/guard.py`, `session.py` | SEC-035 `test_console.py`, SEC-052 `test_surface.py` | L5 | Vérifiée | API.md §1 |
| REQ-062 | 12 | Composants communautaires isolés, dépendances documentées | Transverse | `uv.lock`, pip-audit | CI-001 `make audit`, SEC-050 `test_deployment.py` | L1 | Vérifiée | THIRD_PARTY_DEPENDENCIES.md §6 |
| REQ-063 | 12 | Aucun contournement de l'authentification Trade Republic | Transverse | liste de paquets interdits | CI-002 `test_secrets.py` | L1 | Vérifiée | SECURITY.md §1 |

## Qualité et documentation

| ID | § source | Exigence | Composant | Implémentation | Tests | Lot | Statut | Référence |
|---|---|---|---|---|---|---|---|---|
| REQ-064 | 5.2 | Architecture hexagonale vérifiée | Transverse | import-linter | ARCH-001 `make imports` | L1 | Vérifiée | ARCHITECTURE.md §3 |
| REQ-065 | 5.2 | Typage strict et configuration externalisée | Transverse | MyPy, pydantic-settings | CI-003 `make types`, `test_shared.py` | L1 | Vérifiée | ARCHITECTURE.md §3 |
| REQ-066 | 5.2 | Erreurs centralisées et observabilité | Transverse | `shared/errors.py`, `shared/logging.py`, `cli/health.py` | UNIT-060 `test_secrets.py`, INT-040 et OPS-004 `test_health.py` | L1, L11 | Vérifiée | ARCHITECTURE.md §13 |
| REQ-067 | 11 | Couverture : 90 % critique, 80 % globale, 100 % autorisation | CI | 90 % global, 100 % sur les sept domaines critiques | CI-004 `make test` | L1, L4, L5 | Vérifiée | TEST_STRATEGY.md §3 |
| REQ-068 | 11 | Parcours E2E en neuf étapes | CI | `tests/e2e` | E2E-001 `test_full_journey.py` | L6, L8, L10 | Vérifiée | BACKLOG.md §5 |
| REQ-069 | 13 | Documentation complète et à jour | Documentation | `docs/` | DOC-002 `test_documents.py` ; le fond reste à relire | L11 | Vérifiée | TEST_STRATEGY.md §1 |
| REQ-070 | 16 | Système déployable et reproductible | Exploitation | Docker Compose, `docs/DEPLOYMENT.md` | OPS-003 `ci.yml`, qui exécute le guide | L11 | Vérifiée | DEPLOYMENT.md |
| REQ-071 | 14 | Rapport en huit points après chaque phase | Méthode | `docs/reports/` | DOC-002 `test_documents.py` | Tous | Vérifiée | BACKLOG.md §5 |

## Exigence hors périmètre

- **REQ-027** : données fondamentales. Chez EODHD, elles commencent à 59,99 $ par mois. Rien n'est affiché à leur place.

## Exigences dépendant d'un élément externe

- **Clé d'accès réelle (REQ-008)** : « Implémentée » et non « Vérifiée » tant que l'utilisateur n'a pas essayé son propre appareil. Les essais utilisent une clé logicielle et la clé virtuelle de Chromium.
- **Exactitude de l'import (REQ-015, REQ-019)** : « Implémentée » et non « Vérifiée » tant qu'un export réel de l'utilisateur n'a pas été rapproché de ses soldes.
- **Fraîcheur et exactitude des prix** : dépendent d'un fournisseur sans garantie en version gratuite.
- **Agents (REQ-043, REQ-045, REQ-047)** : aucun modèle réel n'a été évalué. Le code qui vérifie leurs réponses, lui, est testé.
- **Opportunités (REQ-030)** : essayées sur des cours fictifs seulement.
- **Chiffrement (REQ-058)** : les sauvegardes sont chiffrées et essayées ; le disque dépend du réglage de votre ordinateur.
- **Exécution réelle** : passée par l'humain, donc seulement constatée après coup par réconciliation.

Total : 71 exigences, dont 1 hors périmètre.
