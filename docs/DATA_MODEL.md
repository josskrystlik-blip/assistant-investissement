# Modèle de données

Statut : validé avec l'architecture le 31/12/2026. Base : PostgreSQL. Seule `audit_log` existe à ce jour.

## 1. Conventions

- Montants `NUMERIC(20,8)`, quantités `NUMERIC(38,18)` : les cryptos demandent jusqu'à 18 décimales.
- Devise toujours explicite. Horodatages `TIMESTAMPTZ` en UTC.
- Identifiants UUID. Aucune suppression sur les tables d'audit, d'approbation et de transactions.
- Chaque valeur issue de l'extérieur renvoie à un `source_snapshot`.

## 2. Schéma

```mermaid
erDiagram
  PORTFOLIO ||--o{ TRANSACTION : contient
  PORTFOLIO ||--o{ CONTROL_BALANCE : controle
  IMPORT_BATCH ||--o{ TRANSACTION : apporte
  INSTRUMENT ||--o{ TRANSACTION : concerne
  INSTRUMENT ||--o{ INSTRUMENT_MAPPING : correspond
  INSTRUMENT ||--o{ PRICE_BAR : cote
  SOURCE_SNAPSHOT ||--o{ PRICE_BAR : justifie
  SOURCE_SNAPSHOT ||--o{ NEWS_ITEM : justifie
  ANALYSIS }o--o{ SOURCE_SNAPSHOT : cite
  INSTRUMENT ||--o{ ANALYSIS : porte_sur
  PROPOSAL }o--o{ ANALYSIS : s_appuie_sur
  PORTFOLIO ||--o{ PROPOSAL : vise
  PROPOSAL ||--|{ RISK_VERDICT : evaluee_par
  RISK_PROFILE ||--o{ RISK_VERDICT : parametre
  PROPOSAL ||--o{ APPROVAL_CHALLENGE : defi
  PROPOSAL ||--o| APPROVAL : approuvee_par
  CREDENTIAL ||--o{ APPROVAL : signe
  PROPOSAL ||--o{ PROPOSAL_EVENT : historise
  PROPOSAL ||--o| EXECUTION : aboutit
  EXECUTION ||--o{ RECONCILIATION : rapprochee
  TRANSACTION ||--o| RECONCILIATION : prouve
```

## 3. Tables principales

| Table | Champs essentiels | Contraintes |
|---|---|---|
| `portfolio` | nom, `kind` (REAL, PAPER), devise | Un achat simulé ne touche jamais un portefeuille REAL |
| `instrument` | classe (STOCK, ETF, CRYPTO, OTHER), ISIN, sigle, nom, devise | ISIN unique et valide ; sigle unique pour les cryptos |
| `instrument_mapping` | fournisseur, symbole, place, confirmé le | Une seule correspondance active par fournisseur |
| `import_batch` | empreinte du fichier, version de format, période, statut | Empreinte unique |
| `transaction` | id externe, catégorie, type, quantité, prix, montant, frais, taxe, devise, taux | Unique (portefeuille, id externe, type) ; ajout seul |
| `import_issue` | ligne, motif, résolution | Un problème bloquant ouvert interdit les propositions réelles |
| `control_balance` | date, espèces, quantités saisies | Comparé aux valeurs reconstruites |
| `source_snapshot` | fournisseur, obtenu le, valable au, empreinte du contenu | Immuable |
| `price_bar` | instrument, place, intervalle, OHLCV, ajusté ou non | Unique (instrument, place, intervalle, date, source) |
| `news_item` | titre, URL, publié le, vu le, source | URL canonique unique |
| `analysis` | agent, version, instrument, contenu, confiance, statut de validation | Conforme au schéma JSON |
| `strategy_run` | stratégie, paramètres, périodes, coûts, métriques | Reproductible : version du code et des données |
| `risk_profile` | paramètres, statut (PLACEHOLDER, CONFIRMED), version | Versionné, jamais modifié |
| `proposal` | contenu signé (voir `ARCHITECTURE.md`, section 7), état, empreinte, `supersedes_id` | Contenu figé par déclencheur dès PENDING_APPROVAL |
| `risk_verdict` | proposition, profil, résultat, détail par règle, moment (création, approbation) | Ajout seul |
| `credential` | clé publique, compteur, enrôlée le, révoquée le | Clé ajoutée ou révoquée par le compte d'administration seulement ; la console ne met à jour que le compteur |
| `approval_challenge` | aléa, empreinte, expire le, utilisé le | Usage unique |
| `approval` | proposition, empreinte, clé, signature, date | **Unique par proposition** |
| `proposal_event` | ancien état, nouvel état, acteur, motif | Transition vérifiée par la base |
| `execution` | preuve (SIMULATED, DECLARED, RECONCILED), quantité, prix, frais | **Unique par proposition** |
| `reconciliation` | exécution, transaction, écart, statut | Une transaction prouve au plus une exécution |
| `audit_log` | séquence, acteur, action, contenu, empreinte précédente, empreinte | Ajout seul, chaîné |

## 4. Valeurs calculées

Positions, prix de revient et espèces sont **recalculés** depuis les transactions. Une table de cache pourra être ajoutée, mais ne fera jamais foi.

- **Quantité** : somme signée des quantités (achats, ventes, livraisons, migrations).
- **Prix de revient** : coût moyen pondéré, frais inclus. C'est une convention d'affichage, pas un calcul fiscal.
- **Espèces** : somme des montants, frais et taxes. Les signes exacts seront confirmés sur un export réel.
- **Performance** : pondérée par le temps (comparaison à un indice) et par les flux (résultat personnel).

## 5. Conservation

| Donnée | Durée proposée |
|---|---|
| Fichier CSV d'origine | Supprimé après import réussi ; seule l'empreinte reste |
| Transactions, propositions, approbations, audit | Durée de vie du projet |
| Prix et actualités | Tant qu'une analyse les cite |
