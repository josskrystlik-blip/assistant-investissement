# Assistant d'investissement

Assistant personnel pour suivre un portefeuille Trade Republic : actions, ETF et cryptomonnaies. **Les agents proposent, des règles fixes filtrent, vous approuvez et vous passez vous-même l'ordre.** Aucun composant ne peut se connecter à Trade Republic.

Tout tourne sur votre ordinateur. [Page de présentation](https://josskrystlik-blip.github.io/assistant-investissement/)

**Version 1.0.0rc1, candidate.** Le système est complet et ses tests passent. Il reste à l'essayer avec des données, des agents et un ordre réels : voir [ce qui n'est pas prouvé](docs/TEST_STRATEGY.md).

## Installer

Il faut Git et Docker. Le [guide d'installation](docs/DEPLOYMENT.md) donne chaque commande, y compris pour un Mac sous macOS 13.

## Les adresses

Elles ne répondent que sur votre ordinateur, quand l'assistant est démarré. Écrivez `localhost` : `127.0.0.1` est refusé.

| Adresse | À quoi elle sert | Pour entrer |
|---|---|---|
| <http://localhost:8766> | **Tableau de bord**, en lecture seule : valeur, positions, analyses, propositions, performances | Code de `deploy/secrets/dashboard_code` |
| <http://localhost:8765> | **Console** : propositions à approuver, clés d'accès, arrêt d'urgence | Clé d'accès |
| <http://localhost:8765/follow-up> | Suivi des ordres et portefeuille simulé | Clé d'accès |
| <http://localhost:8765/profile> | Vos limites de risque | Clé d'accès |
| <http://localhost:8765/login> | Connexion à la console | Clé d'accès |
| <http://localhost:8765/enroll> | Enregistrer un appareil | Code d'invitation |

Les serveurs MCP n'ont pas d'adresse : Claude Code les lance lui-même.

## Au quotidien

Sur Mac, trois fichiers du dossier `deploy` s'ouvrent par un double-clic.

| Je veux | Sur Mac | Ailleurs, ou en détail |
|---|---|---|
| Démarrer l'assistant | `demarrer.command` | `docker compose up -d --wait db console dashboard` |
| Importer mon export et vérifier mes soldes | `importer.command` | [Importer](docs/IMPORT_GUIDE.md) |
| Mettre à jour le programme | `mettre-a-jour.command` | [Mettre à jour](docs/DEPLOYMENT.md) |
| Charger les derniers cours | `docker compose run --rm prices prices-update` | [Suivre les cours](docs/PRICES_GUIDE.md) |
| Interroger Claude | `cd assistant`, puis `claude` | [Relier Claude Code](docs/MCP_TOOLS.md) |
| Sauvegarder | `./deploy/backup.sh DOSSIER` | [Exploiter](docs/OPERATIONS.md) |
| Vérifier que tout va bien | `docker compose run --rm portfolio health` | [Dépanner](docs/OPERATIONS.md) |
| Tout bloquer | `docker compose run --rm portfolio halt --reason "doute"` | [Arrêt d'urgence](docs/APPROVAL_GUIDE.md) |

Un nouvel export ou de nouveaux cours ne demandent jamais de réinstaller : rechargez la page du tableau de bord. Les commandes se lancent depuis le dossier du projet.

## Ce que fait l'assistant

- **Lire** : il reconstruit positions, prix de revient et espèces depuis l'export officiel, puis les compare à ce que vous lisez dans l'application.
- **Mesurer** : cours quotidiens, répartition, performance, frais et indicateurs.
- **Étudier** : six agents pour Claude Code, des actualités datées, et sept familles de stratégies essayées sur le passé.
- **Filtrer** : quatorze règles, avec des limites que vous seul choisissez. Aucune valeur n'est suggérée.
- **Faire approuver** : vous signez une proposition exacte avec votre visage, votre empreinte ou le code de votre appareil. Un paramètre changé demande une nouvelle signature.
- **Vérifier** : simulation, fiche d'ordre à recopier, puis contrôle dans l'export suivant.

## Vos données

- Ne partagez jamais votre export, le contenu de `deploy/secrets` ni votre phrase de sauvegarde, y compris avec Claude.
- Ouvert depuis le dossier `assistant`, Claude voit les noms et les poids de vos actifs, pas vos montants ni vos quantités.
- EODHD, le fournisseur de cours, reçoit les symboles que vous suivez, rien d'autre sur votre portefeuille.
- Lisez les [risques restants](docs/SECURITY.md) avant tout ordre réel.

## Tous les guides

Le [sommaire de la documentation](docs/README.md) les classe par besoin.

## Développer

Il faut [uv](https://docs.astral.sh/uv/) et les binaires serveur de PostgreSQL 16 ou plus.

```sh
uv sync
export TA_TEST_ADMIN_URL=postgresql+psycopg://postgres:motdepasse@127.0.0.1:5432/postgres
make check
```

`TA_TEST_ADMIN_URL` désigne un serveur **réservé aux tests** : ils y créent des comptes et des bases temporaires.

## Avertissement

Outil personnel, sans lien avec Trade Republic et sans conseil en investissement. Les résultats passés ne garantissent rien. Le code est public mais n'a pas encore de licence.
