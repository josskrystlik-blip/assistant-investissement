# Importer son portefeuille

Aucune connexion à Trade Republic : vous exportez un fichier, l'outil le lit sur votre ordinateur.

**Ne partagez jamais ce fichier, y compris dans une conversation avec Claude** : il contient votre IBAN, vos contreparties et vos achats par carte. L'outil les écarte à la lecture. Il garde la date, le type et le montant de chaque mouvement.

## 1. Exporter

Dans l'application : profil, relevés de compte, export des transactions. Choisissez une période qui part de **l'ouverture du compte**. N'ouvrez pas le fichier dans un tableur : il pourrait le modifier, et l'import le refuserait.

## Le plus simple, sur Mac

Double-cliquez sur `deploy/importer.command`. Une fenêtre vous demande le fichier exporté, puis l'outil l'importe et vous pose les questions des étapes 4 et 5, une par une. Recopiez ce qu'affiche l'application, à la française si vous voulez (`1 234,56`). Entrée remet une question à plus tard.

Les valeurs calculées ne sont pas montrées avant votre réponse : c'est votre lecture qui fait le contrôle. Si vous fermez la fenêtre en route, l'import reste fait et aucune réponse n'est gardée : relancez le fichier.

La première fois, macOS peut demander si Terminal a le droit d'ouvrir le dossier où se trouve l'export : acceptez.

Ailleurs que sur Mac, l'étape 2 importe, puis cette commande pose les mêmes questions :

```sh
docker compose run --rm portfolio review --portfolio principal
```

Les étapes 2 à 5 ci-dessous sont les commandes séparées.

## 2. Importer

La base doit être démarrée et à jour ([DEPLOYMENT.md](DEPLOYMENT.md)).

```sh
docker compose run --rm -T import - --portfolio principal --create < export.csv
```

`--create` ne sert que la première fois. Ensuite, réexportez depuis l'ouverture et relancez sans `--create` (ou toujours avec `--create-if-missing`) : seules les nouvelles transactions sont ajoutées. Le fichier est importé en entier ou pas du tout.

## 3. Consulter

```sh
docker compose run --rm portfolio show --portfolio principal
```

L'état final est `contrôlé` ou une liste de blocages :

| Blocage | Que faire |
|---|---|
| `NO_MOVEMENT` | Importer un fichier |
| `OPEN_ISSUES` | Répondre aux points à qualifier (étape 4) |
| `CONTROL_MISSING` | Contrôler chaque compte (étape 5) |
| `CONTROL_MISMATCH` | Chercher l'écart : fichier incomplet, ou mouvement mal interprété |
| `CONTROL_OUTDATED` | Des mouvements suivent le dernier contrôle : en refaire un |

## 4. Répondre aux points à qualifier

- `COST_UNKNOWN` : des titres sont entrés sans achat (staking, cadeau, transfert, scission). Donnez leur coût total en euros, 0 compris. **Vérifiez : la réponse est définitive.**
- `UNCONFIRMED_EFFECT` : le type de mouvement n'est pas connu. Vérifiez son effet dans l'application, puis confirmez sans coût.

```sh
docker compose run --rm portfolio qualify REFERENCE --cost 0 --note "staking" --portfolio principal
```

## 5. Contrôler

Recopiez ce qu'affiche l'application : espèces disponibles et quantité de **chaque** position du compte.

```sh
docker compose run --rm portfolio control --portfolio principal --account DEFAULT \
  --cash 538.31 --position IE00BK5BQT80=2 --position ETH=0.0401
```

La comparaison est exacte, sans tolérance. Un ordre en attente peut réduire les espèces disponibles affichées et créer un écart.

## 6. Format de secours

À utiliser si l'export officiel est indisponible ou change. Il demande un portefeuille distinct : les deux formats ne se mélangent pas, pour ne pas compter deux fois une opération.

```sh
docker compose run --rm -T import - --format manual --portfolio manuel --create < saisie.csv
```

CSV en UTF-8, virgule entre les colonnes, point décimal :

```
transaction_id,datetime,account,operation,asset_class,symbol,name,shares,price,amount,fee,tax,currency,cost
m-1,2026-01-05T09:00:00Z,DEFAULT,DEPOSIT,,,,,,1000,,,EUR,
m-2,2026-01-06T09:00:00Z,DEFAULT,BUY,FUND,IE00BK5BQT80,FTSE All-World,2,100,-200,-1,,EUR,
```

- `transaction_id` : un identifiant de votre choix, unique et stable.
- `operation` : BUY, SELL, DEPOSIT, WITHDRAWAL, DIVIDEND, INTEREST, FEE, TAX, DELIVERY_IN, DELIVERY_OUT, SPLIT.
- `asset_class` : STOCK, FUND (ETF compris), CRYPTO, BOND, DERIVATIVE, PRIVATE_FUND.
- **Signes** : ce qui sort est négatif. Un achat a un montant négatif, une vente une quantité négative, des frais sont négatifs.
- `SPLIT` : nombre de titres ajoutés. `cost` : coût total, seulement pour DELIVERY_IN.
