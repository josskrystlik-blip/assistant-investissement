# Installer, mettre à jour, changer d'ordinateur

Tout tourne sur votre ordinateur, avec Docker. Rien n'est accessible depuis Internet ni depuis un autre appareil.

## 1. Avant de commencer

- **Docker** avec Docker Compose, et **Git**. Sous Windows, lancez les commandes dans Git Bash ou WSL.
- **Sur un Mac sous macOS 13**, la version actuelle de Docker Desktop ne s'installe plus. [Colima](https://github.com/abiosoft/colima) le remplace, avec les commandes `docker` et `docker compose`. Vos données sont alors dans `~/.colima` : ne supprimez pas ce dossier et ne lancez jamais `colima delete`.
- **Le disque chiffré par votre système** : FileVault sur macOS, BitLocker ou « Chiffrement de l'appareil » sous Windows, LUKS sous Linux. La base contient vos montants et n'est pas chiffrée par l'outil lui-même. Il ne peut pas vérifier ce réglage à votre place.
- **Une clé d'accès** : empreinte, visage, code de l'appareil ou clé physique.

```console
git clone https://github.com/josskrystlik-blip/assistant-investissement.git
cd assistant-investissement
```

## 2. Installer

Ces commandes sont exécutées telles quelles par les contrôles automatiques, sur une machine neuve, à chaque modification du code.

Créer les mots de passe locaux, construire les images et démarrer la base :

```sh
./deploy/create-secrets.sh
docker compose --profile tools build
docker compose up -d --wait db
docker compose run --rm migrate
```

Vérifier, puis ouvrir la console et le tableau de bord :

```sh
docker compose run --rm portfolio health
docker compose up -d --wait console dashboard
```

La console est sur <http://localhost:8765>, le tableau de bord sur <http://localhost:8766>. L'adresse `127.0.0.1` est refusée. Toutes les adresses sont dans le [README](../README.md).

**Tout de suite après**, copiez `deploy/secrets/backup_passphrase` dans votre gestionnaire de mots de passe. Sans cette phrase, vos sauvegardes sont illisibles, pour vous aussi.

Après un redémarrage, relancez l'assistant : `docker compose up -d --wait db console dashboard`. Sur Mac, trois fichiers s'ouvrent par un double-clic :

| Fichier | Effet |
|---|---|
| `deploy/demarrer.command` | Démarre tout et ouvre les deux pages |
| `deploy/importer.command` | Importe un export et contrôle vos soldes |
| `deploy/mettre-a-jour.command` | Sauvegarde, puis met le programme à jour |

Pour les avoir sous la main : clic droit, « Créer un alias », puis glissez l'alias sur le Bureau.

## 3. Premiers pas, dans l'ordre

1. Enregistrer votre clé d'accès : [APPROVAL_GUIDE.md](APPROVAL_GUIDE.md).
2. Importer votre export et comparer les soldes : [IMPORT_GUIDE.md](IMPORT_GUIDE.md).
3. Suivre les cours : [PRICES_GUIDE.md](PRICES_GUIDE.md).
4. Choisir vos limites de risque : [TRADING_RULES.md](TRADING_RULES.md).
5. Lire le tableau de bord : [DASHBOARD_GUIDE.md](DASHBOARD_GUIDE.md).
6. Essayer des stratégies, puis les agents : [STRATEGIES_GUIDE.md](STRATEGIES_GUIDE.md), [AGENTS_GUIDE.md](AGENTS_GUIDE.md).
7. Programmer les sauvegardes : [OPERATIONS.md](OPERATIONS.md).

Restez en simulation aussi longtemps que vous l'avez décidé avant un premier ordre réel.

## 4. Mettre à jour

**Vos données** (nouvel export, cours) ne demandent jamais de mise à jour : importez, puis rechargez la page du tableau de bord.

**Le programme**, sur Mac : double-cliquez sur `deploy/mettre-a-jour.command`. Il sauvegarde dans `Sauvegardes assistant-investissement`, dans votre dossier personnel, puis fait tout ce qui suit. Votre base, vos mots de passe et votre clé d'accès sont gardés.

Ailleurs, à la main. Sauvegardez d'abord : une mise à jour de la base ne s'annule pas, elle se répare en restaurant.

```console
./deploy/backup.sh /chemin/de/vos/sauvegardes
git pull
./deploy/create-secrets.sh
docker compose --profile tools build
docker compose run --rm migrate
docker compose up -d --wait console dashboard
docker compose run --rm portfolio health
```

`create-secrets.sh` ajoute les mots de passe manquants et ne remplace jamais un fichier existant.

## 5. Changer d'ordinateur

1. Sur l'ancien : `./deploy/backup.sh DOSSIER`, puis copiez le fichier `.gpg` et son `.repere`.
2. Sur le nouveau : clonez le projet. **Avant** `create-secrets.sh`, recréez `deploy/secrets/backup_passphrase` avec votre phrase conservée.
3. Lancez `./deploy/create-secrets.sh` et `docker compose --profile tools build`, puis restaurez : [OPERATIONS.md](OPERATIONS.md) §3.
4. Recopiez votre clé EODHD dans `deploy/secrets/eodhd_token`.
5. Si votre clé d'accès n'existe pas sur le nouvel ordinateur, révoquez-la et enregistrez-en une autre. Vos anciennes signatures restent vérifiables.

## 6. Arrêter ou désinstaller

`docker compose down` arrête tout et garde vos données. `docker compose down --volumes` **efface définitivement la base** : ne le faites qu'après une sauvegarde essayée.
