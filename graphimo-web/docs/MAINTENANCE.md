# RC3 — maintenance et simplicité

Objectif : conserver les contrats fonctionnels de Graphimo, en réduisant les chemins de code concurrents. Aucun nouveau framework ni dépendance d'exécution. Le format source Python, les métadonnées et les API HTTP existantes restent les mêmes. Cette RC est un candidat de test, pas une V1 certifiée.

## Où intervenir

| Besoin | Module responsable |
|---|---|
| Fonctions, ports, appels, connexions, DAG et opérations d'édition | `source.py` |
| Chargement, exécution, états et versions du projet | `project.py` |
| Démarrage du noyau, messages Jupyter, subshells | `kernel.py` |
| Appels et instrumentation dans le noyau | `kernel_support.py` |
| Group Blocks et frontières d'un sous-graphe | `groups.py`, `scopes.py` |
| Chargement et cycle de vie des add-ons | `extensions.py` |
| Sorties MIME, modèles comm, buffers binaires | `outputs.py` |
| Stockage adressé par contenu | `artifact_store.py` |
| HTTP et politique de sécurité | `server.py` |
| Canvas, interaction utilisateur | `web/app.js` |
| Rendu des sorties | `web/renderers.js` |
| Hôte de widgets JavaScript et document sandboxé | `web/custom-widgets.js`, `web/widget-frame.js` |
| Interface MetaBlock | `web/meta.js` |
| Fonctions DOM communes (hors sandbox) | `web/dom.js` |
| Compilation et inspection PyTorch | `addons/pytorch/` |

## Changements

- Une seule boucle de réception Jupyter pour l'exécution séquentielle et parallèle. Corrélation par identifiant de requête, attente du retour shell et du statut idle. Les subshells sont provisionnées avant les calculs, afin de ne pas entrelacer leur création et leur exécution. Aucun retry automatique de code utilisateur.
- Les opérations `add`, `connect`, `binding`, `disable`, `delete` sont communes aux graphes racines et aux groupes. Le groupe ne gère que ses frontières et son retour. Une connexion rejetée ne laisse plus le modèle direct dans un état partiellement modifié.
- Validation commune des positions. Une coordonnée invalide ne doit pas provoquer l'écriture d'un sous-graphe. Suppression des positions orphelines lors de la suppression d'une instance racine.
- Les dépendances sont calculées une fois par parcours de blocage/invalidation plutôt que reparsées pour chaque instance.
- Une perte de noyau invalide les résultats vivants ; les snapshots sur disque sont conservés. Une expiration explicite du transport arrête le noyau au lieu de réutiliser un état inconnu.
- Reformatage du Core, des tests, de JavaScript et du CSS : expansion de suites Python compactées, indentation JS, déclarations CSS distinctes. Les passes de formatage seules ont été contrôlées par comparaison AST Python, AST JS et règles CSS. Les changements fonctionnels ont des tests séparés. Les scripts temporaires de formatage ne sont pas inclus dans la distribution.
- Lanceur macOS : marqueurs d'installation distincts pour les profils léger et complet.

## Principes de développement

1. Le fichier Python est la source de vérité. Les métadonnées ne deviennent pas un second graphe exécutable.
2. Ne pas dupliquer une opération du Core dans un groupe, une extension ou le frontend. Le frontend reste une projection et appelle l'API.
3. Le noyau Python exécute, Graphimo orchestre. Ne pas introduire de second moteur d'exécution.
4. Les add-ons spécialisés restent séparés du Core. Conserver les compilateurs existants validés plutôt que les réécrire pour des raisons esthétiques.
5. Préférer une fonction directe à une hiérarchie de classes, une API étroite à un registre généraliste, un test réel à un mock lorsque c'est raisonnable.
6. Préserver la frontière de confiance des iframes JavaScript. Ne pas simplifier en exécutant le code widget dans l'application principale.

## Validation

```sh
.venv/bin/python -m pip install -e '.[full,test]'
.venv/bin/python -m pytest -q tests/test_core.py tests/test_maintenance.py tests/test_v1.py tests/test_custom_widgets.py
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q tests/test_browser.py tests/test_custom_widgets.py
```

Les tests de maintenance couvrent la transaction de connexion, les positions de groupe invalides, deux subshells avec une exception dans une seule branche, la perte du noyau et la restauration depuis disque. Le parallélisme reste expérimental et ne garantit ni l'interruption individuelle ni la sûreté de toutes les fonctions Python threadées.

## Limites conservées

Le support complet du gestionnaire JupyterLab/AMD, les widgets AnyWidget complexes, l'exécution sélective et le versionnement de chaque sous-bloc, la parité complète du MetaBlock PyTorch, SSH/MCP/Zeron, ainsi que l'interface et MPS sur macOS restent à valider ou à compléter. Le passage à React Flow ou Perspective n'a pas été engagé dans cette version de maintenance. L'objectif est de stabiliser les fondations sans agrandir le périmètre ni multiplier les abstractions.
