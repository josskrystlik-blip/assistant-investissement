# Journal des modifications

## Non publié

### Ajouté
- Démarrage sur Mac par double-clic (`deploy/demarrer.command`) et installation sans Docker Desktop, avec Colima.
- Import par double-clic sur Mac (`deploy/importer.command`) et contrôle guidé, question par question (`ta review`) ; option `--create-if-missing` de `ta import`.
- Mise à jour par double-clic sur Mac (`deploy/mettre-a-jour.command`), avec sauvegarde d'abord.
- README réécrit autour de l'usage quotidien, liste des adresses locales, sommaire de la documentation (`docs/README.md`), guides débarrassés des étapes d'installation répétées.
- Acceptation par l'utilisateur des huit risques restants, datée du 01/01/2027 (`docs/SECURITY.md` §4).
- Méthode d'essai avant l'usage réel (`docs/TRIAL_PLAN.md`) ; quantité calculée depuis une part visée confirmée par l'utilisateur (ADR-041).

## 1.0.0rc1 (01/01/2027)

Version candidate : complète, mais pas encore essayée avec un export, une clé d'accès et un ordre réels.

### Ajouté
- Lot L11 : sauvegarde chiffrée et restauration vérifiée (`deploy/backup.sh`, `deploy/restore.sh`), commande `ta health`, identifiant commun aux lignes de journal d'une même demande, essais de sécurité sur toute la surface exposée, guides d'installation, d'exploitation, de sécurité, de test et d'interfaces. Nouveau secret `backup_passphrase` : relancer `deploy/create-secrets.sh` et le copier hors de l'ordinateur. Migration `0009`.
- Lot L10 : sept familles de stratégies, essai sur le passé avec coûts, volume et dividendes, trois périodes, huit mesures, opportunités ; commandes `ta strategy-set`, `strategy-show` et `backtest`, outil `get_backtests`. Les dividendes viennent des cours ajustés d'EODHD : le prochain `prices-update` relit l'historique. Migration `0008`.
- Lot L9 : tableau de bord local en lecture seule (`ta-dashboard`), cinq vues, historique de valeur, résultat par instrument, frais par année, comparaison à un repère choisi. Nouveau secret `dashboard_code` : relancer `deploy/create-secrets.sh`.
- Lot L8 : collecte d'actualités (`news-update`, `news`), six agents, outils `submit_analysis`, `get_news` et `get_analyses`, vérification des chiffres cités, page d'analyse dans la console, corrélations et pertes passées. Migration `0007`.
- Lot L7 : serveurs `trading-read-mcp` et `trading-approval-mcp`, quantité calculée à partir d'une part visée, dossier `assistant/` pour Claude Code ; commandes `ta-read-mcp` et `ta-approval-mcp`.
- Lot L6 : ordres simulés et portefeuille simulé, fiche d'ordre à recopier, déclaration, rapprochement avec l'export, page « Suivi » ; commandes `ta simulate`, `reconcile`, `follow-up`, `paper-show` et `paper-reset`.
- Lot L5 : console locale d'approbation par clé d'accès, confirmation signée des limites, arrêt d'urgence, revérification des signatures ; commandes `ta-console`, `ta passkey-invite`, `passkeys`, `passkey-revoke`, `signatures-verify` et `halt`.

### Supprimé
- `risk-set --confirm` : les limites se confirment dans la console. Une confirmation antérieure, non signée, redevient provisoire.

## 0.1.0 (31/12/2026)

### Ajouté
- Page publique de présentation (`site/`), publiée par GitHub Pages.
- Lot L4 : profil de risque versionné, moteur de règles R-00 à R-13, propositions au contenu figé, transitions contrôlées par le code et par la base, expiration ; commandes `ta risk-set`, `risk-show`, `instrument-add`, `propose`, `proposals`, `proposal-show`, `proposal-reject`, `proposal-cancel` et `proposals-expire`.
- Lot L3 : cours quotidiens EODHD ou saisis à la main, cotation confirmée par l'utilisateur, état des données, valorisation, répartition, performance pondérée par le temps et par les flux, indicateurs techniques ; commandes `ta listing-search`, `listing-confirm`, `prices-update`, `prices-import`, `value`, `performance` et `indicators`.
- Lot L2 : import de l'export officiel et format de secours, positions, prix de revient, espèces par compte, points à qualifier, contrôle face aux valeurs de l'application ; commandes `ta import`, `show`, `qualify` et `control`.
- Documents d'audit, de faisabilité et d'architecture (phases 0 à 2).
- Socle du lot L1 : types exacts, journal d'audit chaîné, comptes SQL séparés, journaux masqués, intégration continue.
