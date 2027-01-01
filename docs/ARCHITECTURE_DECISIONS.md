# Décisions d'architecture

Statut de toutes les décisions : **validées avec l'architecture le 31/12/2026.** Restent ouvertes les questions du `BACKLOG.md`, section 6.

| ID | Décision | Raison | Alternative écartée et conséquence |
|---|---|---|---|
| ADR-001 | Construire le produit, sans dériver d'AI Trading Desk | Le dépôt est un catalogue, sans moteur | Fork : rien à réutiliser. Plus de code à écrire, mais entièrement maîtrisé. |
| ADR-002 | Export CSV officiel comme source principale | Seule voie autorisée couvrant tous les actifs | pytr, MCP, Finatic : interdits ou risqués. Pas de temps réel. |
| ADR-003 | Aucun code d'exécution réelle en V1 | Rend la règle absolue vraie par construction | Un adaptateur désactivé par réglage : un réglage peut être changé. L'utilisateur saisit ses ordres. |
| ADR-004 | Monolithe modulaire hexagonal | Un utilisateur, une équipe ; frontières vérifiées en CI | Microservices : complexité sans bénéfice. |
| ADR-005 | PostgreSQL sans Redis | Transactions, verrous et droits suffisent | Redis : un composant de plus à sécuriser. |
| ADR-006 | Approbation par passkey WebAuthn sur une console séparée | Authentifie l'humain et signe la proposition exacte | Mot de passe, messagerie ou « oui » dans la conversation : usurpables par un agent. |
| ADR-007 | `approve_order` (MCP) renvoie vers la console | Concilie la liste d'outils et la règle absolue | Approbation par MCP : contournement possible. |
| ADR-008 | Proposition immuable, une nouvelle version par modification | Une approbation ne vaut que pour un contenu | Modification avec réinitialisation : plus fragile. |
| ADR-009 | Moteur de risque pur, sans LLM, refus par défaut | Déterministe et testable | Avis d'un agent : non reproductible. |
| ADR-010 | Agents = sous-agents Claude Code en V1 | Pas de clé d'API ni de cadre supplémentaire | SDK Anthropic : utile plus tard pour des analyses sans session ouverte. |
| ADR-011 | Ajout de l'outil `submit_analysis` | Les agents doivent déposer des analyses traçables ; la liste demandée ne le prévoit pas | Analyses jointes à `propose_order` seulement : les analyses sans ordre seraient perdues. |
| ADR-012 | Moteur de backtest interne, vérifié avec `bt` | Même modèle de coûts que la simulation | vectorbt : Commons Clause. |
| ADR-013 | Tableau de bord Streamlit strictement en lecture | Rapide à construire, sans pouvoir | Boutons d'approbation dans Streamlit : surface d'attaque plus large. |
| ADR-014 | Journal chaîné par SHA-256 | Altération détectable | Table simple : modification invisible. |
| ADR-015 | Déploiement local par défaut | Aucune exposition sur Internet | Serveur distant : possible plus tard, après étude. |
| ADR-016 | Suppression des IBAN, contreparties, commerces et descriptions à l'import. Date et montant des paiements par carte restent, car le solde en dépend | Inutiles à l'analyse, sensibles | Tout conserver : risque sans bénéfice. |
| ADR-017 | EODHD derrière une interface, offre gratuite au départ (choix de l'utilisateur, 31/12/2026) | Usage personnel et stockage privé admis par ses conditions | `yfinance`, recommandé à tort dans une première version : les conditions de Yahoo interdisent l'accès automatisé sans accord, et cet outil se fait passer pour un navigateur. Limites acceptées : 20 appels par jour et un an d'historique. |
| ADR-018 | Un portefeuille n'accepte qu'un seul format de fichier | La même opération saisie à la main puis exportée serait comptée deux fois | Mélange avec rapprochement : risque d'erreur silencieuse. |
| ADR-019 | Un type inconnu dans une catégorie connue est compté selon ses signes et bloque jusqu'à réponse de l'utilisateur | Le format n'est pas documenté : un refus total rendrait l'outil inutilisable au premier type rare | Refus du fichier : gardé pour une catégorie, une colonne ou une valeur inattendue. |
| ADR-020 | Points à qualifier et blocages recalculés, seules les réponses sont stockées | Une règle corrigée s'applique à tout l'historique | Table `import_issue` : états périmés possibles. |
| ADR-021 | Seules les cotations en euros sont admises | Aucun taux de change à trouver ni à dater | Conversion : une source et une erreur possible de plus. Un instrument sans cotation en euros se suit à la main. |
| ADR-022 | Cours conservés tels que négociés, avec les divisions à part | Un cours ajusté change rétroactivement et ne correspond pas aux quantités détenues | Cours ajustés du fournisseur : historique instable. |
| ADR-023 | Une performance incomplète n'est pas affichée | Un cours manquant ou un point à qualifier fausserait le résultat sans le montrer | Interpolation : valeur inventée. |
| ADR-024 | Ordres à cours limité seulement | Sans limite, aucun montant maximum ne peut être garanti | Ordre au marché : le montant réel ne se connaît qu'après coup. |
| ADR-025 | Contenu d'une proposition figé dès sa création, état déduit d'un journal d'événements | Aucune ligne à modifier, donc aucun droit de modification à accorder | Colonne d'état modifiable : à protéger en permanence. |
| ADR-026 | Les règles d'exposition, de liquidités, de baisse et de volatilité ne s'appliquent pas aux ventes | Les appliquer empêcherait de réduire le risque | Règles identiques dans les deux sens : ventes bloquées au pire moment. |
| ADR-027 | La base refuse toute approbation jusqu'au lot L5 (remplacée : elle exige depuis une approbation signée) | Aucune approbation sans signature, même par erreur de code | Contrôle dans le seul code Python. |
| ADR-028 | Écart de prix (R-11) et âge du portefeuille (R-10) ajoutés aux huit paramètres demandés | Ces contrôles ont besoin d'une limite, et le projet interdit d'en inventer une | Constantes dans le code : valeurs choisies à la place de l'utilisateur. |
| ADR-029 | Chaque pouvoir (approuver, confirmer ses limites, reprendre, ajouter une clé) demande une signature neuve de son objet exact, valable deux minutes | Une session volée ne donne aucun pouvoir | Session suffisante après connexion : un programme local pourrait approuver. |
| ADR-030 | La réponse complète de la clé est conservée | La signature se revérifie sans croire la base | Simple mention « approuvé » : falsifiable par qui écrit en base. |
| ADR-031 | Invitation et révocation des clés par `ta_admin` seulement ; toute clé supplémentaire est aussi signée par une clé existante | Ni la console ni un agent ne peut introduire une clé | Enregistrement libre à la première visite : premier arrivé, premier servi. |
| ADR-032 | Arrêter est permis à tous les comptes, reprendre exige une signature | L'arrêt va toujours dans le sens sûr | Signature pour arrêter : lent au pire moment. |
| ADR-033 | Console rendue par le serveur, avec un seul script local et une politique de contenu stricte | Peu de code entre l'humain et ce qu'il signe | Cadre JavaScript : des centaines de dépendances sur l'écran le plus sensible. |
| ADR-034 | Un ordre est simulé au prix limite, avec les frais estimés, et seulement si la dernière clôture respecte ce prix | Pire prix permis, sans paramètre inventé | Écart et glissement chiffrés : valeurs sans source. |
| ADR-035 | Le portefeuille simulé est le portefeuille réel plus les ordres simulés, calculé à la lecture | Aucune écriture simulée dans les données réelles | Copie du portefeuille : elle divergerait à chaque import. |
| ADR-036 | La fiche d'ordre n'existe que dans la console, après une nouvelle vérification de la signature | Une fausse approbation écrite en base ne produit aucune fiche | Fiche dans la ligne de commande ou par MCP : un agent pourrait la reformuler. |
| ADR-037 | Une déclaration en écart, ou après expiration, est acceptée et signalée | L'ordre est déjà passé : le refuser le cacherait | Refus : portefeuille et limites faux. |
| ADR-038 | Rapprochement automatique seulement sans ambiguïté, sinon choix de l'utilisateur | Un rapprochement est définitif | Meilleure correspondance approchée : erreurs silencieuses. |
| ADR-039 | Simulation et rapprochement écrits par `ta_approve`, pas par `ta_worker` | Ces lignes suivent un geste de l'utilisateur | Compte des tâches planifiées : droit d'écriture inutile. |
| ADR-040 | Serveurs MCP sur l'entrée et la sortie standard, un conteneur et un compte SQL chacun | Aucun port, aucun jeton à protéger, droits séparés | HTTP local : un autre programme pourrait s'y connecter. |
| ADR-041 | **Provisoire** : l'agent donne une part visée, le code calcule quantité et montant | L'agent ne voit que des pourcentages ; un seul calcul, testé | Quantité donnée par l'agent : il lui faudrait les montants. À confirmer par l'utilisateur. |
| ADR-042 | Pourcentages au dixième, sans montant ni quantité, et sans option pour les afficher | Choix de l'utilisateur | Montants réels : transmis au modèle. |
| ADR-043 | Claude Code s'ouvre dans `assistant/`, sans terminal, fichiers ni Web | Sépare l'usage du développement | Même dossier que le code : accès aux secrets. |
| ADR-044 | Aucun agent n'a accès au Web : `news-analyst` lit des actualités collectées par le code | Un article piégé ne peut ni appeler une adresse ni faire sortir une donnée ; chaque source est datée | Recherche Web par l'agent, prévue au départ : plus large, mais non traçable et ouverte aux fuites. |
| ADR-045 | Actualités : EODHD (offre gratuite, déjà choisie), Banque centrale européenne et Réserve fédérale | Sources autorisées, sans nouveau compte | Agrégateurs et extraction de sites : conditions d'usage incertaines. |
| ADR-046 | Le code refait chaque lecture citée et la compare ; le repère du relevé est l'empreinte de son contenu | Aucune écriture depuis le serveur de lecture ; un chiffre modifié ou périmé est refusé | Enregistrer chaque réponse : le serveur de lecture devrait écrire. |
| ADR-047 | Un nombre du texte libre doit être une donnée citée | Seul moyen déterministe de refuser un chiffre inventé | Consigne au modèle seulement : non vérifiable. |
| ADR-048 | Outils ajoutés : `get_news`, `get_analyses` ; corrélations et pertes passées dans `analyze_portfolio` | Nécessaires aux agents demandés | Calcul par l'agent : interdit. |
| ADR-049 | Le tableau de bord demande un code local de 256 bits, et n'accepte que le nom `localhost` | Les montants y sont affichés ; un autre compte de la machine ou un site ouvert à côté ne doit pas les lire | Clé d'accès, comme la console : réservée à ce qui engage. Aucun contrôle : montants lisibles par tout programme local. |
| ADR-050 | Image Docker séparée pour le tableau de bord | Streamlit et ses dépendances restent hors de la console d'approbation et des serveurs MCP | Image unique : plus simple, mais plus de code à côté des signatures. |
| ADR-051 | Le repère est un instrument suivi, choisi par l'utilisateur ; aucun par défaut | Même source et mêmes contrôles que les autres cours | Indice officiel : données payantes. Repère imposé : choix fait à sa place. |
| ADR-052 | Actualités, avis et noms passent par du texte brut ou un tableau, jamais par du Markdown | Une image cachée dans un article ferait sortir une donnée | Nettoyer le Markdown : une liste d'exceptions à tenir. |
| ADR-053 | Stratégies, coûts et périodes viennent d'un fichier de l'utilisateur ; seul son compte SQL l'enregistre et lance un essai | Aucune hypothèse inventée ; un agent ne peut pas essayer jusqu'à trouver un bon résultat | Réglages par défaut ; essai lancé par un agent. |
| ADR-054 | Entraînement, validation et essai final successifs ; réglage choisi au ratio de Sharpe de l'entraînement seulement ; nombre d'essais affiché | Un résultat qui a servi à choisir ne prouve rien | Meilleur réglage sur tout l'historique. |
| ADR-055 | Décision à la clôture, ordre à la séance suivante, à l'ouverture si elle est connue | Seule l'information disponible sert ; prouvé en changeant tous les cours futurs | Exécution au cours qui a servi à décider. |
| ADR-056 | Dividendes déduits des cours ajustés d'EODHD | Même monnaie que la cotation et aucun appel de plus | Liste des dividendes : un appel par instrument, montants souvent en dollars. |
| ADR-057 | Une opportunité est un changement d'avis récent d'une stratégie déjà essayée, montré avec son résultat | Jamais d'avis sans sa preuve, ni de lien direct avec une proposition | Proposition créée automatiquement. |
| ADR-058 | Sauvegarde par `pg_dump`, chiffrée par GnuPG (AES-256) avec une phrase, dans le conteneur PostgreSQL | Outils éprouvés, aucun code de chiffrement à nous ; un fichier se déchiffre même sans ce projet, et toute altération est détectée | OpenSSL seul, sans contrôle d'intégrité ; copie du volume, liée à la version de PostgreSQL. |
| ADR-059 | Une restauration n'écrase jamais une base et se termine par la vérification du journal face à son repère et des signatures | Une restauration non vérifiée peut cacher une base altérée ; un essai dans une base temporaire ne risque rien | Restauration par-dessus la base existante. |
| ADR-060 | Version `1.0.0rc1`, pas `1.0.0` | Export, clé d'accès, clé EODHD et agents réels restent à essayer par l'utilisateur | Annoncer une version finale non éprouvée. |

## Écarts avec la demande initiale

1. **CSV** : prévu en secours, il devient la source principale (ADR-002).
2. **`approve_order`** : conservé mais sans pouvoir d'approbation (ADR-007).
3. **`submit_analysis`** : outil MCP ajouté (ADR-011).
4. **`TradeRepublicOrderAdapter`** : documenté comme interface, sans code ni réglage d'activation (ADR-003).
5. **Redis** : non retenu (ADR-005).
