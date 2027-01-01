# Sécurité

État au lot L11. L'étude de départ reste dans [SECURITY_INITIAL_ASSESSMENT.md](SECURITY_INITIAL_ASSESSMENT.md).

## 1. Ce qui est garanti par construction

1. **Aucun ordre réel ne part de l'outil.** Aucun code ne se connecte à Trade Republic. Vous passez l'ordre vous-même.
2. **Aucun agent n'approuve.** Approuver exige une signature de votre clé d'accès, dans la console, sur la proposition exacte.
3. **Une proposition ne se modifie pas.** Un paramètre changé crée une autre proposition, à approuver à nouveau.
4. **Les règles de risque ne dépendent d'aucune intelligence artificielle.**
5. **Aucun identifiant Trade Republic n'est demandé**, conservé ni transmis.

## 2. Qui peut faire quoi

| Compte SQL | Utilisé par | Peut ajouter |
|---|---|---|
| `ta_read` | Tableau de bord, serveur MCP de lecture | Rien |
| `ta_propose` | Serveur MCP de proposition, commande `decision` | Propositions, analyses, arrêt d'urgence |
| `ta_worker` | Import, cours, actualités | Mouvements, cours, actualités, arrêt d'urgence |
| `ta_approve` | Console, commandes `portfolio` | Réponses, limites, signatures, approbations, suites d'ordres, stratégies |
| `ta_admin` | Migrations, clés d'accès, sauvegarde | Propriétaire des tables |

Aucun compte de service ne peut modifier ni effacer une ligne. Seul le service `prices` accède à Internet. Chaque conteneur reçoit ses seuls secrets, sans droit d'écriture sur son disque.

## 3. Menaces, parades et preuves

| ID | Menace | Parade | Essais |
|---|---|---|---|
| T-01 | Un agent approuve | `approve_order` renvoie vers la console ; signature exigée | `test_mcp.py`, `test_approval_postgres.py` |
| T-02 | Proposition modifiée après approbation | Empreinte signée, tables en ajout seul | `test_approval_postgres.py`, `test_proposal.py` |
| T-03 | Rejeu, double validation ou double exécution | Défi à usage unique, unicité en base, gestes simultanés | `test_concurrency.py`, `test_approval_postgres.py` |
| T-04 | Écriture directe en base | Comptes séparés, signatures revérifiées, journal chaîné | `test_database_rights.py`, `test_surface.py` |
| T-05 | Fausse clé d'accès | Code d'administration, puis signature d'une clé existante | `test_approval_postgres.py` |
| T-06 | Injection dans une actualité | Texte traité comme donnée, agent isolé, règles hors IA | `test_agents.py`, `test_analysis.py` |
| T-07 | Chiffre inventé par un agent | Chiffres comparés aux données citées | `test_agents.py`, `test_analysis.py` |
| T-08 | Console altérée | Aucun script tiers, en-têtes stricts, contenu recalculé | `test_console.py` |
| T-09 | Erreur de recopie dans Trade Republic | Fiche d'ordre, puis rapprochement avec l'export | `test_execution_postgres.py` |
| T-10 | Export piégé | Colonnes strictes, import entier ou nul | `test_portfolio_csv.py` |
| T-11 | Fuite de données personnelles | Données écartées à l'import, journaux masqués, sauvegardes chiffrées | `test_portfolio_csv.py`, `test_secrets.py`, `test_deployment.py` |
| T-12 | Dépendance compromise | Versions, images et actions figées par empreinte, audit hebdomadaire | `test_deployment.py`, `test_secrets.py` |
| T-13 | Cours ancien ou faux | État de chaque cours, blocage par R-10 | `test_market_data.py`, `test_risk.py` |
| T-14 | Journal altéré | Chaîne d'empreintes et repère externe | `test_audit_chain.py`, `test_audit_postgres.py` |
| T-15 | Claude Code modifie le code de sécurité | Dossier `assistant/` sans terminal ni fichier ; vous fusionnez le code | `test_analysis.py` |
| T-16 | Lecture par un canal annexe | Secrets et réseaux séparés par service | `test_deployment.py`, `test_surface.py` |
| T-17 | Perte de l'ordinateur ou de la base | Sauvegarde chiffrée, relue, restauration essayée | `ci.yml`, étape « Sauvegarder, tout perdre, restaurer » |

Les huit catégories demandées sont couvertes : accès non autorisés (T-04, T-08), fuite de secrets (T-11), injection (T-06, T-10), manipulation des propositions (T-02), rejeu et double exécution (T-03), élévation de privilèges (T-04, T-16), altération du journal (T-14).

## 4. Risques restants, acceptés le 01/01/2027

| ID | Risque | Pourquoi il reste | Votre parade |
|---|---|---|---|
| RA-1 | Un programme qui contrôle votre ordinateur, Docker ou `deploy/secrets` peut remplacer une clé ou réécrire la base | Aucun logiciel ne se protège de l'administrateur de sa machine | Ne donner ces accès à personne, Claude Code compris ; garder un repère ailleurs |
| RA-2 | La base n'est pas chiffrée sur le disque par l'outil | Le chiffrement du système protège mieux, clé comprise | Activer FileVault, BitLocker ou LUKS |
| RA-3 | Un autre site local nommé `localhost` peut lire le jeton de session de la console | Un cookie ne distingue pas les ports | Fermer la console après usage. Ce jeton ne permet pas d'approuver |
| RA-4 | Une analyse d'agent peut être biaisée ou manipulée | Le raisonnement d'une IA n'est pas vérifiable | Lire les sources ; les règles et votre signature restent obligatoires |
| RA-5 | Un cours gratuit peut être faux ou en retard | Aucune garantie du fournisseur | Comparer avec l'application avant l'ordre |
| RA-6 | Vous pouvez mal recopier un ordre | L'outil ne voit pas votre écran | Relire la fiche ; l'écart apparaît à l'import suivant |
| RA-7 | Claude reçoit les noms de vos actifs et leurs poids en pourcentage | Sans eux, aucun avis possible | Ne pas utiliser les agents si cela vous gêne |
| RA-8 | Une vulnérabilité connue de `pillow` (GHSA-rr9w-vmjp-9cg9) n'avait pas de correctif | Apportée par Streamlit, seulement dans le tableau de bord, qui n'ouvre aucune image | Mettre à jour dès qu'un correctif existe |

**L'utilisateur a accepté ces huit risques, RA-1 à RA-8, le 01/01/2027.** Cet accord porte sur le texte ci-dessus : un risque nouveau ou aggravé demandera un nouvel accord. Il n'approuve aucun ordre : chaque ordre demande toujours votre signature. Les parades de la dernière colonne restent à appliquer.

## 5. Ce qui n'a pas été vérifié

- Aucun audit par une personne extérieure.
- Aucun essai avec votre clé d'accès, votre export ou un ordre réel.
- La résistance d'un vrai modèle à une actualité piégée : les essais vérifient le code, pas le modèle.

## 6. Signaler un problème

Le dépôt est public : **ne décrivez pas une faille dans un ticket public**. Utilisez le signalement privé de GitHub (onglet « Security »), s'il est activé, et ne joignez jamais d'export ni de secret.
