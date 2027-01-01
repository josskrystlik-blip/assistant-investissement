# Guide de la console d'approbation

La console sert à approuver ou refuser une proposition, à confirmer vos limites et à tout arrêter. **Elle n'envoie aucun ordre** : vous passez vous-même vos ordres dans Trade Republic. En mode simulation, une approbation n'engage aucun argent.

Vous approuvez avec une clé d'accès (passkey) : votre visage, votre empreinte ou le code de votre appareil. Votre visage et votre empreinte ne quittent jamais l'appareil.

## 1. Démarrer

Sur Mac, double-cliquez sur `deploy/demarrer.command`. Ailleurs :

```sh
docker compose up -d --wait console
```

| Page | Contenu |
|---|---|
| <http://localhost:8765> | Propositions, clés d'accès, arrêt d'urgence |
| <http://localhost:8765/follow-up> | Suivi des ordres et portefeuille simulé |
| <http://localhost:8765/profile> | Vos limites de risque |
| <http://localhost:8765/login> | Connexion |
| <http://localhost:8765/enroll> | Enregistrement d'un appareil |

L'adresse `127.0.0.1` est refusée : la clé d'accès est liée au nom `localhost`. La console n'est visible que depuis cet ordinateur.

## 2. Enregistrer votre appareil

```sh
docker compose run --rm keys passkey-invite
```

Lancez cette commande vous-même, dans votre terminal, et pas par l'intermédiaire de Claude Code. Elle affiche un code à usage unique, valable 10 minutes, à saisir sur http://localhost:8765/enroll. Pour ajouter un second appareil, une clé déjà enregistrée devra aussi signer.

Vérifiez ensuite, sur la page d'accueil, que la liste des clés ne contient que vos appareils.

| Besoin | Commande |
|---|---|
| Voir les clés | `docker compose run --rm keys passkeys` |
| Révoquer une clé perdue | `docker compose run --rm keys passkey-revoke IDENTIFIANT --reason "perdue"` |

Si vous perdez votre seule clé, révoquez-la, puis enregistrez-en une autre.

## 3. Approuver

1. Lisez l'instrument, le sens, la quantité, le prix limite, le montant maximum et la fin de validité.
2. Lisez les règles de risque : elles sont recalculées à l'ouverture de la page, puis encore au moment de votre signature.
3. Approuvez avec votre clé, ou refusez avec une raison.

Votre signature vaut pour **cette proposition exacte** et pour **la version actuelle de vos limites**. Un paramètre modifié crée une autre proposition, à approuver à nouveau. La suite est dans [EXECUTION_GUIDE.md](EXECUTION_GUIDE.md). Le texte « Pourquoi cette proposition » vient d'un agent et n'est pas vérifié.

## 4. Confirmer vos limites

Enregistrez-les avec `risk-set` ([TRADING_RULES.md](TRADING_RULES.md)), puis ouvrez la page « Limites » et confirmez avec votre clé. Tant qu'elles sont provisoires, le mode réel reste fermé.

## 5. Arrêt d'urgence

Depuis la page d'accueil, ou sans console :

```sh
docker compose run --rm portfolio halt --reason "doute"
```

Toutes les propositions ouvertes sont annulées, même approuvées, et rien ne peut plus être proposé ni approuvé. La reprise demande votre clé. **Un ordre déjà passé dans Trade Republic n'est pas annulé.**

## 6. Contrôler

`docker compose run --rm portfolio signatures-verify` revérifie toutes les signatures conservées.

## 7. Ce que la console ne protège pas

- Une personne ou un programme qui contrôle Docker ou les fichiers de `deploy/secrets` sur votre ordinateur peut remplacer une clé ou modifier la base. **N'accordez pas ces accès à Claude Code.**
- Une session ouverte permet de lire, refuser, annuler et arrêter. Elle se ferme après 15 minutes sans activité et au plus tard après une heure.
- Un autre programme web lancé sur cet ordinateur sous le nom `localhost` pourrait lire le jeton de session. Il ne pourrait pas approuver.
