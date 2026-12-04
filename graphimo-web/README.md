# Graphimo Web — 1.0.0-rc.4

RC5 : reprise du portage visuel 0.3.35 (palette bleue, verre dépoli, tiroirs bord à bord, aperçus des ports connectés et correction des icônes MetaBlock). Aucun changement du moteur Python. Voir [le portage visuel](docs/APPEARANCE.md).

RC4 : portage de l’apparence de Graphimo natif 0.3.35 vers le frontend web. Le backend RC3 reste identique (sauf numéro de version). Voir [le portage visuel](docs/APPEARANCE.md). RC3 : refactorisation de maintenance, sans nouveau framework ni changement du format projet. Voir [le guide de maintenance](docs/MAINTENANCE.md).

Candidat V1 indépendant de marimo. Version de test, non certifiée production. Le fichier Python est la source de vérité ; IPykernel conserve les objets vivants ; les Group Blocks sont des fonctions importables ; les MetaBlocks utilisent un SDK de dialectes. Le frontend web ne nécessite pas Node.js.

## Démarrer sur ton Mac

Python 3.10+ (3.12 recommandé), accès Internet au premier lancement. Décompresser le ZIP, ouvrir Terminal dans le dossier, puis :

```bash
chmod +x launch.command
./launch.command
```

Le lanceur crée `.venv`, installe Graphimo, PyTorch et les bibliothèques scientifiques (dont ipywidgets, AnyWidget et Plotly), crée un showcase modifiable dans `workspace/showcase.py` et ouvre `http://127.0.0.1:8765`. Ne ferme pas le Terminal pendant l'utilisation ; Ctrl+C arrête le service. Le premier lancement télécharge des dépendances volumineuses. Aucun serveur distant, Electron, marimo, Zeron ou npm n'est requis.

```bash
# Choisir l'interpréteur ou ouvrir un projet
PYTHON_BIN=python3.12 ./launch.command
./launch.command /chemin/vers/experiment.py
./launch.command /chemin/vers/experiment.py --port 8766 --snapshot-mib 256
# Installer manuellement dans un environnement ML existant
python -m pip install -e '.[full]'
python -m graphimo_web /chemin/vers/experiment.py
# TorchLens optionnel (compatibilité à tester)
.venv/bin/python -m pip install -e '.[torchlens]'
```

Pour une installation sans PyTorch : `GRAPHIMO_LIGHT=1 ./launch.command`. Les blocs PyTorch du showcase nécessitent alors l'installation ultérieure de torch. Le code est local et exécute tes fonctions avec tes droits utilisateur. Ne lance que des projets et des snapshots fiables.

## Parcours de test V1

1. **Run graph**. Le showcase contient un DataFrame, un rapport notebook (Markdown, HTML, LaTeX, tableau et Matplotlib), un graphique Plotly, une image PIL, un groupe, des widgets et un modèle PyTorch. Clique sur l’icône **Fit graph** (en bas à gauche) pour recentrer les blocs.
2. Les sorties sont visibles dans les blocs ; L’icône **Expand output** ouvre leur version agrandie. Les tableaux issus de DataFrames peuvent être filtrés, triés, paginés et exportés en CSV (aperçu borné à 1000 lignes et 100 colonnes). Les sorties HTML sont filtrées par défaut ; les scripts sont exécutables après autorisation dans une iframe isolée.
3. Dans le bloc `notebook_widgets`, change le slider, le texte, la liste déroulante et la checkbox : le callback Python doit modifier le label dans le même bloc. Le protocole Jupyter comm est utilisé ; le bloc `custom_widget` montre aussi un widget AnyWidget avec callback Python et une sortie JavaScript libre. Clique sur **Enable JS (offline)** pour les activer ; **Enable JS + HTTPS** est réservé aux modules qui nécessitent Internet.
4. Change un paramètre dans le bloc ou l'inspecteur (sélection du bloc, puis icône Code ou Entrée). Les descendants deviennent obsolètes. Relance le nœud ou le graphe. Les snapshots sont accessibles dans l'inspecteur.
5. **Library → Groups → New group** crée un module Python importable. Le bouton ↗ ouvre le sous-graphe. Relie les ports des blocs de frontière `Group inputs` / `Group outputs` aux blocs internes. Tu peux modifier les fonctions, ajouter des instances, créer des groupes imbriqués ou des MetaBlocks. La signature et les expressions de retour peuvent être modifiées dans Source. Les appels internes sont instrumentés à l'exécution ; le bouton Run dans le groupe relance le groupe extérieur, pas un sous-bloc en isolation.
6. **Library → MetaBlocks → New MetaBlock** crée un dialecte PyTorch avec un template (MLP, attention, couche Llama ou petit Llama). Ouvre son canvas ↗, ouvre **Layer library** pour ajouter des couches, connecte les ports, modifie les paramètres externes et consulte les diagnostics de formes. Clique **Materialize Python** lorsque le brouillon est valide ; le fichier dans `graphimo_models/` est alors généré. L'édition ne remplace jamais silencieusement le dernier module valide. Undo/redo en session et positions persistantes sont disponibles. Pour le modèle racine, lance le bloc puis **Inspect live model** : le modèle déjà présent dans le noyau est exécuté sur une entrée synthétique et ses couches sont inspectées. TorchLens est une tentative optionnelle, distincte des hooks PyTorch.
7. Ouvre **More actions → Python source** : les définitions et les appels restent du Python ordinaire, sans import Graphimo obligatoire. Ouvre le même fichier dans VS Code ou exécute-le depuis le terminal. Les dépendances métier telles que torch ou ipywidgets restent nécessaires aux fonctions qui les utilisent.

## Contrat Python

```python
# graphimo:node
def scale(value: float, factor: float = 2.0) -> float:
    return value * factor

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 12345678
    g_scale_12345678 = scale(value=3.0)
    pass
    # graphimo:end
```

`# graphimo:node`, `#-Node` et `# %% tags=["graphimo-node"]` identifient les définitions. Les paramètres deviennent des entrées, les retours deviennent des sorties. Les instances sont distinctes et réutilisent une définition. Les appels gérés sont des appels directs à arguments nommés. Le code hors section gérée est conservé. Les fonctions Python peuvent contenir des boucles et conditions ordinaires. Les appels positionnels, signatures variadiques, fonctions async et programmes dynamiques arbitraires au niveau du graphe ne sont pas encore représentables. Les nœuds incomplets ou désactivés sont commentés sans effacer leurs connexions.

Un Group Block est un module Python ordinaire :

```python
# graphimo:node
def double(value):
    return value * 2

# graphimo:group
def preprocess(value):
    # graphimo:run
    # graphimo:instance aabbccdd
    doubled = double(value=value)
    pass
    # graphimo:end
    return doubled
```

Le fichier parent peut importer `preprocess` en marquant son import. Les sous-graphes réutilisent les mêmes contrats que le graphe principal. Les nœuds frontière de l'interface ne correspondent pas à des opérations supplémentaires.

## Autres exemples, export et tests

```bash
./launch.command examples/demo.py
./launch.command examples/table_demo.py
./launch.command examples/torch_demo.py
.venv/bin/python -m graphimo_web.new workspace/my_experiment.py
.venv/bin/python -m graphimo_web.export workspace/showcase.py workspace/showcase.ipynb
.venv/bin/python -m pip install -e '.[full,test]'
.venv/bin/python -m playwright install chromium
.venv/bin/python -m pytest -q
```

## Ce qui est présent / ce qui reste à valider

- Core Python : exécution sélective, cache vivant, graphe, ports, instances, états, parallélisme opt-in via subshells IPykernel, historique et restauration des résultats via ArtifactStore. La restauration n'annule pas les effets externes et ne garantit pas la préservation des alias entre objets mutables.
- Group Blocks : édition des scopes et frontières, imbrication, réutilisation et exécution dans le même noyau. Historique par instance externe ; exécution/snapshot indépendant de chaque sous-bloc non terminé. Une modification de groupe recharge le noyau, plutôt que de conserver des références incohérentes.
- MetaBlocks : SDK générique, état opaque versionné, palette, édition d'un graphe PyTorch, sous-groupes issus des templates, paramètres, diagnostics, génération de Python, inspection de modèles vivants, placement et sauvegarde des sorties via le mécanisme de snapshots. Le compilateur, les schémas, le catalogue et les modèles sont repris de la version 0.3.35. Toutes les fonctions historiques de l'add-on (télémétrie avancée, reprise d'optimiseur, interventions TorchLens, migration de poids et création libre de tous les groupes internes PyTorch) ne sont pas encore portées.
- Rendus notebook : MIME PNG/JPEG/GIF/SVG, HTML filtré, Markdown, LaTeX simple via MathText, texte, JSON interactif, Plotly, aperçu Vega statique avec vl-convert, média/PDF, widgets standard ipywidgets (sliders, texte, dropdown, checkbox, boutons, boîtes, onglets, progression, etc.). Les outputs sont bornés et persistés avec les snapshots ; les widgets historiques nécessitent une nouvelle exécution. Le protocole comm a été testé avec un vrai noyau. Le paquet ipywidgets et vl-convert n'étaient pas disponibles dans l'environnement de construction ; leur intégration complète reste à tester sur Mac. RC2 ajoute un hôte AFM AnyWidget et les sorties JavaScript/HTML scriptées. Le gestionnaire complet des extensions AMD/JupyterLab, les widgets composés via `host.getWidget`, les RPC expérimentales et la sémantique complète des modèles Jupyter ne sont pas implémentés. Les contrôles de widget sont envoyés lorsque le noyau est disponible.
- Frontend : HTML/CSS/JS + canvas SVG, sans build. React Flow/Perspective n'ont pas été adoptés car le registre npm n'était pas joignable. Le choix n'affecte pas le Core. Les tests navigateur sont inclus mais le navigateur de construction bloque localhost. Aucune validation visuelle Mac ou MPS n'a été effectuée.
- Les add-ons SSH, MCP, intégration Zeron, annotations dédiées, migration automatique depuis marimo et gestion générale des mutations/alias restent des chantiers séparés. Pas de garantie d'interruption individuelle d'un bloc arbitraire.

Voir `docs/ARCHITECTURE.md` et `docs/VALIDATION.md`. Cette version est destinée à l'évaluation fonctionnelle, pas à une migration immédiate de tes expériences de production.


## RC2 — JavaScript personnalisé

- `application/javascript` et `text/javascript` : exécution dans une vue isolée, avec `element` comme élément DOM natif. HTML avec balises script : bouton d'activation explicite.
- AnyWidget : `_esm`, `_css`, `initialize`, `render`, nettoyage de vue, signal d'abandon, `model.get/set/on/off/save_changes/send`, traits synchronisés, messages `msg:custom` et buffers binaires. L'initialisation est propre à chaque vue ; les vues synchronisent leur état via le même modèle Python.
- **Enable JS (offline)** : CSP sans import HTTPS ni requête réseau normale. **Enable JS + HTTPS** : autorise modules et requêtes HTTPS, avec confirmation. N'autoriser que du code de confiance ; la sandbox limite l'accès à Graphimo mais ne constitue pas un environnement d'exécution de code hostile. Le mode HTTPS peut transmettre les données du widget à des services externes. Le code Python du projet lui-même n'est pas sandboxé.
- Les widgets sont désactivés pendant l'exécution du graphe ; ils ne sont pas automatiquement rejoués dans les snapshots historiques. Limites de 8 Mio par état/message, 32 messages personnalisés conservés. Les mises à jour en arrière-plan sont relevées par le polling lorsque le noyau est libre.
- Les bundles ESM autonomes et les modules HTTPS sont pris en charge par le code de l'hôte. Les imports npm nus, les modules AMD/RequireJS classiques, les bibliothèques nécessitant les globals de JupyterLab, les inline event handlers HTML et les protocoles AFM avancés ne sont pas universellement pris en charge.
- Pour retrouver le nouveau showcase si tu as réutilisé le dossier RC1, crée un autre dossier : `python -m graphimo_web.showcase workspace-rc2` puis `./launch.command workspace-rc2/showcase.py`. Ne supprime pas ton ancien projet.

Tests : `python -m pytest -q tests/test_custom_widgets.py`. Le test AnyWidget réel exige `anywidget` et `ipywidgets` ; le test navigateur exige Playwright (`pip install -e '.[test]'`, `python -m playwright install chromium`).
