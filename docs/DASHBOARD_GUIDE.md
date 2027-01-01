# Utiliser le tableau de bord

Cinq vues pour lire votre portefeuille, sur votre ordinateur seulement. Le tableau de bord **n'écrit rien** : pour approuver ou refuser, il vous renvoie vers la console.

## 1. Ouvrir

Sur Mac, double-cliquez sur `deploy/demarrer.command`. Ailleurs :

```sh
docker compose up -d --wait dashboard
```

Ouvrez <http://localhost:8766> et saisissez le code qui se trouve dans le fichier `deploy/secrets/dashboard_code`. Il est demandé à chaque ouverture ou rechargement de la page, et au bout d'une heure. Vous pouvez l'enregistrer dans votre gestionnaire de mots de passe. L'adresse `127.0.0.1` est refusée : utilisez `localhost`.

Pour arrêter : `docker compose stop dashboard`.

## 2. Les cinq vues

| Vue | Contenu |
|---|---|
| Générale | Valeur, liquidités, gain, performance, répartition, valeur jour par jour face à vos versements |
| Portefeuille | Actions, ETF et cryptomonnaies : coût, dernier cours, sa date, sa source et son état, plus ou moins-value |
| Analyses | Signaux et tendances, vos limites de risque, pires baisses passées, avis des agents, actualités |
| Propositions | Ordres en attente avec montants, justification, risques et contrôles ; historique des décisions |
| Performances | Globale, par actif, face à un repère, frais et taxes par année |

Après un import ou une mise à jour des cours, rechargez la page : rien n'est à réinstaller.

« Ajouter mes ordres simulés », sous « Portefeuille affiché », montre le portefeuille simulé.

## 3. Choisir un repère

Aucun repère n'est choisi à votre place. Tout instrument dont vous suivez le cours peut servir, par exemple un ETF Monde, même si vous ne le détenez pas :

```sh
docker compose run --rm prices instrument-add FUND IE00BK5BQT80 "FTSE All-World"
```

Confirmez ensuite sa cotation et lancez `prices-update` ([PRICES_GUIDE.md](PRICES_GUIDE.md)). Prenez de préférence un fonds **capitalisant** (souvent noté « Acc ») : les dividendes du repère ne sont pas comptés.

Le repère se choisit dans la vue Performances. Pour le garder d'une fois sur l'autre, écrivez-le dans un fichier `.env` à la racine, puis relancez la commande d'ouverture :

```
TA_BENCHMARK=IE00BK5BQT80
```

## 4. Lire les chiffres

- **Inconnu** : il manque un cours, un coût ou une réponse de votre part. Rien n'est estimé.
- **⚠ ancien** ou **incertain** : le cours date, ou ressemble mal à vos propres achats. L'encadré en haut de page le rappelle.
- **Gain et performance peuvent se contredire.** La performance neutralise le moment de vos versements ; le gain en euros, non.
- **Par actif** : latent, réalisé et revenus nets. Les frais et taxes y sont déjà comptés.
- **Frais** : ceux de l'export. L'écart entre prix d'achat et de vente et les frais internes des fonds n'y figurent pas.
- **Par stratégie** et **opportunités détectées** : vides tant que vous n'avez pas essayé de stratégie ([STRATEGIES_GUIDE.md](STRATEGIES_GUIDE.md)).

Les résultats passés ne garantissent rien pour l'avenir.
