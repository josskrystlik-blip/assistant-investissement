# Évaluation initiale de sécurité

Date : 31/12/2026. Évaluation écrite avant le code et mise à jour à chaque lot.

## 1. Conclusion

La protection la plus forte de la V1 est **structurelle** : aucun composant ne détient d'identifiant Trade Republic et aucun code d'envoi d'ordre réel n'existe. Même si Claude Code, un serveur MCP ou la base étaient compromis, aucun ordre réel ne pourrait partir. Le risque restant est de **tromper l'humain** avec une proposition fausse ; c'est là que porte l'effort.

## 2. Biens à protéger

| Bien | Sensibilité |
|---|---|
| Identifiants, PIN et session Trade Republic | Critique ; **jamais dans le système** |
| Intégrité d'une proposition et de son approbation | Critique |
| Clés publiques d'approbation enregistrées | Critique (leur remplacement permettrait une usurpation) |
| Export CSV : positions, IBAN, contreparties, achats par carte | Élevée, données personnelles |
| Paramètres de risque | Élevée |
| Journal d'audit | Élevée |
| Clés des fournisseurs de données | Moyenne |

## 3. Zones de confiance

1. **Non fiable** : actualités, pages web, réponses des LLM, fichiers importés, dépôts tiers.
2. **Agents** : Claude Code et ses sous-agents. Peuvent lire et proposer, jamais approuver.
3. **Backend** : règles déterministes, base, journal.
4. **Interface de confiance** : console d'approbation, avec geste humain sur une clé d'accès.
5. **Hors système** : application Trade Republic, où l'humain passe l'ordre.

## 4. Menaces et parades

| ID | Menace | Parade prévue | Risque résiduel |
|---|---|---|---|
| T-01 | Un agent approuve à la place de l'utilisateur | `approve_order` (MCP) n'approuve pas : il renvoie vers la console. L'approbation exige une signature WebAuthn avec vérification de l'utilisateur. | Faible |
| T-02 | Proposition modifiée après approbation | Empreinte SHA-256 du contenu canonique, signée. Toute modification crée une nouvelle proposition. | Faible |
| T-03 | Rejeu ou double validation | Défi à usage unique, unicité en base, verrou transactionnel, expiration | Faible |
| T-04 | Écriture directe en base | Droits SQL séparés par service ; signature revérifiée avant usage ; journal chaîné | Moyen si l'administrateur de la machine est compromis |
| T-05 | Enregistrement d'une fausse clé d'accès | Enrôlement par une commande d'administration locale, hors des agents ; toute clé supplémentaire doit aussi être signée par une clé existante | Faible à moyen |
| T-06 | Injection dans une actualité | Contenu nettoyé et traité comme donnée ; aucun agent n'a accès au Web ; l'agent d'actualités n'a ni le portefeuille ni l'outil de proposition ; schémas stricts ; règles hors LLM | Moyen : une analyse peut rester biaisée |
| T-07 | Donnée de marché ou position inventée par un LLM | Les chiffres citent un instantané enregistré ; le backend recalcule et rejette tout écart | Faible |
| T-08 | Console altérée : elle affiche A et fait signer B | Console minimale, sans script tiers, politique de contenu stricte, contenu recalculé côté serveur | Moyen ; l'humain compare avec l'application Trade Republic |
| T-09 | Erreur de recopie dans Trade Republic | Fiche d'ordre avec ISIN, puis réconciliation avec l'export suivant | Moyen, détecté après coup |
| T-10 | Fichier CSV piégé ou modifié | Taille et colonnes strictes, aucune formule exécutée, empreinte du fichier, import atomique, erreurs sans contenu du fichier (`test_portfolio_csv.py`) | Faible |
| T-11 | Fuite de données personnelles | Minimisation à l'import, chiffrement du disque et des sauvegardes, masquage dans les journaux, rien d'exposé sur Internet | Moyen |
| T-12 | Dépendance compromise | Versions et empreintes figées, audit en CI, réseau sortant limité | Moyen |
| T-13 | Prix ancien ou faux | Horodatage, seuil d'ancienneté, contrôle de vraisemblance, comparaison aux prix payés par l'utilisateur, cotation confirmée par lui | Moyen avec une source gratuite |
| T-14 | Altération du journal | Ajout seul, chaînage SHA-256, copie régulière de la dernière empreinte hors du serveur | Faible |
| T-15 | Claude Code modifie le code de sécurité | Environnement de développement séparé de l'exploitation ; revue humaine ; tests de sécurité obligatoires | Moyen |
| T-16 | Lecture de données par un canal annexe | Conteneurs et comptes séparés ; pas d'accès des agents aux fichiers de secrets | Moyen |

**État au lot L8.** T-01 à T-05, T-08 et T-09 ont leur parade en place, essayée dans `test_approval_postgres.py`, `test_console.py`, `test_execution_postgres.py` et `test_mcp.py`. T-15 et T-16 sont réduites par le dossier `assistant/`, sans terminal ni fichiers. T-06 est essayée dans `test_agents.py`, sans modèle réel. Confirmer ses limites demande désormais une signature. Risques qui restent, à accepter par écrit au lot L11 :

- **Contrôle de la machine** : un programme qui dispose de Docker ou des fichiers de `deploy/secrets`, Claude Code compris, peut révoquer la clé et en inviter une autre, ou modifier la base en administrateur. Il ne doit donc pas avoir ces accès. La page d'accueil liste les clés, et le journal garde chaque invitation.
- **Mot de passe de la console seul** : il permettrait d'écrire une fausse réponse en base, que `signatures-verify` détecte. La signature est aussi revérifiée avant toute simulation et avant chaque affichage de la fiche d'ordre.
- **Nom `localhost` partagé** : un cookie ne distingue pas les ports. Un autre service local pourrait lire le jeton de session, donc consulter ou refuser, mais pas approuver.

**Ajout du lot L9.** Le tableau de bord affiche les montants réels : il est publié sur `127.0.0.1`, demande un code, refuse tout autre nom que `localhost` et toute page d'un autre site, et lit la base avec `ta_read` dans une transaction en lecture seule. Statistiques d'usage de Streamlit, envoi de fichiers et menu d'export vers un site externe sont coupés. Essais : `test_dashboard.py`. Limite : qui lit vos fichiers lit aussi ce code.

## 5. Limite importante de Claude Code

La documentation de Claude Code indique que ses règles de permission sur les commandes Bash **ne constituent pas une frontière de sécurité** et recommande un bac à sable au niveau du système. Une règle `deny` est ajoutée en complément (`assistant/.claude/settings.json`), mais la sécurité ne reposera pas dessus : elle reposera sur la séparation des conteneurs, les droits SQL et la signature WebAuthn.
Source : [permissions Claude Code](https://code.claude.com/docs/en/permissions.md).

## 6. Données envoyées à Claude

Les outils MCP transmettent au modèle les noms des actifs, leur poids en pourcentage au dixième, les cours et les dates. Aucun montant, quantité, IBAN, contrepartie, virement ou achat par carte n'est exposé. Masquer n'est pas anonymiser : un petit portefeuille de titres entiers se laisse estimer à partir des poids et des cours.

## 7. Exigences non négociables

1. Aucun identifiant ou PIN Trade Republic dans le système, un prompt, un journal ou Git.
2. Aucun code d'exécution réelle en V1 ; un test vérifie son absence.
3. Aucun contournement d'authentification ou d'anti-robot, ce qui exclut pytr et ses dérivés.
4. Services liés à `127.0.0.1` par défaut.
5. Toute exécution tierce future demande une étude de sécurité et de conformité séparée, puis un accord explicite.

## 8. Conformité

- Usage **strictement personnel**. Proposer l'outil ou ses recommandations à d'autres personnes pourrait relever du conseil en investissement, activité réglementée, et demanderait un avis juridique.
- Les analyses ne sont pas des conseils et les résultats passés ne garantissent rien.
- Le traitement fiscal est hors périmètre de la V1.
