# Modèle de données

Statut : validé avec l'architecture le 31/12/2026. Base : PostgreSQL. Existent à ce jour : `audit_log` (L1), le portefeuille (L2), les données de marché (L3), le risque et les propositions (L4), les approbations (L5), les exécutions (L6).

## 1. Conventions

- Montants `NUMERIC(20,8)`, quantités `NUMERIC(38,18)` : les cryptos demandent jusqu'à 18 décimales.
- Devise toujours explicite. Horodatages `TIMESTAMPTZ` en UTC.
- Identifiants UUID. Aucune suppression sur les tables d'audit, d'approbation et de transactions.
- Chaque valeur issue de l'extérieur renvoie à un `source_snapshot`.

## 2. Schéma

```mermaid
erDiagram
  PORTFOLIO ||--o{ MOVEMENT : contient
  PORTFOLIO ||--o{ CONTROL_BALANCE : controle
  CONTROL_BALANCE ||--o{ CONTROL_POSITION : detaille
  IMPORT_BATCH ||--o{ MOVEMENT : apporte
  MOVEMENT ||--o| QUALIFICATION : precisee_par
  INSTRUMENT ||--o{ MOVEMENT : concerne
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
  PROPOSAL ||--o{ CHALLENGE : defi
  CHALLENGE ||--o| SIGNATURE : reponse
  PROPOSAL ||--o| APPROVAL : approuvee_par
  CREDENTIAL ||--o{ SIGNATURE : signe
  SIGNATURE ||--o| APPROVAL : prouve
  PROPOSAL ||--o{ PROPOSAL_EVENT : historise
  PROPOSAL ||--o| EXECUTION : aboutit
  EXECUTION ||--o{ RECONCILIATION : rapprochee
  MOVEMENT ||--o| RECONCILIATION : prouve
```

## 3. Tables principales

| Table | Champs essentiels | Contraintes |
|---|---|---|
| `portfolio` | nom, `kind` (REAL, PAPER), format de fichier admis | Un ordre simulé n'y écrit rien : le portefeuille simulé est calculé à la lecture |
| `instrument` | classe (STOCK, FUND, CRYPTO, BOND, DERIVATIVE, PRIVATE_FUND), symbole, nom | Symbole unique : ISIN valide, ou sigle pour les cryptos. FUND couvre les ETF, que l'export ne distingue pas |
| `listing_candidate` | recherche, symbole du fournisseur, nom, devise | Cotations proposées par le fournisseur |
| `listing` | instrument, fournisseur, symbole, confirmé le | Écrit par le compte de l'utilisateur seulement. La dernière confirmation fait foi ; ajout seul |
| `import_batch` | empreinte du fichier, version de format, date, nombre de lignes | Empreinte unique par portefeuille |
| `movement` | id externe, référence courte, compte, catégorie, type, quantité, prix, montant, frais, taxe, devise, taux, coût déclaré | Unique (portefeuille, id externe, catégorie, type) ; ajout seul |
| `qualification` | mouvement, coût éventuel, note | Une réponse définitive par mouvement. Les points ouverts sont recalculés ; un seul interdit les propositions réelles |
| `control_balance` | compte, date, espèces ; quantités dans `control_position` | Comparé sans tolérance aux valeurs reconstruites à la même date |
| `source_snapshot` | nature (SEARCH, PRICES), instrument, fournisseur, symbole, obtenu le, empreinte du contenu | Immuable |
| `price_bar` | relevé, jour, OHLC en euros tels que négociés, volume, division, dividende | Dividende vide : inconnu. Unique (relevé, jour). Un cours corrigé s'ajoute ; le plus récent fait foi |
| `news_fetch` | fournisseur, flux, instrument éventuel, date, empreinte | Une ligne par collecte réussie |
| `news_item` | titre, texte (4 000 caractères au plus), URL, publié le, vu le | URL canonique unique ; la première version lue reste. Instruments dans `news_mention` |
| `analysis` | agent, portée, instrument, contenu, empreinte | Conforme au schéma JSON. Copie des relevés cités dans `analysis_reading`, actualités dans `analysis_news` |
| `strategy_plan` | fichier de l'utilisateur, empreinte, date | Ajout seul, écrit par le compte de l'utilisateur seulement. Le dernier fait foi |
| `strategy_run` | plan, version du moteur, empreinte des cours, rapport, date | Ajout seul. Mêmes cours, même plan, même version : même rapport |
| `risk_profile` | version, limites, statut (PLACEHOLDER, CONFIRMED), signature | Ajout seul ; CONFIRMED exige la signature de ces limites ; écrit par le compte de l'utilisateur seulement. La dernière version fait foi |
| `proposal` | compte, mode, instrument, sens, quantité, prix limite, montant maximum, frais estimés, validité, justification, empreinte, `supersedes_id` | Ajout seul, donc jamais modifiée. Empreinte revérifiée à chaque lecture |
| `risk_verdict` | proposition, version du profil, résultat, détail par règle, date | Ajout seul |
| `enrolment` | empreinte du code, expire le | Écrite par `ta_admin` seulement ; une clé au plus par invitation |
| `credential` | clé publique, nom, compteur, invitation, signature d'autorisation | Exige une invitation valable et, si une clé active existe, sa signature |
| `credential_revocation` | clé, raison, date | Écrite par `ta_admin` seulement |
| `challenge` | but, cible, contenu exact, aléa, expire le | Valable deux minutes |
| `signature` | défi, clé, réponse complète, compteur, date | Une seule par défi ; refusée si le défi est périmé ou la clé révoquée |
| `approval` | proposition, empreinte, version des limites, signature, date | **Unique par proposition** ; écrite par `ta_approve` seulement ; exige la signature de cette empreinte et un dernier verdict favorable |
| `halt_event` | arrêt ou reprise, raison, acteur, signature | La dernière ligne fait foi ; la reprise exige la signature de cet arrêt |
| `proposal_event` | numéro, état, acteur, motif, date | Ajout seul. Un déclencheur refuse toute transition imprévue, une attente sans verdict favorable, une approbation non signée ou tardive, toute avancée pendant un arrêt, une exécution sans ligne `execution` et l'échec d'un ordre réel |
| `execution` | preuve (SIMULATED, DECLARED, RECONCILED), quantité, prix, frais, dates | **Unique par proposition**, qui doit être approuvée. SIMULATED : mode PAPER, valeurs de la proposition, encore valable, hors arrêt. Écrite par `ta_approve` seulement |
| `reconciliation` | exécution, transaction | Une transaction prouve au plus une exécution ; même portefeuille, compte, instrument et sens. Écarts et statut sont recalculés |
| `execution_closure` | exécution, raison | Clôture d'une déclaration erronée, une seule fois |
| `simulation_reset` | portefeuille, raison, date | Les simulations antérieures ne comptent plus, mais restent en base |
| `audit_log` | séquence, acteur, action, contenu, empreinte précédente, empreinte | Ajout seul, chaîné |

## 4. Valeurs calculées

Positions, prix de revient et espèces sont **recalculés** depuis les transactions. Une table de cache pourra être ajoutée, mais ne fera jamais foi.

- **Quantité** : somme signée des quantités (achats, ventes, livraisons, migrations).
- **Prix de revient** : coût moyen pondéré, frais et taxes d'achat inclus. Il reste « inconnu » tant qu'une entrée sans coût n'est pas qualifiée. C'est une convention d'affichage, pas un calcul fiscal.
- **Espèces** : somme des montants, frais et taxes, tous signés, par compte et par devise. À confirmer sur un export de l'utilisateur.
- **Valeur** : quantité multipliée par la dernière clôture connue, avec sa date et son état.
- **Performance** : pondérée par le temps (comparaison à un indice) et par les flux (résultat personnel, à partir d'un an). Deux périmètres : `TOTAL`, espèces comprises, et `INVESTED`, titres seuls. Absente si un cours manque ou si un point reste à qualifier.
- **Résultat par instrument** : latent, réalisé (produit de la vente moins part du coût moyen) et revenus nets. Inconnu si une de ces parts l'est. La somme, avec les intérêts et frais sans instrument, égale le gain global.
- **Repère** : évolution d'un instrument suivi sur la même période, divisions de titres corrigées, dividendes non comptés.

## 5. Conservation

| Donnée | Durée proposée |
|---|---|
| Fichier CSV d'origine | Jamais copié par l'outil, qui ne garde que son empreinte ; l'utilisateur supprime le sien |
| Transactions, propositions, approbations, audit | Durée de vie du projet |
| Prix et actualités | Tant qu'une analyse les cite |
