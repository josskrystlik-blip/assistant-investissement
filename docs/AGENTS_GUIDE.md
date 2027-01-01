# Utiliser les agents et les actualités

Il faut d'abord installer l'accès de Claude Code ([MCP_TOOLS.md](MCP_TOOLS.md) §1) et suivre au moins un cours ([PRICES_GUIDE.md](PRICES_GUIDE.md)).

## 1. Avant la première question

Chargez les cours avec `prices-update`. Sans eux, les poids de vos actifs sont inconnus et presque toutes les réponses restent vides.

## 2. Collecter les actualités

```sh
docker compose run --rm prices news-update
docker compose run --rm portfolio news --symbol IE00BK5BQT80
```

La commande lit les communiqués de la Banque centrale européenne et de la Réserve fédérale, puis EODHD pour deux instruments : les moins récemment lus d'abord. Pour en choisir un : `news-update ETH`. Pour changer le nombre : `--max 1`.

**Attention au quota.** Une demande d'actualités coûte 5 à 10 appels EODHD sur les 20 gratuits par jour, partagés avec les cours. Lancez `prices-update` d'abord.

EODHD reçoit le symbole demandé, rien d'autre sur vous. Les articles restent sur votre ordinateur, pour votre usage personnel.

## 3. Demander une analyse

```sh
cd assistant
claude
```

Posez ensuite votre question, par exemple :

- « Étudie Ethereum : cours et actualités. »
- « Quels sont les risques de mon portefeuille ? »
- « Prépare un achat simulé d'Ethereum pour arriver à 10 % du portefeuille, valable une heure. »

| Agent | Rôle |
|---|---|
| `market-analyst` | Tendance, RSI, MACD, volatilité, volumes |
| `news-analyst` | Événements datés, sources, risques |
| `portfolio-analyst` | Répartition, concentration, performance |
| `risk-manager` | Limites proches, corrélations, pertes passées |
| `strategy-analyst` | Compare vos stratégies essayées et juge leur solidité |
| `execution-analyst` | Prépare une proposition, sans pouvoir l'approuver |

Une analyse complète fait travailler plusieurs agents et consomme donc davantage de votre abonnement Claude.

## 4. Relire une analyse

Sur la page d'une proposition, « Voir l'analyse » montre les données citées, leur date, les sources, les limites et les risques. Toutes les analyses :

```sh
docker compose run --rm portfolio analyses
```

Les chiffres ont été comparés à vos données. **Le raisonnement n'est pas vérifié** : c'est l'avis d'une intelligence artificielle, pas un conseil. Une source marquée comme suspecte contenait une phrase écrite pour manipuler l'agent.

## 5. Ce qui manque

- Exposition par secteur et par pays, comptes des entreprises, calendrier des résultats et des annonces économiques : non fournis par l'offre gratuite. Les résultats n'apparaissent que si un article en parle.
- Beaucoup d'ETF n'ont pas d'actualité propre.
