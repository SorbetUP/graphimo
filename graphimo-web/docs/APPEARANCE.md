# RC5 — Portage de l'apparence native

Référence : `graphimo-0.3.35-source.zip`, commit
`93c2eb74518478db27dd15a0f5dfb7f8af8ed451`.

## Correspondances avec le code de référence

| Source Luau | Web RC5 |
|---|---|
| `plugin/init.luau`, carte et page canvas | `app.js`, `index.html`, `style.css` |
| `plugin/theme.luau`, `page_surface.luau` | Tokens CSS, capsules flottantes, tiroirs |
| `plugin/canvas.luau` | Largeur 260, en-tête 64, rangées 22, grille 30 ajustée au zoom, ports ronds, courbes cubiques et flèches |
| `plugin/logo.luau`, `graphimo.svg` | Logo et tracés SVG originaux, sprite local `icons.svg` |
| `plugin/library_panel.luau` | Bibliothèque à droite, fermée par défaut, catégories Nodes / Controls / Groups / MetaBlocks / Presets / Artifacts |
| `plugin/output_preview.luau`, `output_view.luau` | Aperçu dans le bloc et agrandissement ; conservation du moteur MIME RC3 |

Le canvas occupe tout l'espace. Les fonctions de sélection, déplacement, ajout,
bibliothèque et menu sont au centre en bas ; zoom/fit à gauche et terminal à droite.
Les petits indicateurs de projet et d'exécution n'occupent pas une barre pleine largeur.
Les blocs possèdent une bande de rôle, une icône et un statut compact ; sur sélection
ou survol, les commandes d'exécution, inspection et suppression sont accessibles.
Les entrées et sorties sont alignées sur les mêmes rangées. Le code est dans un
panneau à droite, sans imposer de modal au canvas.

Les MetaBlocks réutilisent les mêmes dimensions et la même palette visuelle :
palette de couches et inspecteur escamotables, outils flottants, retour au graphe
et commandes de matérialisation. Les coordonnées enregistrées par RC3 restent
inchangées ; certaines couches très rapprochées peuvent nécessiter un déplacement.

Les thèmes clair/sombre reprennent les couleurs connues du `graphimo/workbench/workbench.css` de la version 0.3.35 (accent bleu `#3f6fd1` / `#81a9ff`, fond clair `#f7f9fc`, fond sombre `#11151c`). Les tokens Zeron résolus ne figurent pas dans l’archive native : les couleurs et rayons restants sont des approximations. Les tracés SVG Graphimo d'origine
sont repris, tandis que les icônes de commandes génériques sont redessinées.
Ce portage ne prétend pas à une identité pixel par pixel sans exécution comparative.

## Changements spécifiques RC5

- Capsules et panneaux translucides (`--glass` et `backdrop-filter`), bibliothèque / inspecteur / logs bord à bord sur la droite. Les commandes principales restent accessibles à gauche du tiroir sur ordinateur. Pas de flou individuel coûteux sur chaque carte du graphe.
- Sous-titre des cartes : nombre d’entrées et de sorties. Les ports reliés montrent la description de la sortie amont (`runtime.ports`), jamais son identifiant Python généré. Aperçus rafraîchis si la source change, suppression lorsqu’elle n’est plus valide. Les scalaires exposent leur valeur, les tenseurs leur type et leur forme, les autres objets leur description disponible. Aucun nouveau calcul ni extraction de données dans le kernel.
- Ports par défaut creux et ports liés pleins ; tracés cubiques, halo et flèche mutualisés entre canvas et MetaBlock.
- Sélecteur SVG MetaBlock limité à `#meta-edges` : les glyphes ne sont plus soumis au positionnement absolu de la couche des connexions.
- Les widgets, tables, images et autres sorties MIME conservent leurs renderers existants ; le sandbox et le protocole de communication ne sont pas modifiés.

## Utilisation

- V : sélection ; H : déplacement du canvas ; A : bibliothèque ; B : ajout.
- Entrée : inspecteur du bloc sélectionné ; double-clic : inspecteur ou sous-graphe.
- Shift+1 : ajustement de la vue ; Shift+2 : zoom 100 % ; Échap : fermer/annuler.
- More actions : fichier Python, rechargement, paramètres, grille, thème système/clair/sombre.
- Controls : définitions contenant ipywidgets/AnyWidget et modèles de fonctions Python
  éditables. Enregistrer le modèle puis ajouter l'instance depuis la bibliothèque.
- Artifacts : accès aux snapshots des blocs ; Presets : création d'un MetaBlock à
  partir des templates installés. Il ne s'agit pas encore du catalogue complet natif.

## Périmètre et maintenance

Pas de nouvelle dépendance. Le code Python du runtime, le scheduler, l'ArtifactStore,
les API, les mécanismes de sécurité et les renderers JavaScript de RC3 sont inchangés.
Seul le numéro de version Python a changé. La logique de présentation est concentrée
dans `appearance.js`, `style.css`, `outputs.css`, et les vues existantes.

Les actions disponibles dans RC3 ont été conservées. Les fonctions natives qui ne
sont pas présentes dans RC3 (par exemple l'annulation/rétablissement général des
modifications du graphe racine, le catalogue complet d'artifacts/presets, les fonctions
avancées de l'ancien add-on) ne sont pas simulées par des boutons inertes. Undo/redo
reste disponible dans le MetaBlock où l'API existe. Le menu natif de Zeron n'est pas
repris en tant que dépendance.

## Validation

Voir `VALIDATION.md` pour les résultats RC5. Les tests de contrat frontend et des helpers JavaScript ont été exécutés. `tests/test_visual_browser.py` fournit un parcours visuel Chromium à API simulée ; `tests/test_browser.py` teste le vrai serveur et le kernel. La politique de navigation Chromium de l’environnement bloque ces deux parcours. Aucun rendu visuel réel ni test macOS n’est certifié.
