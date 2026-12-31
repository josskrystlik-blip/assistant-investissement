# Guide de la simulation et du suivi des ordres

Ce guide commence après une approbation ([APPROVAL_GUIDE.md](APPROVAL_GUIDE.md)). **L'outil n'envoie aucun ordre** : il en simule, ou il vous donne une fiche à recopier, puis il vérifie dans votre export.

## 1. Ordre simulé (`PAPER`)

La simulation part dès que vous approuvez dans la console.

- Le dernier cours respecte le prix limite : l'ordre est simulé **au prix limite**, le pire prix permis, avec les frais estimés de la proposition.
- Le dernier cours ne le respecte pas : la proposition échoue. Refaites-en une si vous le souhaitez.
- Le cours est absent, ancien ou incertain : rien n'est simulé. Mettez les prix à jour, puis cliquez sur « Simuler maintenant ».

Le **portefeuille simulé** est votre portefeuille réel, plus les ordres simulés. Il se lit sur la page « Suivi ». Les propositions simulées suivantes en tiennent compte ; votre portefeuille réel ne change jamais.

| Besoin | Commande |
|---|---|
| Voir le portefeuille simulé | `docker compose run --rm portfolio paper-show --portfolio principal` |
| Repartir du portefeuille réel | `docker compose run --rm portfolio paper-reset --portfolio principal --reason "nouvel essai"` |

Une simulation réussie ne prédit rien : un ordre réel peut ne pas passer, passer en partie ou coûter plus de frais.

## 2. Ordre réel (`REAL`)

1. Importez un export récent, puis approuvez la proposition.
2. La fiche « À passer vous-même dans Trade Republic » apparaît. Elle disparaît dès que l'approbation expire, est annulée ou qu'un arrêt d'urgence est actif.
3. Recopiez-la dans l'application. **Si une valeur diffère, ne passez pas l'ordre.**
4. Revenez déclarer ce que l'application affiche : quantité, prix, frais, heure. Un écart avec l'ordre approuvé est signalé en rouge, jamais caché.

Vous pouvez déclarer un ordre même si l'approbation a expiré entre-temps. Tant qu'un ordre déclaré n'est pas retrouvé dans l'export, il compte dans vos limites de risque. **Un ordre passé mais non déclaré n'est pas compté avant l'import suivant.**

## 3. Vérifier avec l'export

Importez votre export suivant, puis ouvrez la page « Suivi ». La comparaison se fait à l'ouverture ; `reconcile` et `follow-up` font la même chose en ligne de commande.

| État | Sens | À faire |
|---|---|---|
| À passer | Approuvé, encore valable | Passer l'ordre ou annuler |
| Non passé | L'approbation a pris fin et rien n'a été trouvé | Rien, sauf si une transaction est proposée |
| Déclaré, à vérifier | Pas encore d'export plus récent | Importer |
| Introuvable | Un export plus récent ne le contient pas | Rapprocher à la main ou clore |
| Clos par vous | Déclaration erronée | Rien |
| Vérifié dans l'export | Retrouvé ; quantité, prix et frais viennent de l'export | Regarder les écarts éventuels |

Seul un cas sans doute possible est rapproché seul : même compte, même instrument, même sens, quantité exacte, date compatible, et une seule transaction possible pour un seul ordre. Sinon, par exemple pour un ordre passé en plusieurs fois, ouvrez la proposition et cochez les transactions.

Les achats et ventes sans proposition, comme vos plans d'investissement, sont listés à part depuis votre premier ordre réel approuvé.

**Avant l'ordre réel suivant**, refaites un contrôle des soldes ([IMPORT_GUIDE.md](IMPORT_GUIDE.md) §5) : tout nouveau mouvement périme le précédent et la règle R-10 refuse alors le mode réel.

## 4. Limites

- Le format de l'export réel reste à confirmer avec le vôtre.
- Un rapprochement est définitif : vérifiez avant de cocher.
- Les montants exacts des frais ne sont connus qu'après l'ordre. Plusieurs exécutions partielles peuvent payer plusieurs fois les frais et dépasser le montant maximum ; l'outil le signale après coup.
