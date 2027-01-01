# Essayer des stratégies sur le passé

Vous écrivez des règles d'investissement, le système les rejoue sur les cours reçus, coûts compris. **Un bon résultat passé ne garantit rien.** Rien ici ne propose ni ne passe d'ordre.

Il faut des cours suivis : [PRICES_GUIDE.md](PRICES_GUIDE.md).

## 1. Préparer votre fichier

Copiez `deploy/strategies.example.json` et remplacez chaque `null`. Aucune valeur n'est proposée à votre place : elles changent tous les résultats. Les nombres à virgule s'écrivent entre guillemets, avec un point.

| Hypothèse | Sens |
|---|---|
| `capital` | Somme fictive de départ, en euros |
| `fee_per_order` | Frais fixes de chaque ordre, en euros |
| `spread` | Écart entre prix d'achat et prix de vente : `"0.002"` pour 0,2 % |
| `slippage` | Dérive défavorable du prix avant l'exécution, même écriture |
| `max_volume_share` | Part du volume d'une séance qu'un ordre peut prendre : `"0.01"` pour 1 % |
| `fractional` | `true` si vous pouvez acheter une fraction de titre, sinon `false` |
| `risk_free_rate` | Taux annuel d'un placement sans risque, pour les ratios de Sharpe et de Sortino |

Les frais réels de vos ordres sont dans la vue Performances du tableau de bord ; l'écart se lit dans l'application, entre les deux prix affichés.

## 2. Les sept familles

| `family` | Règle | `parameters` |
|---|---|---|
| `BUY_AND_HOLD` | Acheter une fois et garder | aucun |
| `REBALANCING` | Revenir aux parts de départ à dates fixes | `every_months` |
| `DCA` | Investir le capital en parts égales, à dates fixes | `instalments`, `every_months` |
| `MOVING_AVERAGES` | Détenir tant que la moyenne courte dépasse la longue | `short`, `long`, en séances |
| `RSI` | Acheter sous `low`, vendre au-dessus de `high` | `period`, `low`, `high` |
| `MOMENTUM` | Détenir les `top` plus fortes hausses, si elles sont positives | `lookback` en séances, `top`, `every_months` |
| `COMBINED` | Détenir quand au moins `min_votes` règles sont d'accord | `members` et `min_votes`, sans `parameters` |

- Les trois premières demandent `weights` : la part de chaque instrument, 1 au plus en tout. Le reste demeure en espèces.
- Les quatre autres demandent `instruments` : chacun reçoit la même part.
- Un réglage peut être une liste, comme `"short": [10, 20]` : l'entraînement choisit, 50 combinaisons au plus. Exceptions : `top` et les règles de `COMBINED`.
- Mettez toujours une stratégie `BUY_AND_HOLD` : si les autres ne font pas mieux, elles ne servent à rien.

Exemple de règles combinées :

```json
{
  "name": "Tendance ou creux",
  "family": "COMBINED",
  "instruments": ["IE00BK5BQT80"],
  "min_votes": 1,
  "members": [
    { "family": "MOVING_AVERAGES", "parameters": { "short": 20, "long": 50 } },
    { "family": "RSI", "parameters": { "period": 14, "low": 30, "high": 70 } }
  ]
}
```

Ces nombres montrent l'écriture ; ce ne sont pas des conseils.

## 3. Lancer l'essai

```sh
docker compose run --rm -T portfolio strategy-set - < mes-strategies.json
docker compose run --rm portfolio backtest
```

Un nouveau fichier remplace l'ancien, qui reste en base avec ses essais. Relancez `backtest` après `prices-update` pour tenir compte des nouveaux cours. Les résultats s'affichent aussi dans le tableau de bord, vues **Performances** et **Analyses**.

## 4. Lire le résultat

L'historique est coupé en trois périodes successives, selon `split` :

1. **Entraînement** : choisit le réglage, au meilleur ratio de Sharpe.
2. **Validation** : montre si ce choix tient.
3. **Essai final** : n'a servi à aucun choix. C'est le seul résultat à comparer.

Chaque période repart du même capital. Chacune demande au moins 30 séances, après celles dont la règle la plus lente a besoin. Un an d'historique gratuit ne suffit pas à une moyenne sur 200 séances, et reste court pour conclure quoi que ce soit.

- **Fragile** : la stratégie gagne à l'entraînement et perd ensuite. Signe de hasard ou de réglage trop ajusté.
- **Ventes gagnantes** et **facteur de profit** : calculés sur les ventes faites. « Sans objet » s'il n'y en a pas eu, ou aucune perdante pour le second.
- **Opportunité** : une de vos stratégies a changé d'avis depuis moins de cinq séances. C'est un constat, pas un conseil.
- **Nombre d'essais** : plus vous recommencez, plus un bon résultat peut venir du hasard.

## 5. Ce que l'essai ne compte pas

- **Impôts** et intérêts des espèces.
- **Biais du survivant** : vous choisissez des instruments qui existent encore ; ceux qui ont disparu manquent.
- **Ordres réels** : un ordre s'exécute à l'ouverture suivante, ou à la clôture si l'ouverture est inconnue, à un prix rendu défavorable par vos hypothèses. Trade Republic peut donner un autre prix.
- **Volume et dividendes inconnus**, pour des cours saisis à la main : leur nombre est affiché. Les dividendes d'EODHD sont déduits de ses cours ajustés, avant impôt.
- **Volume des cryptomonnaies** : son unité n'est pas documentée par EODHD sur les pages consultées ; leur limite de volume est donc indicative.
