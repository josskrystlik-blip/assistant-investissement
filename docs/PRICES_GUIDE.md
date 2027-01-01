# Suivre les cours et la performance

Il faut d'abord [importer son portefeuille](IMPORT_GUIDE.md).

## 1. Installer la clé EODHD

Créez un compte gratuit sur [eodhd.com](https://eodhd.com/register). **Ne partagez jamais la clé, y compris dans une conversation avec Claude.** Depuis le dossier du projet :

```sh
read -rs cle && printf '%s' "$cle" > deploy/secrets/eodhd_token; unset cle
```

La commande attend que vous colliez la clé, sans l'afficher ni la garder dans l'historique du terminal.

EODHD reçoit les symboles que vous suivez, jamais vos quantités ni vos montants. L'offre gratuite se limite à **20 appels par jour** et à **un an d'historique**.

## 2. Choisir une cotation par instrument

`docker compose run --rm portfolio value --portfolio principal` affiche l'ISIN ou le sigle de chaque position. Pour chacune :

```sh
docker compose run --rm prices listing-search IE00BK5BQT80
docker compose run --rm portfolio listing-confirm IE00BK5BQT80 VWCE.XETRA
```

La recherche affiche le symbole, la devise et le nom. Vérifiez le nom, puis confirmez une ligne en **EUR**. Une recherche coûte un appel. Un nouveau choix remplace le précédent, sans mélanger leurs cours.

## 3. Mettre les cours à jour

```sh
docker compose run --rm prices prices-update
```

Comptez deux appels par instrument, plus un pour la recherche la première fois : environ six instruments le premier jour, puis dix par jour avec l'offre gratuite. Rechargez ensuite le [tableau de bord](http://localhost:8766). Les actualités utilisent le même quota ([AGENTS_GUIDE.md](AGENTS_GUIDE.md)). Au-delà, relancez le lendemain : les moins à jour passent en premier. Seules les séances terminées sont enregistrées.

## 4. Consulter

```sh
docker compose run --rm portfolio value --portfolio principal
docker compose run --rm portfolio performance --portfolio principal --start 2026-01-01
docker compose run --rm portfolio indicators IE00BK5BQT80
```

| État | Signification |
|---|---|
| `FRESH` | Clôture récente : 5 jours au plus, 2 pour une crypto |
| `STALE` | Clôture plus ancienne : relancer `prices-update` |
| `MISSING` | Aucun cours : la position manque au total, et c'est écrit |
| `UNCERTAIN` | Cours suspect : vérifier la cotation choisie |

La performance est donnée deux fois : `TOTAL` compte vos espèces, `INVESTED` seulement vos titres. « Pondérée par le temps » se compare à un indice. « Pondérée par les flux » tient compte du moment de vos versements et demande au moins un an.

Elle affiche « non calculable » s'il manque un cours ou une réponse à un point à qualifier. Sans `--start`, elle part du premier jour où tous les cours sont connus.

Les cours viennent d'une bourse, pas de Trade Republic : un écart avec l'application est normal. **Les résultats passés ne garantissent rien.**

## 5. Suivre un instrument à la main

Si aucune cotation en euros n'existe, ou pour compléter plus d'un an d'historique :

```sh
docker compose run --rm portfolio listing-confirm ETH --manual
docker compose run --rm -T prices prices-import - < cours.csv
```

```
symbol,day,close,currency,split
ETH,2026-03-30,2500,EUR,
ETH,2026-03-31,2510.5,EUR,
```

`split` vaut 10 le jour d'une division par dix, et reste vide sinon. Un instrument suit une seule source : passé en manuel, il n'utilise plus les cours d'EODHD, qui restent en base.
