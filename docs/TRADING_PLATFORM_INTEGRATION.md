# Intégration Trade Republic : étude de faisabilité

Date de vérification : 31/12/2026. Hypothèse : compte ouvert en France. À confirmer.

## 1. Conclusion

1. **Trade Republic ne propose aucune API publique pour lire un portefeuille-titres ou passer des ordres.**
2. Son interface officielle pour tiers (Open Banking, PSD2) est réservée aux prestataires certifiés et ne sert qu'au compte espèces dans l'usage constaté.
3. **Depuis avril 2026, l'application permet d'exporter toutes les transactions en CSV.** C'est la voie retenue : officielle, sans identifiant, couvrant actions, ETF, crypto et espèces.
4. Les bibliothèques et serveurs MCP communautaires, ainsi que Finatic, passent par l'API privée. Le contrat client français de décembre 2026 interdit ce type d'accès et prévoit la résiliation. **Ils sont écartés.**
5. L'ordre réel est passé par l'utilisateur dans l'application Trade Republic.

**Conséquence sur la demande initiale** : l'import CSV n'est plus une solution de secours, il devient la source principale. Le portefeuille n'est donc **pas en temps réel** : il est exact à la date du dernier export, puis valorisé avec des prix externes.

## 2. Capacités réelles par solution

✅ possible · ⚠️ possible avec réserve · ❌ non

| Solution | Portefeuille | Transactions | Liquidités | Prix | Préparation d'ordre | Exécution | Statut contractuel |
|---|---|---|---|---|---|---|---|
| Export CSV officiel | ⚠️ reconstruit | ✅ | ⚠️ reconstruites | ❌ (prix d'exécution seulement) | ❌ | ❌ | **Autorisé** |
| Documents PDF officiels | ⚠️ selon document | ⚠️ un par opération | ⚠️ relevé | ❌ | ❌ | ❌ | Autorisé |
| API Open Banking (PSD2) | ❌ dans l'usage constaté | ⚠️ espèces | ✅ | ❌ | ❌ | ❌ (virements seulement) | Autorisé via prestataire agréé |
| pytr et dérivés | ✅ | ✅ | ✅ | ✅ | ⚠️ | ⚠️ fonctions présentes | **Interdit** |
| MCP communautaires | ✅ | ⚠️ selon projet | ✅ | ✅ | ⚠️ | ⚠️ visusnet expose des ordres | **Interdit** |
| Finatic | ✅ | ✅ | ✅ | ❌ temps réel | ⚠️ alpha | ⚠️ alpha, actions et ETF | Non officiel, très risqué |
| Application Trade Republic, à la main | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | **Autorisé** |

Lire des données et exécuter des ordres sont deux capacités distinctes : aucune solution autorisée n'offre la seconde à un logiciel.

## 3. Ce que dit le contrat

Source : [contrat client France, version de décembre 2026, en anglais](https://assets.traderepublic.com/assets/files/CA_FR-en-fr.pdf).

- **III.1.3** : l'utilisation des services par des « access paths, programs and/or other interfaces not provided by Trade Republic outside the Application is prohibited ». En cas de violation, Trade Republic se réserve une résiliation extraordinaire.
- **XIX.3** : l'usage contraire à III.1.3 figure parmi les motifs de résiliation sans préavis.
- **Exception** : les prestataires tiers qui accèdent aux données par une interface dédiée fournie par Trade Republic.
- **II.4** : le client peut recourir à des prestataires de paiement et d'information sur les comptes.

Aucune clause trouvée ne vise nommément les robots ou le scraping, mais III.1.3 les couvre par sa généralité.

**Limites de cette lecture** : lecture non juridique, faite à partir du texte extrait du PDF ; les dernières annexes, dont celle sur les cryptomonnaies, n'ont pas pu être lues en entier. La version acceptée dans l'application de l'utilisateur fait foi.

## 4. Détail des solutions

### 4.1 Export CSV officiel (retenu)

- Disponible depuis la mi-avril 2026. Chemin décrit par des guides tiers : profil, relevés de compte, export des transactions, choix des dates, créer ([guide 1](https://smartkontoauszug.de/blog/trade-republic-csv-export), [guide 2](https://trade-checker.de/en/guides/trade-republic-csv-export)). Le libellé français exact reste à confirmer.
- Colonnes observées dans un projet tiers sous licence MIT :

```
datetime, date, account_type, category, type, asset_class, name, symbol, shares, price,
amount, fee, tax, currency, original_amount, original_currency, fx_rate, description,
transaction_id, counterparty_name, counterparty_iban, payment_reference, mcc_code
```

- Catégories observées : `TRADING` (BUY, SELL), `CASH` (dividendes, intérêts, virements, carte, frais), `DELIVERY` (livraisons, migrations de titres), `CORPORATE_ACTION` (divisions, échéances, scissions).
- Signes observés : ce qui sort est négatif, pour les titres comme pour l'argent. `amount`, `fee` et `tax` s'additionnent.
- `account_type` vaut `DEFAULT`, `JUNIOR` ou, d'après un guide tiers, `PEA`. Chaque compte est calculé séparément.
- Sur une ligne `CASH`, `shares` rappelle la quantité détenue et n'est pas un mouvement. Sur un `SPLIT`, c'est le nombre de titres **ajoutés**.
- Les titres portent leur ISIN dans `symbol` ; les cryptos portent un sigle, par exemple `ETH`.

**Pièges connus**

| Piège | Traitement prévu |
|---|---|
| Récompenses de staking sans type dédié, vues comme livraisons gratuites | Quantité comptée, coût « inconnu » jusqu'à la réponse de l'utilisateur |
| Dividende corrigé : ligne d'origine, contre-écriture négative, nouvelle ligne | Les trois sont comptées avec leur signe et s'annulent |
| Taux de change parfois absent | Laissé vide, jamais estimé ; les espèces sont toujours dans la devise du compte |
| Changement d'ISIN en deux lignes | Reliées si elles sont seules ce jour-là sur le compte ; sinon à qualifier |
| Fichier réenregistré par un tableur | Refus si le format diffère |
| Format modifiable sans préavis | Version de schéma, refus net des colonnes ou types inconnus |
| Données personnelles (IBAN, commerces) | Supprimées à l'import, sauf ce qui sert au solde |

**Contrôle d'exactitude** : l'export doit partir de l'ouverture du compte. Au premier import, l'utilisateur saisit (`ta control`) le solde et les quantités affichés dans l'application ; tout écart bloque la mise en service.

**Vérifié sur des exports publiés** : les six fichiers de test de Portfolio Performance (363 lignes, dont 339 dans une ancienne disposition des colonnes convertie pour l'essai) donnent les espèces et positions attendues par simple addition des colonnes. Ces fichiers sont sous licence EPL et ne sont pas copiés dans le dépôt.

**Non vérifié** : aucun export de l'utilisateur n'a encore été examiné. L'ancienne disposition des colonnes est refusée. C'est le premier point à lever.

### 4.2 Open Banking (option différée)

Le [guide officiel PSD2](https://assets.traderepublic.com/assets/files/TPP_API_Guide_v2.pdf) (version 2.5, décembre 2026) décrit l'information sur les comptes et l'initiation de virements. Chaque requête doit être signée avec un certificat eIDAS réservé aux prestataires habilités : **un particulier ne peut pas s'y connecter directement**. Le consentement dure 90 jours au plus.

Le guide ne dit pas si le compte-titres est exposé. Un service qui s'y connecte par finAPI, [BankingMCP](https://banking-mcp.com/en/banks/trade-republic), indique que titres, cours et ordres n'en font pas partie. Il coûte 7,90 € HT par mois. L'intérêt est faible : seules les espèces seraient automatisées.

### 4.3 API privée : pytr et serveurs MCP (écartés)

- pytr annonce lui-même utiliser une API privée. Il s'identifie comme l'interface web de Trade Republic et, pour l'une de ses connexions, doit obtenir un jeton anti-robot AWS WAF. C'est contraire à la consigne de ne jamais contourner l'authentification.
- Le fonctionnement peut cesser à tout moment, comme le README le signale.
- Risque de blocage : nous n'avons trouvé **aucun cas documenté** de compte fermé pour cette raison. Cette absence n'est pas une garantie, car le contrat autorise la résiliation.

### 4.4 Finatic (écarté en V1)

D'après [sa page Trade Republic](https://finatic.dev/integrations/trade_republic) :
- intégration **non officielle**, qui cite pytr parmi ses sources ;
- demande le numéro de téléphone et le PIN dans son portail, puis conserve la session ;
- passage d'ordres en **alpha**, « no live order run by Finatic yet », pour actions et ETF seulement ; **crypto en lecture seule** ;
- pas de flux en temps réel.

Confier une session de courtage à un tiers non agréé pour cet accès, par une voie que le contrat interdit, n'est pas compatible avec les priorités du projet.

### 4.5 Connecteur officiel pour Claude

Une [revue du 22/12/2026](https://portfolio-terminal.com/blog/connect-brokerage-portfolio-to-claude-chatgpt-mcp) n'a trouvé aucun connecteur MCP officiel de Trade Republic. À revérifier à chaque phase.

## 5. Particularités par type d'actif

| Actif | Lecture | Points d'attention |
|---|---|---|
| Actions | CSV, ISIN | Fractions, opérations sur titres, devise d'origine des dividendes |
| ETF | CSV, ISIN | Plans d'investissement et Saveback : achats non issus de propositions |
| Crypto | CSV, sigle | Une cinquantaine d'actifs transférables, staking possible ; un actif en staking peut être invendable pendant le blocage. [Communiqué du 14/11/2025](https://assets.traderepublic.com/assets/files/251114_TradeRepublic_Crypto_PressRelease_FR_FR_3.pdf) |

## 6. Interface `BrokerAdapter`

Les capacités sont séparées en petites interfaces. Un adaptateur n'expose que ce qu'il sait faire : la méthode n'existe pas s'il ne la prend pas en charge.

| Capacité | Interface |
|---|---|
| Lire les transactions | `ReadsTransactions` |
| Reconstruire positions et liquidités | Aucune : le domaine les calcule de la même façon pour toutes les sources |
| Lire les prix | `ReadsQuotes` (côté données de marché) |
| Préparer un ordre | Aucune : la fiche est produite par le module d'exécution |
| Simuler l'exécution | `SimulatesExecution` |
| Exécuter réellement | `ExecutesOrders` : **aucune implémentation** |

Chaque adaptateur publie aussi `capabilities()` avec, pour chaque capacité, l'origine (`OFFICIAL`, `MANUAL`, `SIMULATED`), la fraîcheur et les classes d'actifs.

| Adaptateur | Transactions | Positions | Espèces | Préparation | Simulation | Exécution réelle |
|---|---|---|---|---|---|---|
| `TradeRepublicReadAdapter` (lit l'export officiel) | ✅ officiel | calculées par le domaine | calculées par le domaine | ❌ | ❌ | ❌ |
| `CsvImportAdapter` (saisie de secours) | ✅ manuel | calculées par le domaine | calculées par le domaine | ❌ | ❌ | ❌ |
| `PaperTradingAdapter` | ajoutées au portefeuille simulé | calculées par le domaine | calculées par le domaine | ❌ | ✅ | ❌ |
| `TradeRepublicOrderAdapter` | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ interface documentée, non codée, non enregistrable |

La fiche d'ordre à recopier dans Trade Republic est produite par le module d'exécution, pas par un adaptateur : elle ne dépend d'aucune connexion.

## 7. Conditions pour rouvrir le sujet

Une exécution ou une lecture automatisée ne sera étudiée que si Trade Republic publie une interface officielle ou autorise le tiers par écrit. Il faudra alors une étude de sécurité et de conformité séparée et un accord explicite de l'utilisateur.

## 8. Autres sources

- Export CSV : [mobiFlip, 17/04/2026](https://www.mobiflip.de/trade-republic-bekommt-neue-export-funktion-und-outbank-zieht-sofort-nach/), [forum Portfolio Performance](https://forum.portfolio-performance.info/t/import-trade-republic-csv-transaktionsexport/39126), [Blockpit](https://intercom.help/blockpit/en/articles/15452549-how-to-import-data-via-trade-republic-csv-file), [Waltio](https://help.waltio.com/en/articles/13744220-trade-republic-file)
- Types et signes : tests et importateur de [Portfolio Performance](https://github.com/portfolio-performance/portfolio) (révision `74857b07`), [ticket 6114](https://github.com/portfolio-performance/portfolio/issues/6114)
- Format : [trade-republic-importer-addon](https://github.com/blastik/trade-republic-importer-addon)
- API privée : [pytr](https://github.com/pytr-org/pytr), [question sur les limites d'appels](https://github.com/pytr-org/pytr/issues/217)
