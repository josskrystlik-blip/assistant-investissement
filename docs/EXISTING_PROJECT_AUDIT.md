# Audit du dépôt AI Trading Desk

- **Dépôt** : https://github.com/blsssdsavip/ai-trading-desk
- **Révision auditée** : `e96925840a90fff2f47bd810bf8617c53a1018ed` (29/12/2026)
- **Date de l'audit** : 31/12/2026
- **Méthode** : clonage sans sous-modules ni hooks, puis lecture statique. Aucun script, installateur, test ou conteneur tiers n'a été exécuté. Aucun identifiant n'a été transmis.

## 1. Conclusion

**AI Trading Desk n'est pas une application. C'est un catalogue de liens accompagné de prompts.** Son propre `CLAUDE.md` le dit : « This repo is a catalog plus prompts, not an app. »

Il ne contient ni moteur de portefeuille, ni moteur de risque exécutable, ni serveur MCP, ni backtest, ni intégration de courtier. Il ne mentionne pas Trade Republic. Il vise les memecoins, les contrats perpétuels à levier et les marchés de prédiction, pas un portefeuille d'actions, d'ETF et de cryptomonnaies au comptant.

**Conséquence** : on ne peut pas « reposer sur » ce dépôt au sens logiciel. Il reste utile comme source d'idées de contrôle et comme point de départ pour repérer des bibliothèques. Le produit doit être construit pour l'essentiel.

## 2. Organisation du dépôt

| Élément | Contenu réel | Exécutable ? |
|---|---|---|
| `data/*.json` | Catalogue : 335 outils, 370 « Grok Bots », 37 entrées écartées (`graveyard`), sites, prompts | Non |
| `tools/`, `grok-bots/`, `levels/`, `README.md` | Pages générées à partir de `data/` | Non |
| `prompts/` | Prompt maître en 21 parties, leçons, prompts quotidiens | Non, texte à coller dans un agent |
| `skills/trading-desk/SKILL.md` | L'unique Skill Claude Code du dépôt | Instructions seulement |
| `checklists/`, `guides/` | Règles de risque, passage en réel, faux dépôts, installation MCP | Non |
| `examples/risk_calc.py` | Calculateur de taille de position et de liquidation, sans dépendance | Oui, seul code « métier » |
| `examples/*.json`, `*.toml`, `*.sh` | Configurations pour 3 serveurs MCP tiers | Installent du code tiers |
| `scripts/` | Génération des pages, contrôle des liens, images | Oui, outillage du catalogue |
| `tests/` | 5 fichiers : données, pages, liens de parrainage, `risk_calc` | Oui |

Maturité : premier commit le 11/12/2026, 32 commits, un seul auteur. Le dépôt a donc moins de trois semaines.

## 3. Ce qui est annoncé et ce qui existe

| Sujet | Constat vérifié dans les fichiers |
|---|---|
| Agents | Aucun agent codé. Le prompt maître demande à un modèle d'écrire lui-même `agents/chief.py`, `news.py`, `trend.py`, etc. |
| Gestion des risques | Une vingtaine de règles (R1 à R20) décrites en texte. Aucune n'est implémentée dans le dépôt. |
| Serveurs MCP | Aucun serveur fourni. Trois serveurs tiers sont lancés par `npx …@latest` ou `uvx --from git+https://…`, donc **sans version figée**. |
| Intégrations financières | Aucune. L'exécution prévue est un pilotage du navigateur (Playwright) sur fomo ou Pump. |
| Outils CLI | Aucun propre au dépôt ; des CLI tierces sont référencées. |
| Backtesting | Aucun moteur ; des bibliothèques sont référencées. |
| Audit des outils listés | Le `DISCLAIMER.md` précise : « We did not audit their code. » La présence dans la liste ne prouve rien. |

## 4. Répartition des 335 outils référencés

| Catégorie | Nombre | Pertinence pour nous |
|---|--:|---|
| data | 79 | Partielle : données de marché, backtesting, statistiques |
| mcp | 58 | Faible : surtout crypto ou courtiers américains |
| agents | 49 | Conceptuelle |
| skills | 47 | Partielle : méthodes de backtest et contrôles de données |
| bots | 38 | Nulle : trading autonome |
| prediction | 36 | Nulle : hors périmètre |
| safety | 28 | Partielle : analyse de Skills et de MCP |

Licences déclarées dans le catalogue : 177 MIT, 68 Apache-2.0, 21 AGPL-3.0, 11 GPL-3.0, 25 sans licence, 19 non reconnues, le reste divers. **Un outil sans licence ne peut pas être réutilisé.**

Entretien : 8 outils seulement n'ont pas reçu de commit depuis le 30/06/2026. L'activité est donc bonne, mais elle ne renseigne pas sur la qualité.

## 5. Mécanismes de sécurité observés

**Bonnes pratiques à reprendre**
- L'agent ne remplit jamais un paramètre de risque à la place de l'utilisateur.
- Un agent peut durcir une règle, jamais l'assouplir seul.
- Mode simulation avant le réel, avec le même code de règles.
- Contrôle après action et rapprochement avec la source de vérité.
- Chaque chiffre porte son origine (`[SEEN]`, `[FROM RULES]`, `[GUESS]`).
- Mots d'arrêt d'urgence et journal des décisions.
- Refus de toute clé privée dans la conversation.

**Points incompatibles avec notre règle absolue**
- Le niveau **L3 AUTO** place des ordres sans validation.
- La règle **R15** fait sortir des positions sans attendre d'approbation.
- La Skill `trading-desk` autorise un ordre non approuvé si le « mode auto » est actif.
- L'approbation repose sur un message texte (« yes {id} »), sans authentification forte ni lien cryptographique avec l'ordre.
- Le navigateur de l'agent conserve la session du compte de trading.

**Autres points d'attention**
- `AGENTS.md` impose une étape bloquante d'inscription sur Pump, fomo ou Polymarket par des **liens de parrainage de l'auteur**. Un agent qui lirait ce fichier comme une consigne pousserait ces plateformes. Nous ne l'avons pas suivi et il ne doit pas être chargé dans Claude Code.
- Incohérence interne : `graveyard` signale l'ancienne adresse d'OpenBB comme suspecte (« We do not link it until that is explained »), alors que `data/tools.json` référence la nouvelle (`openbq-org/OpenBB`). Le tri n'est donc pas une garantie.
- Recherche de motifs malveillants simples (`curl … | sh`, décodage base64, « ignore previous ») dans les textes : aucun résultat. Cela n'équivaut pas à un audit complet.

## 6. Licence du dépôt

- Code (`scripts/`, `tests/`, `examples/`) : MIT.
- Textes et données (`prompts/`, `checklists/`, `guides/`, `data/`) : CC BY 4.0, **attribution obligatoire** à @savipww avec lien.
- Noms et visages des Grok Bots, logos : non couverts.

Nous reprenons des idées, pas des textes. Si un texte était repris, il faudrait ajouter l'attribution.

## 7. Projets externes inspectés

| Projet | Révision | Niveau d'inspection |
|---|---|---|
| pytr-org/pytr | `a2b7b99c` (25/11/2026) | README, authentification, fonctions d'ordre |
| visusnet/trade-republic-mcp-server | `99ed668d` (03/02/2026) | README, Skill, outils MCP exposés |
| j0nl1/trade-republic-mcp | `891d6fd2` (18/02/2026) | README |
| gastmaier/pytr-mcp | `94b66c08` (24/08/2026) | README, liste des outils |
| TommasoLovergine/traderepublic-mcp-py | `9ad7c363` (20/07/2026) | README, liste des outils |
| blastik/trade-republic-importer-addon | `2713845f` (30/12/2026) | Format CSV, types, jeu d'essai |
| portfolio-performance/portfolio (EPL-1.0) | `74857b07` (lu le 31/12/2026) | Importateur du CSV Trade Republic et ses fichiers de test : types et signes, aucun code repris |
| wshobson/maverick-mcp | `a6e17ace` (25/12/2026) | README, dépendances |
| atilaahmettaner/tradingmcp | `898ccd33` (06/12/2026) | Dépendances, recherche d'appels sensibles |
| tradermonty/claude-trading-skills | `6be10bcb` (31/12/2026) | Liste des Skills, 4 fiches lues |
| JoelLewis/finance_skills | `90a62e20` (26/11/2026) | Liste des Skills, début de l'installateur |
| TypeThe0ry/BinanceClaw | `b5211b94` (28/11/2026) | README, module de passage en réel |
| kyky2347/ALTA | `68c31c4b` (13/09/2026) | README |
| jackson-cmd/risk-aware-trading-agents | `41d15cb6` (17/12/2026) | README |
| mnemox-ai/tradememory-protocol | `cb599bd3` (10/10/2026) | README |

**Limite de l'audit** : les autres outils du catalogue ont été triés d'après leurs métadonnées (objet, licence, activité), sans lecture de leur code. Tout composant dont le code serait repris devra d'abord être relu intégralement.
