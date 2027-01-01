# Stratégie de test

## 1. Les niveaux

| Niveau | Dossier | Ce qu'il prouve |
|---|---|---|
| Unitaire | `tests/unit` | Calculs, règles, transitions, erreurs, sans base. Certains essais tirent leurs valeurs au hasard |
| Intégration | `tests/integration` | Base PostgreSQL réelle, console, serveurs MCP, tableau de bord, avec les droits SQL de chaque service |
| Sécurité | `tests/security` | Droits, surface exposée, gestes simultanés, conteneurs, secrets |
| Bout en bout | `tests/e2e` | Le parcours en neuf étapes, de l'import à la mise à jour du portefeuille |
| Documents | `tests/unit/test_documents.py` | Liens, commandes citées, exigences, menaces et rapports |
| Déploiement | `.github/workflows/ci.yml` | Installation par le seul guide, conteneurs, réseau, sauvegarde et restauration |

Les types `FUNC` et `EVAL` de la traçabilité sont rangés avec les essais d'intégration.

## 2. Règles

- Les données sont fictives. Aucun export réel n'entre dans le dépôt.
- Un essai de base de données échoue si la base manque ; il n'est jamais ignoré.
- Tout avertissement est une erreur, connexion oubliée comprise.
- Un essai ne s'affaiblit pas pour faire passer une livraison.
- Un calcul important est comparé à une autre source : valeurs faites à la main, ou l'outil `bt` pour les stratégies.
- Les essais de sécurité énumèrent ce qui existe (routes, tables, outils, services) : un ajout non protégé les fait échouer.

## 3. Seuils

| Portée | Minimum |
|---|---|
| Total | 90 % |
| Risque, décision, approbation, exécution, serveurs MCP, analyses, stratégies | 100 % |

La couverture dit ce qui a été parcouru, pas ce qui est juste.

## 4. Lancer

```console
make check
make audit
```

`make check` demande `TA_TEST_ADMIN_URL`, un serveur PostgreSQL **réservé aux essais** (voir le [README](../README.md)). Les contrôles GitHub lancent les deux sur PostgreSQL 18 à chaque modification et chaque lundi.

## 5. Ce que les essais ne prouvent pas

- Que votre export réel est lu correctement : comparez vos soldes ([IMPORT_GUIDE.md](IMPORT_GUIDE.md)).
- Que votre appareil signe : les essais utilisent une clé logicielle et la clé virtuelle de Chromium.
- Que les cours d'EODHD sont justes.
- Que les agents raisonnent bien : aucun modèle réel n'a été évalué ([AGENTS_SPECIFICATION.md](AGENTS_SPECIFICATION.md) §6).
- Que le système résiste à un attaquant expérimenté : aucun audit extérieur n'a eu lieu.
