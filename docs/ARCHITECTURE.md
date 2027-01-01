# Architecture cible

Statut : **validée par l'utilisateur le 31/12/2026.**

## 1. Vue d'ensemble

Un **monolithe modulaire** en Python, organisé en architecture hexagonale, déployé localement avec Docker Compose. Quatre points d'entrée partagent les mêmes règles métier : deux serveurs MCP, une console d'approbation et un tableau de bord.

Trois principes structurent l'ensemble :
1. **Les agents proposent, le code décide, l'humain approuve, l'humain exécute.**
2. **Aucun composant ne peut atteindre Trade Republic.**
3. **Tout chiffre affiché renvoie à un instantané daté et à sa source.**

```mermaid
flowchart TB
  subgraph EXT["Hors système"]
    TR["Application Trade Republic<br/>(utilisée par l'humain)"]
    MD["Fournisseurs de prix"]
    NW["Sources d'actualités"]
  end
  subgraph AG["Zone agents (non fiable)"]
    CC["Claude Code et sous-agents"]
  end
  subgraph BE["Backend (127.0.0.1)"]
    RM["trading-read-mcp"]
    AM["trading-approval-mcp"]
    CO["Console d'approbation<br/>FastAPI et passkey"]
    DB1["Tableau de bord<br/>Streamlit, lecture seule"]
    WK["Tâches planifiées<br/>prix, expiration"]
    CORE["Coeur métier<br/>portefeuille, risque, décision,<br/>approbation, exécution"]
    PG[("PostgreSQL")]
  end
  USER(("Utilisateur"))
  TR -- "export CSV déposé à la main" --> CORE
  MD --> WK
  NW --> WK
  WK --> CORE
  CC -- lecture --> RM
  CC -- proposition --> AM
  RM --> CORE
  AM --> CORE
  CO --> CORE
  DB1 --> CORE
  CORE --> PG
  USER -- "geste passkey" --> CO
  USER --> DB1
  USER -- "passe l'ordre lui-même" --> TR
```

Il n'existe **aucune flèche du backend vers Trade Republic**.

## 2. Modules

| Module | Responsabilité | Ne fait pas |
|---|---|---|
| `portfolio` | Transactions, positions, espèces, valorisation, performance | Appeler un fournisseur |
| `market_data` | Prix, historique, volumes, indicateurs, fondamentaux, fraîcheur | Recommander |
| `news` | Collecte, horodatage, déduplication, sources | Interpréter |
| `analysis` | Vérification des chiffres cités, dépôt des analyses | Influencer une règle de risque |
| `strategy` | Stratégies isolées, signaux, backtests | Accéder au portefeuille réel en écriture |
| `risk` | Règles déterministes, limites, verdict motivé | Appeler un LLM |
| `decision` | Construire la proposition, la soumettre à `risk`, tenir ses états, son empreinte et son expiration | Contourner `risk` |
| `approval` | Passkey, défi, signature, approbation | Exécuter |
| `execution` | Simulation, fiche d'ordre, suivi, réconciliation | Se connecter au courtier |
| `audit` | Journal chaîné en ajout seul | Modifier ou supprimer |
| `shared` | Montants, quantités, horloge, erreurs, identifiants | Contenir des règles métier |

## 3. Couches et dépendances

```mermaid
flowchart LR
  IN["Adaptateurs entrants<br/>MCP, API, console, tâches"] --> APP["Application<br/>cas d'usage"]
  APP --> DOM["Domaine<br/>règles pures"]
  APP --> PORT["Ports<br/>interfaces"]
  OUT["Adaptateurs sortants<br/>PostgreSQL, CSV, prix, simulation"] -. implémentent .-> PORT
```

- Le **domaine** n'importe ni FastAPI, ni SQLAlchemy, ni pandas, ni MCP. `import-linter` le vérifie en CI.
- L'injection de dépendances se fait par constructeur, dans un module de composition unique par processus. Aucun conteneur d'injection n'est nécessaire.
- Montants et quantités en `Decimal`. Les nombres flottants sont réservés aux indicateurs et ne servent jamais à un montant.
- Dates en UTC, affichées en heure de Paris.

## 4. Organisation du code

```
src/trading_assistant/
  shared/  portfolio/  market_data/  news/  analysis/  strategy/
  risk/  decision/  approval/  execution/  audit/
    (chaque module : domain/  application/  ports.py  adapters/)
  entrypoints/
    mcp/  console/  dashboard/  worker/  cli/
tests/  unit/  integration/  functional/  e2e/  security/
migrations/   deploy/   docs/   assistant/.claude/agents/
```

## 5. Processus et droits

| Processus | Compte SQL | Droits |
|---|---|---|
| `read-mcp` | `ta_read` | Lecture ; IBAN et contreparties ne sont jamais importés, le serveur masque montants et quantités |
| `approval-mcp`, `decision` | `ta_propose` | Lecture ; création de propositions et d'analyses ; rejet |
| `console` | `ta_approve` | Lecture ; défis, signatures et approbations ; simulation, déclaration et rapprochement des ordres |
| `worker` | `ta_worker` | Import, prix, actualités, expiration |
| `dashboard` | `ta_read` | Lecture seule, dans une transaction en lecture seule ; affiche les montants après un code d'accès |
| migrations, `keys` | `ta_admin` | Déploiement ; invitation et révocation des clés d'accès |

Seul le service `prices` a un réseau sortant. La console et le tableau de bord publient chacun leur port sur `127.0.0.1` seulement, par deux réseaux séparés sans accès à Internet. Le tableau de bord a sa propre image, seule à contenir Streamlit. Les agents n'ont accès ni aux conteneurs, ni aux secrets, ni à la base.

## 6. Cycle de vie d'une proposition

```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> PENDING_APPROVAL: contrôles de risque réussis
  DRAFT --> REJECTED: refus du moteur de risque
  DRAFT --> CANCELLED: abandon
  PENDING_APPROVAL --> APPROVED: signature valide et risque revérifié
  PENDING_APPROVAL --> REJECTED: refus de l'utilisateur
  PENDING_APPROVAL --> EXPIRED: délai dépassé
  PENDING_APPROVAL --> CANCELLED: annulation
  APPROVED --> EXECUTED: simulation ou exécution déclarée
  APPROVED --> EXPIRED: délai dépassé
  APPROVED --> CANCELLED: annulation
  APPROVED --> FAILED: échec de simulation
  EXECUTED --> [*]
  REJECTED --> [*]
  EXPIRED --> [*]
  CANCELLED --> [*]
  FAILED --> [*]
```

- Toute transition absente du schéma est refusée par le domaine **et** par la base.
- **Le contenu est immuable dès sa création.** L'état se lit dans `proposal_event`, en ajout seul. Pour changer un paramètre, on annule et on crée une nouvelle proposition liée à l'ancienne.
- `EXECUTED` précise toujours sa preuve : `SIMULATED`, `DECLARED` (l'utilisateur dit avoir passé l'ordre) ou `RECONCILED` (retrouvé dans l'export).
- Une exécution retrouvée après expiration crée un **écart à traiter** ; l'état n'est pas réécrit.

## 7. Approbation

### Contenu signé

Identifiant, portefeuille, mode (`PAPER` ou `REAL`), instrument (ISIN ou identifiant crypto), sens, quantité, type d'ordre, prix limite, **montant maximum frais compris**, devise, fin de validité, justification. La version des limites de risque est signée avec l'empreinte de la proposition.

Ce contenu est sérialisé de façon canonique (RFC 8785), puis son empreinte SHA-256 est combinée à un aléa à usage unique pour former le défi WebAuthn. La clé d'accès signe ce défi après vérification de l'utilisateur (empreinte, visage ou code de l'appareil).

Le même mécanisme couvre la connexion, l'ajout d'une clé, la confirmation des limites et la reprise après un arrêt. Le but fait partie du contenu signé : une signature de connexion ne peut pas servir à approuver. À la réponse, l'objet est relu en base ; s'il a changé, la signature ne correspond plus. Le détail est dans `approval/domain/signing.py`.

La base vérifie ce qu'elle peut (usage unique, objet, délais, clé active, dernier verdict favorable, absence d'arrêt). Elle ne sait pas vérifier la signature elle-même : `approval` le fait, et `signatures-verify` peut le refaire sur toutes les réponses conservées.

### Séquence

```mermaid
sequenceDiagram
  actor U as Utilisateur
  participant C as Claude Code
  participant A as trading-approval-mcp
  participant K as Coeur métier
  participant W as Console d'approbation
  participant T as App Trade Republic
  C->>A: propose_order(instrument, sens, part visée, prix limite)
  A->>K: créer DRAFT
  K->>K: calcul de la quantité, puis contrôles de risque déterministes
  alt refus
    K-->>C: REJECTED et motifs
  else accepté
    K-->>C: PENDING_APPROVAL et lien console
  end
  C->>A: approve_order(id)
  A-->>C: ACTION_HUMAINE_REQUISE et lien (aucun changement d'état)
  U->>W: ouvre la proposition
  W->>K: contenu exact et défi à usage unique
  U->>W: geste passkey
  W->>K: signature
  K->>K: vérifie signature, empreinte, délai, unicité, risque
  K-->>W: APPROVED
  alt mode PAPER
    K->>K: simulation, puis EXECUTED (SIMULATED)
  else mode REAL
    K-->>W: fiche d'ordre, signature revérifiée
    U->>T: passe l'ordre lui-même
    U->>W: déclare l'exécution
    W->>K: EXECUTED (DECLARED)
  end
```

`approve_order` figure dans la liste demandée des outils MCP. Il est conservé, mais **il ne peut pas approuver** : il renvoie le lien de la console. C'est la seule lecture compatible avec l'exigence d'une action explicite sur une interface de confiance.

## 8. Import et réconciliation

```mermaid
sequenceDiagram
  actor U as Utilisateur
  participant T as App Trade Republic
  participant I as TradeRepublicReadAdapter
  participant P as Portfolio
  participant X as Execution
  U->>T: exporte les transactions (CSV)
  U->>I: dépose le fichier
  I->>I: vérifie format, supprime les données inutiles
  I->>P: transactions nouvelles (idempotent)
  P->>P: reconstruit positions et espèces
  P-->>U: écarts avec les soldes de contrôle
  X->>P: cherche les exécutions attendues
  X-->>U: rapprochées, manquantes ou hors proposition
```

- Clé d'idempotence : `transaction_id`, catégorie et type de ligne. Une transaction déjà connue dont un montant a changé refuse le fichier. Réimporter le même fichier ne change rien.
- L'import est atomique. Colonne, catégorie ou valeur inattendue : tout le fichier est refusé. Type inconnu dans une catégorie connue : compté selon ses signes et mis « à qualifier ». Rien n'est ignoré en silence.
- `ta_worker` importe ; `ta_approve` enregistre les réponses et les contrôles de l'utilisateur ; `ta_read` et `ta_propose` ne font que lire.
- Le rapprochement automatique exige le même compte, le même instrument, le même sens, la quantité exacte, une date compatible et une correspondance unique. Les autres cas sont tranchés par l'utilisateur. Prix, montant et retard sont comparés ensuite et tout écart est affiché.
- Il se lance à l'ouverture de la console ou par `ta reconcile`, dans une transaction distincte de l'import, avec le compte `ta_approve`.
- Un ordre déclaré compte dans les contrôles de risque jusqu'à son rapprochement ou sa clôture. Les plans d'investissement et le Saveback sont classés « hors proposition ».

## 9. Moteur de risque

Fonction pure : `(proposition, portefeuille, prix, paramètres, horloge) → verdict`. Le verdict liste chaque règle, ses entrées, la limite et le résultat.

| Règle | Contrôle |
|---|---|
| R-00 | Profil confirmé, hors simulation |
| R-01 | Montant maximum par opération |
| R-02 | Exposition maximum par actif |
| R-03 | Exposition maximum par catégorie |
| R-04 | Concentration (part des plus grandes lignes) |
| R-05 | Liquidités minimales après l'opération |
| R-06 | Perte maximale tolérée : baisse actuelle depuis le plus haut |
| R-07 | Limite de volatilité |
| R-08 | Durée de validité |
| R-09 | Quantité vendue inférieure ou égale à la quantité libre |
| R-10 | Prix et portefeuille assez récents |
| R-11 | Écart entre le prix limite et le dernier prix |
| R-12 | Instrument connu et correspondance confirmée |
| R-13 | Doublon : même instrument et même sens déjà en attente |

**Aucune valeur n'est proposée comme adaptée à l'utilisateur.** Le profil de risque a un statut `PLACEHOLDER` ou `CONFIRMED`. Avec un profil `PLACEHOLDER`, seul le mode simulation fonctionne. Un paramètre absent entraîne un refus. Le détail de chaque calcul est dans `TRADING_RULES.md`.

Le moteur ne reçoit aucun avis d'agent : `evaluate` prend l'opération, le profil et des faits. L'avis des agents est conservé avec la proposition, pour l'utilisateur.

## 10. Agents

Ils sont exécutés comme sous-agents de Claude Code, avec une liste d'outils propre à chacun. Voir `AGENTS_SPECIFICATION.md`. Leur sortie est validée par schéma puis comparée aux instantanés. Une panne ou une réponse invalide ne bloque ni la consultation ni le contrôle de risque.

## 11. Données de marché

- Port `MarketDataProvider`. Premier adaptateur : EODHD. Secours : cours saisis à la main.
- Cours quotidiens en euros, tels que négociés, divisions à part. La séance du jour est ignorée tant qu'elle n'est pas terminée.
- Seul le service `prices` sort vers Internet, avec le compte `ta_worker`, qui ne peut pas confirmer une cotation. Docker Compose ne limite pas cette sortie au seul domaine d'EODHD.
- La correspondance entre ISIN et symbole est **confirmée une fois par l'utilisateur**.
- Le prix affiché peut différer de celui de Trade Republic, car la place d'exécution n'est pas la même. L'écart est annoncé dans l'interface.
- États de donnée : `FRESH`, `STALE`, `MISSING`, `UNCERTAIN`. Les trois derniers sont visibles ; ils bloqueront une proposition réelle à partir du lot L4.
- `UNCERTAIN` : variation de plus de 50 % en une séance parmi les dix dernières, clôture hors des bornes du jour, ou écart de plus de 25 % avec un prix payé par l'utilisateur. Ce sont des seuils de qualité des données, pas des limites de risque.
- **Données fondamentales non fournies** : chez EODHD, elles commencent à 59,99 $ par mois.

## 12. Backtesting

Un petit moteur quotidien compte les frais, l'écart achat-vente, le glissement, le volume disponible, les divisions et les dividendes. Comme la simulation, il exécute toujours à un prix défavorable ; ses coûts viennent du plan de l'utilisateur, ceux d'une simulation viennent de la proposition. Une décision prise à la clôture ne s'exécute qu'à la séance suivante. Les données sont séparées en entraînement, validation et test. Les résultats sont comparés à `bt` sur des cas communs. Le biais du survivant est signalé dans chaque rapport lorsque les données ne permettent pas de l'éviter.

## 13. Erreurs, observabilité, exploitation

- Erreurs métier typées avec un code stable, traduites une seule fois par point d'entrée.
- Journaux JSON avec identifiant de corrélation ; liste de champs masqués.
- Vérifications de santé (`ta health`) : version de la base, intégrité du journal, signatures, âge du dernier import, état des cours.
- Sauvegarde PostgreSQL chiffrée, lancée ou programmée par l'utilisateur, et restauration testée à chaque modification du code : voir `OPERATIONS.md`.
- Arrêt d'urgence : un interrupteur bloque toute création et approbation de proposition.

## 14. Déploiement

Voir `DEPLOYMENT.md`. Docker Compose sur la machine de l'utilisateur, ports liés à `127.0.0.1`. Les clés d'accès fonctionnent sur `localhost` sans certificat. Un accès depuis le téléphone demanderait un nom de domaine et HTTPS : il est hors V1.
