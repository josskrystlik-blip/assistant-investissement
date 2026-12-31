# Consignes pour Claude Code

Assistant d'investissement à validation humaine. Écrire à l'utilisateur, les documents et les commentaires en français ; les identifiants de code en anglais.

## Règles non négociables

1. Aucun code capable d'envoyer un ordre réel ni de se connecter à Trade Republic. `pytr`, Finatic et leurs dérivés sont interdits.
2. Aucun identifiant, PIN, IBAN ou export réel dans le code, les tests, les journaux ou Git. Les jeux d'essai sont fictifs.
3. Une règle financière ou d'autorisation est déterministe et vit dans le domaine, jamais dans un prompt.
4. Aucune valeur de risque n'est inventée pour l'utilisateur.
5. Ne jamais ignorer, affaiblir ou supprimer un test pour faire passer une livraison.
6. Travailler lot par lot (`docs/BACKLOG.md`), avec un rapport dans `docs/reports/`, puis attendre l'accord de l'utilisateur.

## Code

- Montants : `Money`. Quantités : `Quantity`. Jamais de `float` pour l'un ou l'autre.
- Heure : passer par `Clock`. Tout est en UTC.
- Empreintes : `shared.canonical`, sans exception.
- Le domaine n'importe ni base, ni web, ni configuration ; `lint-imports` le vérifie.
- Toute action importante s'inscrit au journal d'audit dans la même transaction.
- Une migration publiée ne se modifie pas : en ajouter une nouvelle.

## Vérifier

`make check` lance tout. Les tests de base demandent `TA_TEST_ADMIN_URL` ; sans elle, ils échouent au lieu d'être ignorés.
Mettre à jour `docs/REQUIREMENTS_TRACEABILITY.md` et `CHANGELOG.md` à chaque lot.
