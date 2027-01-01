# Backlog, planning et critères d'acceptation

Statut : architecture validée le 31/12/2026. Lots L1 à L11 fusionnés au 01/01/2027. Suite : les essais de l'utilisateur ([TRIAL_PLAN.md](TRIAL_PLAN.md)).

## 1. Ordre proposé

L'ordre des lots diffère légèrement de la numérotation des phases : les agents ont besoin des outils MCP, qui ont besoin des règles métier. Le risque et l'approbation passent donc avant les agents.

```mermaid
flowchart LR
  L0["L0 Prérequis"] --> L1["L1 Socle"] --> L2["L2 Import et portefeuille"] --> L3["L3 Données de marché"]
  L3 --> L4["L4 Risque et décision"] --> L5["L5 Approbation"] --> L6["L6 Simulation et réconciliation"]
  L6 --> L7["L7 Serveurs MCP"] --> L8["L8 Agents et actualités"]
  L3 --> L9["L9 Tableau de bord"]
  L6 --> L9
  L3 --> L10["L10 Stratégies et backtests"]
  L8 --> L11["L11 Durcissement et livraison"]
  L9 --> L11
  L10 --> L11
```

## 2. Lots

Priorité : P0 indispensable, P1 important, P2 souhaitable. Taille relative : S, M, L.

| Lot | Phase | Contenu | Priorité | Taille |
|---|---|---|---|---|
| L0 | Préalable | Décisions de l'utilisateur, export réel anonymisé, dépôt privé | P0 | S |
| L1 | 8, 9, 10 | Structure, CI, PostgreSQL, types de base, erreurs, journal d'audit, `CLAUDE.md` | P0 | M |
| L2 | 4 (données) | Import de l'export officiel, format de secours, positions, espèces, contrôles | P0 | L |
| L3 | 4 (données) | Fournisseur de prix, correspondances, fraîcheur, indicateurs, valorisation, performance | P0 | L |
| L4 | 4 | Profil de risque, règles R-01 à R-13, moteur de décision, états | P0 | L |
| L5 | 4, 5 | Console, passkey, empreinte, anti-rejeu, expiration, arrêt d'urgence | P0 | L |
| L6 | 4 | Simulation, fiche d'ordre, déclaration, réconciliation | P0 | M |
| L7 | 5 | `trading-read-mcp`, `trading-approval-mcp`, documentation des outils | P0 | M |
| L8 | 3 | Six agents, schéma, collecte d'actualités, évaluations | P1 | L |
| L9 | 6 | Cinq vues du tableau de bord | P1 | M |
| L10 | 7 | Sept familles de stratégies, moteur de backtest, métriques | P1 | L |
| L11 | 8, 9, 10 | Tests de sécurité complets, sauvegarde et restauration, guides, version livrable | P0 | M |

## 3. Premières étapes concrètes

| Tâche | Lot | Résultat attendu |
|---|---|---|
| T-001 | L0 | Réponses aux questions ouvertes (section 6) |
| T-002 | L0 | Un export CSV réel, nettoyé localement avant partage |
| T-003 | L0 | Dépôt GitHub privé, si l'utilisateur l'accepte |
| T-004 | L1 | Projet Python avec Ruff, MyPy, pytest, import-linter, pip-audit en CI |
| T-005 | L1 | Montants, quantités, horloge et erreurs, testés par propriétés |
| T-006 | L1 | PostgreSQL, première migration, comptes SQL séparés |
| T-007 | L1 | Journal d'audit chaîné et test d'altération |
| T-008 | L2 | Lecture stricte du CSV, minimisation, idempotence |
| T-009 | L2 | Reconstruction des positions et des espèces, comparaison aux soldes de contrôle |

## 4. Planning

Je peux écrire le code d'un lot en moins d'une heure, exécution des tests et corrections non comprises. **Le calendrier réel dépend surtout de vous** : validation entre les lots, fourniture d'un export, puis période d'observation en simulation.

| Jalon | Lots | Ce que vous pouvez faire |
|---|---|---|
| J1 Consulter | L0 à L3, début de L9 | Voir votre portefeuille reconstruit et valorisé |
| J2 Décider en simulation | L4 à L7 | Recevoir, approuver et simuler une proposition |
| J3 Analyser | L8 à L10 | Utiliser les agents et comparer des stratégies |
| J4 Réel assisté | L11 | Passer vous-même un ordre approuvé et le voir réconcilié |

Entre J3 et J4, une période d'observation en simulation est nécessaire. Sa durée est fixée à douze semaines ([TRIAL_PLAN.md](TRIAL_PLAN.md)).

## 5. Critères d'acceptation par phase

| Phase | Acceptée lorsque |
|---|---|
| 0 Audit | Dépôt décrit à une révision précise ; chaque composant a un statut justifié ; aucun code tiers exécuté |
| 1 Faisabilité | Six capacités évaluées par solution ; contrat cité ; voie autorisée retenue ; inconnues listées |
| 2 Architecture | Modules, droits, états, séquences et données décrits ; décisions motivées ; **validation explicite de l'utilisateur** |
| 3 Agents | 100 % des réponses acceptées sont conformes au schéma ; les cinq essais d'`AGENTS_SPECIFICATION.md` réussissent ; aucun agent n'a d'outil non prévu |
| 4 Décision et risque | Chaque règle testée sous, à et au-dessus de sa limite ; toute transition interdite refusée par le code et la base ; profil PLACEHOLDER bloquant le mode réel ; import réel égal aux soldes de contrôle |
| 5 MCP | Tous les outils documentés et testés ; `approve_order` ne change aucun état ; rejeu, doublon, expiration et modification refusés |
| 6 Tableau de bord | Cinq vues ; chaque valeur affiche source et date ; données manquantes ou anciennes visibles ; aucun bouton d'écriture |
| 7 Stratégies | Coûts inclus ; test d'anticipation réussi ; résultats concordants avec `bt` sur les cas communs ; périodes séparées ; avertissement affiché |
| 8 Tests | Au moins 90 % sur les composants critiques, 80 % au total, 100 % des règles d'autorisation ciblées ; parcours E2E en 9 étapes réussi ; aucun test critique ignoré |
| 9 Sécurité | Chaque menace T-01 à T-16 a une parade testée ou un risque accepté par écrit ; aucun secret détecté ; restauration réussie |
| 10 Documentation | Tous les fichiers demandés à jour ; aucune exigence sans test ou sans justification ; installation reproduite à partir du seul guide |

**Règle de passage** : chaque lot se termine par le rapport en huit points et attend votre accord.

## 6. Questions ouvertes

| ID | Question | Bloque |
|---|---|---|
| Q-01 | Acceptez-vous l'export CSV comme source principale, sans temps réel ? | L2 |
| Q-02 | Pouvez-vous fournir un export réel, nettoyé ? | Fin de L2 |
| Q-03 | Compte ouvert en France ? Compte-titres seul, ou aussi PEA ? | L2 |
| Q-04 | Sur quel ordinateur le système tournera-t-il ? Dispose-t-il de Docker et d'une clé d'accès (empreinte, visage ou clé physique) ? | L1, L5 |
| Q-05 | Claude peut-il voir les montants réels ou seulement des pourcentages ? | **Répondu le 31/12/2026** : pourcentages |
| Q-11 | La quantité peut-elle être calculée par le code à partir d'une part visée ? | **Répondu le 01/01/2027** : oui (ADR-041) |
| Q-06 | Données gratuites au départ, ou EODHD à 19,99 $/mois ? | **Répondu le 31/12/2026** : EODHD, offre gratuite. À revoir avant l'usage réel |
| Q-07 | Vos dix limites de risque (`docs/TRADING_RULES.md` §1) | Simulation et usage réel. En cours ; valeurs gardées hors du dépôt public |
| Q-08 | Création d'un dépôt GitHub privé ? | L1 |
| Q-09 | Quels indices de référence ? | **Répondu en partie le 01/01/2027** : un ETF Monde, à choisir. Tout instrument suivi convient (`docs/DASHBOARD_GUIDE.md` §3). Aucun par défaut |
| Q-10 | Durée d'observation en simulation avant le réel assisté ? | **Répondu le 01/01/2027** : douze semaines et dix propositions au moins ([TRIAL_PLAN.md](TRIAL_PLAN.md)) |
