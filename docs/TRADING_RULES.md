# Règles de risque et propositions

**Aucun ordre n'est passé par l'outil.** Une proposition acceptée par les règles attend votre approbation, dans la console ([APPROVAL_GUIDE.md](APPROVAL_GUIDE.md)). Vous passez ensuite l'ordre vous-même dans Trade Republic.

## 1. Vos limites

Le projet ne suggère aucune valeur : c'est à vous de les choisir. Copiez `deploy/risk-profile.example.json`, remplacez chaque `null`, puis :

```sh
docker compose run --rm -T portfolio risk-set - < mes-limites.json
docker compose run --rm portfolio risk-show
```

Le profil est d'abord provisoire (`PLACEHOLDER`) et ne sert qu'à la simulation. Quand ces limites sont bien les vôtres, confirmez-les avec votre clé, page « Limites » de la console. Chaque enregistrement crée une version ; la dernière fait foi.

Les nombres s'écrivent entre guillemets, avec un point. Une part s'écrit `"0.25"` pour 25 %. Les durées sont en minutes, sans guillemets. **Une limite absente fait refuser toute proposition.**

| Paramètre | Sens | Règle |
|---|---|---|
| `max_operation_amount` | Montant maximum d'une opération, en euros | R-01 |
| `max_instrument_weight` | Part maximum d'un actif dans le portefeuille | R-02 |
| `max_class_weights` | Part maximum de chaque catégorie : actions, fonds (ETF compris), cryptos | R-03 |
| `max_concentration` | Part maximum des trois plus grandes lignes réunies | R-04 |
| `min_cash` | Espèces à garder après un achat, tous comptes réunis | R-05 |
| `max_drawdown` | Baisse du portefeuille depuis son plus haut qui suspend les achats | R-06 |
| `max_volatility` | Volatilité annuelle maximum d'un actif acheté | R-07 |
| `max_validity_minutes` | Durée maximum d'une proposition | R-08 |
| `max_price_deviation` | Écart maximum entre le prix limite et le dernier cours | R-11 |
| `max_portfolio_age_minutes` | Âge maximum du dernier import, hors simulation | R-10 |

Les huit premiers viennent du cahier des charges. Les deux derniers sont ajoutés, car ces contrôles ont besoin d'une limite.

## 2. Les règles

Toutes sont vérifiées à chaque fois, et le détail est conservé. Une seule règle en échec suffit à refuser. Une limite atteinte exactement est acceptée. Ce qui ne peut pas être vérifié est refusé.

- **R-00** : hors simulation, le profil doit être confirmé.
- **R-01** : montant maximum de l'opération, frais compris pour un achat.
- **R-02 à R-04** : parts calculées après l'achat, sur la valeur totale, espèces comprises. Les achats déjà en attente comptent comme passés.
- **R-05** : espèces restantes, achats en attente déduits. Le compte visé doit aussi pouvoir payer.
- **R-06** : baisse encore en cours, mesurée sur la période où tous les cours sont connus. Avec un an d'historique, un plus haut antérieur est ignoré.
- **R-07** : volatilité des trente dernières séances, ramenée à l'année.
- **R-08** : la proposition n'est pas périmée et ne dépasse pas la durée maximum.
- **R-09** : quantité vendue au plus égale à la quantité libre du compte visé, ventes en attente déduites.
- **R-10** : cours récent et portefeuille entièrement valorisé. Hors simulation, le portefeuille doit aussi être contrôlé, sans point ouvert, et importé récemment.
- **R-11** : prix limite proche du dernier cours.
- **R-12** : cotation confirmée, et classe prise en charge (actions, fonds, cryptos).
- **R-13** : aucune proposition de même sens en attente sur le même actif.

« En attente » comprend un ordre réel déclaré tant qu'il n'est ni retrouvé dans l'export ni clos. En simulation, les règles portent sur le portefeuille simulé ([EXECUTION_GUIDE.md](EXECUTION_GUIDE.md)).

R-02 à R-07 ne concernent que les achats : une vente ne doit pas être bloquée parce que le risque est déjà trop élevé.

**L'avis des agents n'entre dans aucune règle.** Il est affiché avec la proposition, et une unanimité favorable ne change rien au résultat.

## 3. Proposer

Modèle : `tests/fixtures/proposition.json`, avec des valeurs fictives.

```sh
docker compose run --rm -T decision propose - < proposition.json
docker compose run --rm portfolio proposals
docker compose run --rm portfolio proposal-show IDENTIFIANT
docker compose run --rm portfolio proposal-reject IDENTIFIANT --reason "trop cher"
```

- `mode` : `PAPER` pour la simulation, `REAL` pour un ordre que vous passerez vous-même.
- `max_amount` : pour un achat, la somme maximale à payer, frais compris. Pour une vente, la valeur de l'ordre au prix limite.
- Seuls les ordres à cours limité sont admis : c'est la seule façon de garantir un montant maximum.
- Au moins un risque doit être cité.

Le contenu d'une proposition ne change jamais. Pour la modifier, soumettez-en une nouvelle avec `supersedes_id` : l'ancienne est annulée, même si la nouvelle est refusée.

Pour un instrument que vous n'avez jamais détenu, faites-le d'abord connaître, puis suivez le [guide des prix](PRICES_GUIDE.md) :

```sh
docker compose run --rm prices instrument-add CRYPTO BTC Bitcoin
```

Claude propose autrement : il donne une part visée et le code calcule la quantité ([MCP_TOOLS.md](MCP_TOOLS.md) §3).

## 4. Ce que ces règles ne vérifient pas

- Si Trade Republic propose l'instrument, accepte cette quantité ou ce type d'ordre : vérifiez dans l'application.
- Si la quantité est entière : Trade Republic refuse les fractions de titre dans un ordre à cours limité. Seul le calcul à partir d'une part visée en tient compte.
- Si un titre est éligible au PEA.
- Les frais réels : `estimated_costs` est une estimation donnée par l'auteur de la proposition.
- Les corrélations entre actifs, et l'exposition par pays ou par secteur.

Ces règles limitent des risques, elles ne les suppriment pas. **Les résultats passés ne garantissent rien.**
