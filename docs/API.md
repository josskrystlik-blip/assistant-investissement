# Interfaces du système

Trois interfaces, toutes locales : la console web, la ligne de commande et les deux serveurs MCP ([MCP_TOOLS.md](MCP_TOOLS.md)). Le tableau de bord est une page, sans interface pour un programme.

**Aucune ne passe un ordre réel.** L'approbation n'existe que dans la console, avec votre clé d'accès.

## 1. Console : règles communes

Adresse : `http://localhost:8765`. Cette interface sert à ses propres pages ; elle n'est pas prévue pour un autre programme et peut changer.

- L'en-tête `Host` doit être exactement `localhost:8765`. Toute écriture exige aussi `Origin: http://localhost:8765` et `Content-Type: application/json`, 64 Kio au plus.
- Les écritures sont des `POST` ; un champ inconnu est refusé.
- La session tient dans un cookie `HttpOnly`, `SameSite=Strict`. Elle se ferme après 15 minutes sans activité et au plus tard après une heure.
- Une erreur répond `{"error": "phrase"}`, sans détail interne.

| Code | Sens |
|---|---|
| 303 | Page demandée sans session : renvoi vers la connexion |
| 401 | Action demandée sans session |
| 403 | Hôte, origine, format ou taille refusés |
| 404 | Page ou action inconnue |
| 409 | Refus du système : expiration, règle de risque, signature, état, arrêt d'urgence |
| 422 | Demande mal formée |
| 500 | La base a refusé ; rien n'est enregistré |

## 2. Console : pages

| Page | Session | Contenu |
|---|---|---|
| `GET /login` | Non | Connexion |
| `GET /enroll` | Non | Enregistrement d'une clé, avec un code d'invitation |
| `GET /` | Oui | Propositions, clés, arrêt d'urgence |
| `GET /proposals/{proposal_id}` | Oui | Proposition, règles recalculées, fiche d'ordre |
| `GET /analyses/{analysis_id}` | Oui | Analyse d'un agent et ses sources |
| `GET /follow-up` | Oui | Suivi des ordres et portefeuille simulé |
| `GET /profile` | Oui | Limites de risque |

## 3. Console : actions

Une signature se fait en deux temps : `start` rend `challenge` et `options`, puis l'appareil signe et renvoie `challenge` et `response`. Un défi sert une fois et expire.

| Action | Session | Corps | Effet |
|---|---|---|---|
| `POST /api/login/start` | Non | `{}` | Défi de connexion |
| `POST /api/login` | Non | `challenge`, `response` | Ouvre la session |
| `POST /api/logout` | Oui | `{}` | Ferme la session |
| `POST /api/keys/authorise/start` | Code | `code` | Défi pour une clé existante, ou `{}` s'il n'y en a pas |
| `POST /api/keys/authorise` | Code | `challenge`, `response` | Autorise l'ajout d'une clé |
| `POST /api/keys/start` | Code | `code` | Options de création |
| `POST /api/keys` | Code | `code`, `challenge`, `response`, `label` | Enregistre la clé |
| `POST /api/signatures/start` | Oui | `purpose`, `target`, `seen` | Défi lié à l'objet exact affiché |
| `POST /api/signatures/{purpose}` | Oui | `challenge`, `response` | `APPROVE`, `CONFIRM_PROFILE` ou `RESUME`, signé |
| `POST /api/executions/simulate` | Oui | `id` | Simule un ordre déjà approuvé |
| `POST /api/executions/declare` | Oui | `id`, `quantity`, `price`, `costs`, `executed_at` | Note un ordre que vous avez passé |
| `POST /api/executions/link` | Oui | `id`, `references` | Rapproche à la main |
| `POST /api/executions/close` | Oui | `id`, `reason` | Clôt une déclaration erronée |
| `POST /api/proposals/reject` | Oui | `id`, `reason` | Refuse |
| `POST /api/proposals/cancel` | Oui | `id`, `reason` | Annule |
| `POST /api/halt` | Oui | `reason` | Arrêt d'urgence |

`seen` est l'empreinte de ce que la page a montré : si l'objet a changé depuis, la signature est refusée.

## 4. Ligne de commande

Chaque commande s'écrit `docker compose run --rm SERVICE COMMANDE`. Le service fixe le compte SQL, donc les droits. `--help` détaille les options. Ajoutez `-T` après `--rm` pour lire un fichier sur l'entrée standard avec `-`.

Codes de retour : 0 réussi ; 1 refusé ou en panne ; 2 commande mal écrite ; 3 terminé, mais une réponse est à lire (écart, échec de simulation, règle en échec, point à regarder).

| Service | Commande | Effet |
|---|---|---|
| `import` | `import` (implicite) | Importer l'export |
| `portfolio` | `show` | Positions, espèces et points ouverts |
| `portfolio` | `qualify` | Répondre à un point à qualifier |
| `portfolio` | `control` | Comparer aux valeurs de l'application |
| `portfolio` | `review` | Qualifier et contrôler, question par question |
| `portfolio` | `value`, `performance`, `indicators` | Valoriser, mesurer, indicateurs techniques |
| `portfolio` | `listing-confirm` | Choisir la cotation à suivre |
| `prices` | `listing-search`, `prices-update`, `prices-import` | Chercher une cotation, compléter ou saisir des cours |
| `prices` | `instrument-add` | Faire connaître un instrument non détenu |
| `prices` | `news-update` | Collecter les actualités |
| `portfolio` | `news`, `analyses` | Lire actualités et analyses |
| `portfolio` | `risk-set`, `risk-show` | Enregistrer et lire ses limites |
| `decision` | `propose` | Soumettre une proposition aux règles |
| `portfolio` | `proposals`, `proposal-show` | Lire les propositions |
| `portfolio` | `proposal-reject`, `proposal-cancel`, `proposals-expire` | Refuser, annuler, clore les périmées |
| `portfolio` | `simulate` | Simuler de nouveau un ordre approuvé |
| `portfolio` | `reconcile`, `follow-up` | Rapprocher avec l'export, suivre |
| `portfolio` | `paper-show`, `paper-reset` | Portefeuille simulé |
| `portfolio` | `strategy-set`, `strategy-show`, `backtest` | Stratégies et essais sur le passé |
| `keys` | `passkey-invite`, `passkeys`, `passkey-revoke` | Clés d'accès |
| `portfolio` | `signatures-verify` | Revérifier toutes les signatures |
| `portfolio` ou `decision` | `halt` | Arrêt d'urgence |
| `portfolio` | `health` | Contrôle général |
| `audit-verify` | `audit-verify` (implicite) | Vérifier le journal, avec `--anchor` si vous avez un repère |

Aucune commande n'approuve : c'est voulu.

## 5. Scripts

`deploy/create-secrets.sh`, `deploy/backup.sh`, `deploy/restore.sh` et, sur Mac, `deploy/demarrer.command`, `deploy/importer.command` et `deploy/mettre-a-jour.command` : voir [DEPLOYMENT.md](DEPLOYMENT.md) et [OPERATIONS.md](OPERATIONS.md).
