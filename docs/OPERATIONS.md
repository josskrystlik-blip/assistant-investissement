# Exploiter au quotidien, sauvegarder, réparer

## 1. Le rythme

| Quand | Quoi |
|---|---|
| Chaque semaine, et avant chaque ordre réel | Importer un export récent, puis comparer les soldes : `deploy/importer.command` sur Mac ([IMPORT_GUIDE.md](IMPORT_GUIDE.md)) |
| Chaque jour de bourse, si vous suivez des cours | `docker compose run --rm prices prices-update` |
| Après chaque import | Sauvegarder |
| Chaque mois, et avant une mise à jour | Essayer la restauration (§3) |
| En cas de doute | `docker compose run --rm portfolio health` |

`health` vérifie la version de la base, la chaîne du journal d'audit et toutes les signatures, puis liste ce qui demande votre attention. Il rend 0 si tout va bien, 3 s'il reste quelque chose à regarder, 1 si une vérification échoue.

## 2. Sauvegarder

```console
./deploy/backup.sh /chemin/de/vos/sauvegardes
```

La commande vérifie le journal, chiffre la base, relit le fichier en entier, puis écrit :

- `assistant-DATE.gpg` : la base complète, chiffrée en AES-256 par GnuPG avec `deploy/secrets/backup_passphrase` ;
- `assistant-DATE.repere` : la position du journal à ce moment. Gardez les deux ensemble.

Trois règles :

1. **Rangez les fichiers hors de cet ordinateur** : disque externe ou espace en ligne. Ils sont chiffrés.
2. **Rangez la phrase ailleurs que les fichiers**, par exemple dans votre gestionnaire de mots de passe.
3. Les fichiers de `deploy/secrets` ne sont pas dans la sauvegarde. Seule la phrase est à conserver ; les autres se recréent.

Rien n'est jamais supprimé : faites le tri vous-même. Pour automatiser sous macOS ou Linux, ajoutez une ligne avec `crontab -e` :

```console
PATH=/usr/local/bin:/usr/bin:/bin
0 20 * * * cd /chemin/assistant-investissement && ./deploy/backup.sh /chemin/de/vos/sauvegardes >> /chemin/de/vos/sauvegardes/journal.txt 2>&1
```

Si `docker` est ailleurs (`command -v docker`), ajoutez son dossier à `PATH`. L'ordinateur et Docker doivent être allumés à cette heure. **Aucune alerte n'est envoyée si une sauvegarde échoue** : regardez la date du dernier fichier.

## 3. Restaurer

**Essayer**, sans toucher à votre base :

```console
./deploy/restore.sh --essai /chemin/assistant-DATE.gpg
```

La sauvegarde est restaurée dans une base temporaire, son journal est comparé au repère, ses signatures sont revérifiées, puis la base temporaire est effacée.

**Restaurer pour de vrai**, dans une base vide :

```console
./deploy/restore.sh /chemin/assistant-DATE.gpg
docker compose up -d --wait console dashboard
```

La commande refuse une base qui contient déjà des données. Pour remplacer une base abîmée, sauvegardez-la si c'est possible, essayez d'abord la restauration, puis effacez l'ancienne avec `docker compose down --volumes`. **Cet effacement est définitif.**

Après une restauration, réimportez votre dernier export : les mouvements manquants sont ajoutés, les autres ignorés. Un ordre approuvé ou déclaré après la sauvegarde n'y figure pas ; comparez avec l'application avant tout nouvel ordre.

| Message | Cause et suite |
|---|---|
| Fichier abîmé, modifié, ou phrase différente | Essayez une autre sauvegarde, puis vérifiez `deploy/secrets/backup_passphrase` |
| La base contient déjà des données | Rien n'a été écrasé. Voir ci-dessus |
| VÉRIFICATION REFUSÉE | Le contenu ne correspond pas au repère ou une signature est fausse. N'utilisez pas cette base ; essayez une sauvegarde plus ancienne |

## 4. Dépanner

| Symptôme | À faire |
|---|---|
| `Base : version différente du programme` | `docker compose run --rm migrate` |
| `"code": "DATABASE"` | `docker compose up -d --wait db`, puis `docker compose logs db` |
| `clé EODHD absente` | [PRICES_GUIDE.md](PRICES_GUIDE.md) §1 |
| Quota EODHD atteint | Réessayer le lendemain |
| La page ne s'ouvre pas | Utiliser `localhost`, pas `127.0.0.1` ; `docker compose ps` |
| `Cannot connect to the Docker daemon` | Démarrer Docker ; sur Mac, `deploy/demarrer.command` s'en charge |
| `command not found: claude`, ou serveur MCP non connecté | [MCP_TOOLS.md](MCP_TOOLS.md) §1 |
| Import refusé, « colonnes inattendues » | Réexporter, sans ouvrir le fichier dans un tableur |
| Code du tableau de bord refusé | Le relire dans `deploy/secrets/dashboard_code` |
| Clé d'accès perdue | [APPROVAL_GUIDE.md](APPROVAL_GUIDE.md) §2 |
| Port 8765 ou 8766 déjà pris | Arrêter l'autre programme ; la clé d'accès est liée à ce port |
| Proposition refusée | `docker compose run --rm portfolio proposal-show IDENTIFIANT` donne la règle |

Les journaux techniques se lisent avec `docker compose logs console`. Chaque ligne porte un `correlation_id` : les lignes d'une même demande partagent le même. IBAN, mots de passe et jetons y sont masqués.

## 5. En cas d'incident

1. **Tout bloquer** : `docker compose run --rm portfolio halt --reason "doute"`. Un ordre déjà passé dans Trade Republic n'est pas annulé.
2. **Comparer** le journal au dernier repère conservé hors de cet ordinateur :
   `docker compose run --rm audit-verify --anchor SEQUENCE:EMPREINTE`
3. **Relire les clés** : `docker compose run --rm keys passkeys`, et révoquer toute clé inconnue.
4. **Un mot de passe local a fuité** : voir ci-dessous.
5. Reprendre dans la console, avec votre clé.

Pour remplacer le mot de passe d'un compte, ici `ta_read` :

```console
openssl rand -hex 32 > deploy/secrets/ta_read
docker compose exec -T db sh -c 'printf "ALTER ROLE ta_read PASSWORD '"'%s'"';" "$(cat /run/secrets/ta_read)" | psql -q -U postgres -d trading_assistant'
docker compose up -d --wait --force-recreate console dashboard
```

Si la clé EODHD a fuité, remplacez-la sur leur site. Si `backup_passphrase` a fuité, changez-la et refaites une sauvegarde : les anciennes restent lisibles avec l'ancienne phrase.
