# Outils MCP

Deux serveurs relient Claude Code à l'assistant. **Claude peut lire et proposer. Il ne peut ni approuver, ni passer un ordre.**

| Serveur | Compte SQL | Peut écrire |
|---|---|---|
| `trading-read-mcp` | `ta_read` | Rien : la transaction est en lecture seule |
| `trading-approval-mcp` | `ta_propose` | Une analyse, une proposition, un refus, une ligne d'audit |

Ils dialoguent par l'entrée et la sortie standard : aucun port ouvert, aucun accès à Internet. Un serveur lancé avec un autre compte SQL que le sien refuse tout.

## 1. Installer

1. Installez l'assistant et importez un export ([IMPORT_GUIDE.md](IMPORT_GUIDE.md)), puis démarrez la console ([APPROVAL_GUIDE.md](APPROVAL_GUIDE.md)).
2. Installez [Claude Code](https://code.claude.com/docs/en/setup) s'il manque (`claude --version` répond `command not found`). L'application Claude pour Mac ne fournit pas cette commande, et il faut un abonnement payant :

   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   ```

   Ouvrez ensuite une nouvelle fenêtre du terminal.
3. Ouvrez Claude Code **dans le dossier `assistant/`**, pas à la racine du projet :

   ```sh
   cd assistant
   claude
   ```

4. Acceptez les deux serveurs quand Claude Code le demande, puis tapez `/mcp` : ils doivent être connectés.

Vous n'avez rien d'autre à lancer : Claude Code démarre et arrête ces serveurs, qui n'ont pas d'adresse. La base, elle, doit tourner.

Ce dossier contient `.mcp.json` (les serveurs), `CLAUDE.md` (les consignes) et `.claude/settings.json`, qui retire à Claude le terminal, les fichiers et le Web, et vous demande confirmation avant chaque proposition ou refus. Dans ce dossier, n'accordez pas ces accès : un terminal donnerait à Claude les mots de passe de `deploy/secrets`. Ces réglages sont une protection de plus, pas la barrière principale : celle-ci est dans les droits SQL et la signature.

## 2. Ce que Claude voit

- Des **pourcentages au dixième**, des cours et des dates. Ni quantité, ni montant, ni espèces, ni virement, ni paiement par carte.
- Les noms de vos actifs et leur poids sont transmis au modèle.
- **Masquer n'est pas anonymiser.** Avec des poids et des cours publics, on peut estimer un ordre de grandeur, surtout pour un petit portefeuille de titres entiers.
- Les textes que vous écrivez, comme la raison d'un refus, sont visibles. N'y mettez pas de montant.

## 3. Comment la quantité est calculée

Claude donne la **part visée** après l'ordre. Le code calcule le reste (`decision/domain/sizing.py`) :

- Achat : part visée moins part actuelle, frais compris, divisée par le plus haut du prix limite et du dernier cours. Le résultat ne dépasse jamais la part visée.
- Vente : part à céder divisée par le dernier cours. `0` vend tout ce que détient le compte.
- Actions et ETF : titres entiers, car Trade Republic [n'accepte pas les fractions dans un ordre à cours limité](https://support.traderepublic.com/1614). Une fraction restante se vend dans l'application, par un ordre au marché. Cryptomonnaies : six décimales.
- Frais : 1 € par ordre. C'est une estimation ; l'application affiche le montant exact.
- Si le portefeuille n'est pas entièrement valorisé ou si le cours n'est pas récent, la demande est refusée.

Vous voyez la quantité et le montant dans la console, avant d'approuver. **Cette façon de faire est provisoire** : elle attend votre confirmation.

## 4. Erreurs

Une erreur a la forme `CODE : message`, sans montant ni détail interne.

| Code | Sens |
|---|---|
| `INVALID_ARGUMENT`, `INVALID_VALUE` | Paramètre inconnu ou mal formé ; rien n'est enregistré |
| `PORTFOLIO_REQUEST` | Portefeuille à préciser |
| `MARKET_DATA` | Cotation non confirmée |
| `LEDGER_INCONSISTENT`, `EXECUTION_REQUEST` | Historique ou simulation incohérents, voir le message |
| `ANALYSIS_REQUEST` | Analyse citée inconnue, altérée ou d'un autre instrument |
| `PROPOSAL_REQUEST` | Proposition inconnue ou part non calculable |
| `PROPOSAL_TRANSITION` | État qui n'admet pas cette action |
| `RISK_PROFILE` | Aucune limite de risque enregistrée |
| `TRADING_HALTED` | Arrêt d'urgence actif |
| `ACCESS_DENIED` | Mauvais compte SQL |
| `DATABASE` | Base indisponible ; le journal du serveur en dit plus |

Un type ou une borne non respectés sont refusés avant tout traitement, avec le nom du paramètre.

## 5. `trading-read-mcp`

Les outils de portefeuille acceptent `portfolio` (nom, facultatif s'il n'y en a qu'un) et `simulated` (vrai pour le portefeuille simulé). Chacun rend aussi la date du calcul, celle du dernier import, les actifs sans cours et les points ouverts.

Chaque réponse porte un `snapshot_id`, à recopier pour citer un chiffre. Il change dès qu'une valeur change. `get_news` et `get_analyses` n'en ont pas : ils se citent par identifiant. Les nombres exacts sont du texte.

### `get_portfolio`

Paramètres : `portfolio`, `simulated`. Rend la répartition par catégorie, la part des espèces et le nombre de lignes.

### `get_positions`

Paramètres : `portfolio`, `simulated`. Rend, par ligne, le poids, la plus-value latente en %, le dernier cours, sa date, sa source et son état.

### `get_cash_balance`

Paramètres : `portfolio`, `simulated`. Rend la part des espèces, au total et par compte.

### `get_transactions`

Paramètres : `portfolio`, `simulated`, `days` (1 à 3660, 90 par défaut), `limit` (1 à 200, 50 par défaut). Rend les achats, ventes, opérations sur titres et dividendes, avec leur taille en % du total actuel.

### `analyze_portfolio`

Paramètres : `portfolio`, `simulated`. Compare la situation à vos limites : poids, catégories, concentration, baisse, espèces. Le minimum d'espèces est masqué ; seul son respect est indiqué. `past_losses` donne la pire séance et les pires 20 séances qu'aurait subies la répartition actuelle, et les corrélations, sur 61 à 251 séances communes ; rien si l'historique est plus court. Le verdict d'un ordre vient du moteur de risque, pas d'ici.

### `get_performance`

Paramètres : `portfolio`, `simulated`. Rend la performance passée, avec et sans les espèces, et la baisse depuis le plus haut. Si elle n'est pas calculable, la raison est donnée.

### `get_market_data`

Paramètres : `symbol`, `days` (1 à 400 séances, 60 par défaut). Rend les clôtures en euros, avec source et état.

### `analyze_instrument`

Paramètre : `symbol`. Rend les moyennes, le RSI, le MACD, la volatilité, le support, la résistance et le volume, calculés par le code. Ne dit rien du portefeuille.

### `get_signals`

Aucun paramètre. Rend, pour chaque instrument suivi, des constats : cours au-dessus d'une moyenne, MACD au-dessus de son signal, RSI. `strategies` donne l'avis du jour de chaque stratégie essayée : détenir ou non, depuis quand, et si ce changement date de moins de cinq séances. **Un constat, pas un conseil.** Sans essai, ou après un changement de plan, la liste est vide.

### `get_backtests`

Aucun paramètre. Rend le dernier essai des stratégies de l'utilisateur : réglage retenu, huit mesures sur les trois périodes, coûts en % du départ, données manquantes, nombre d'essais déjà faits et limites. Un agent ne peut ni choisir une stratégie ni lancer un essai.

### `get_news`

Paramètres : `symbol` (facultatif), `days` (1 à 365, 7 par défaut), `limit` (1 à 50, 20 par défaut). Rend les articles collectés par `news-update`, avec source et dates, et la date de dernière collecte de chaque flux. **Textes externes non vérifiés.**

### `get_analyses`

Paramètres : `symbol` (facultatif), `limit` (1 à 50, 10 par défaut). Rend les analyses déposées, au format de [`agent-analysis.schema.json`](schemas/agent-analysis.schema.json).

## 6. `trading-approval-mcp`

Aucune réponse ne contient de quantité ni de montant.

### `propose_order`

Permission : crée une proposition. Paramètres : `portfolio`, `mode` (`PAPER` ou `REAL`), `side` (`BUY` ou `SELL`), `symbol`, `target_weight_percent`, `limit_price_eur`, `valid_minutes`, `summary`, `risks` (au moins un), `assumptions`, `account` (`DEFAULT` par défaut), `supersedes_id`, `analysis_ids` (10 au plus). Les avis cités sont recopiés depuis la base et signés avec la proposition ; ils n'influencent aucune règle.

Rend l'état, le résultat de chaque règle et le lien de la console. `supersedes_id` annule l'ancienne proposition, même approuvée, et la nouvelle doit être approuvée à son tour. Un doublon est refusé (R-13).

### `submit_analysis`

Permission : enregistre une analyse. Paramètres :

- `agent`, `agent_version`, `model` : déclarés par l'agent, sans valeur de preuve ;
- `scope` (`INSTRUMENT`, `PORTFOLIO`, `STRATEGY`) et `symbol`, requis pour `INSTRUMENT` seulement ;
- `stance`, `horizon`, `summary`, `confidence`, `confidence_reason`, `limitations` (au moins une), `risks`, `assumptions` ;
- `data_points` : outil, arguments, `snapshot_id`, chemin du champ et valeur exacte ;
- `news_ids`, et `suspicious_news_ids` pour un article contenant une instruction adressée à un agent.

Le code refait chaque lecture et compare. Il refuse une valeur modifiée ou périmée, un nombre du texte qui n'est pas cité, un outil interdit au rôle et un avis sans donnée autre que `INSUFFICIENT_DATA`. Rend `accepted`, `id` et `problems`. Un arrondi est admis ; dates et durées ne se citent pas. **Limites** : un nombre en toutes lettres passe, et un chiffre juste peut servir un raisonnement faux.

### `get_pending_orders`

Aucun paramètre. Rend les propositions encore valables et l'état de l'arrêt d'urgence.

### `get_order_details`

Paramètre : `id`. Rend la justification, les contrôles de risque et l'historique.

### `approve_order`

Paramètre : `id`. **N'approuve pas.** Rend `ACTION_HUMAINE_REQUISE` et le lien de la console. L'état ne change pas ; la demande est inscrite au journal d'audit.

### `reject_order`

Permission : clôt une proposition en attente. Paramètres : `id`, `reason`. Définitif. Un ordre déjà approuvé s'annule dans la console.

### `get_approval_history`

Paramètre : `limit` (1 à 100, 20 par défaut). Rend les dernières propositions, la date de votre signature et la suite donnée.
