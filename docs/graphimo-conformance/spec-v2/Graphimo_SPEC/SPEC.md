# Graphimo — Spécification fonctionnelle et visuelle

**Contrat d'implémentation et de validation — révision 2**  
**Destinataire :** Codex et agent de vérification indépendant.  
**Périmètre :** évolution des nodes, affichages, composition visuelle et propagation cyclique.  
**Statut :** exigences de produit consolidées ; décisions techniques laissées à l'implémentation sauf lorsqu'elles affectent les comportements observables.

## 0. Lecture du contrat

Ce document complète la spécification historique `Graphimo_CODEX_IMPLEMENTATION.md` (branche `sb/graphimo-new` : https://github.com/SorbetUP/graphimo/blob/sb/graphimo-new/Graphimo_CODEX_IMPLEMENTATION.md). Il prime sur celle-ci dans son périmètre, notamment concernant l'exécution cyclique, les sorties graphiques et la composition des blocs. Il ne prescrit ni le retour à marimo, ni une migration de framework. Inspecter le checkout réellement utilisé avant toute modification. Préserver les fonctionnalités déjà présentes qui ne sont pas explicitement remplacées.

- **DOIT** : exigence obligatoire, vérifiable par le test associé.
- **DEVRAIT** : direction préférée ; une alternative est acceptable si elle préserve l'expérience et les invariants, avec justification.
- **À CALIBRER** : choix technique non imposé ; le développeur et le vérificateur documentent le choix et la preuve.

L'objectif est la conformité de toutes les exigences obligatoires et la fidélité aux références visuelles, pas une ressemblance superficielle ni un pourcentage inventé. Les maquettes SVG sont des références fonctionnelles et visuelles, pas des captures de l'application existante. Les contenus scientifiques y sont fictifs.

## 1. Vision et invariants

Graphimo est un environnement visuel généraliste pour Python : ML, recherche, instrumentation, acquisition de données, simulation, jeux et autres usages. Il ne crée pas une bibliothèque scientifique ou graphique propriétaire. Il compose des fonctions, exécute leur code, transmet leurs résultats et héberge leurs affichages.

**G01 — Python-first.** Le fichier Python demeure la source de vérité pour les fonctions, les appels et leur logique. Un `@node` ordinaire doit rester appelable comme une fonction ordinaire ; le décorateur ne doit pas transformer la fonction en un objet dépendant d'un ordonnanceur graphique. Les paramètres suivent la signature, les sorties le contrat de retour. Les fonctions doivent rester lisibles et exécutables sans l'interface Graphimo. Une dépendance standard ou tierce explicitement importée (p. ex. IPython, ipywidgets) reste acceptable. Si un programme interactif nécessite un cycle d'événements ou un frontend de widgets, l'export doit déclarer honnêtement ce prérequis, et ne pas prétendre qu'un script batch seul reproduit l'interactivité.

**G02 — Réutilisation.** Une définition peut avoir plusieurs instances indépendantes, avec identifiants stables et paramètres distincts. Aucune duplication de fonction ni d'objet Python volumineux uniquement pour l'affichage.

**G03 — Séparation.** Les valeurs de calcul, les événements d'affichage, les logs et la disposition graphique sont des concepts distincts. Déplacer, redimensionner ou replier un affichage ne modifie pas les appels Python et ne déclenche pas de calcul.

**G04 — Simplicité.** Une seule enveloppe de node et un seul modèle de disposition réutilisé à tous les niveaux. Aucun type de bloc spécialisé par bibliothèque de graphiques. Conserver les mécanismes existants fiables et éviter une seconde architecture parallèle. Les bibliothèques d'UI et de rendu ne sont pas prescrites.

## 2. Contrat des nodes

```python
from graphimo import node

@node
def normalize(data, mean: float = 0.0, std: float = 1.0):
    normalized = (data - mean) / std
    return normalized
```

**N01.** Entrées dans l'ordre de la signature ; valeurs locales ou connexions. Les sorties suivent la structure de retour stable. Un tuple de plusieurs sorties expose ses positions selon le contrat historique ; un objet, une liste ou un dictionnaire unique ne sont pas arbitrairement éclatés. Une connexion remplace la source locale, et la déconnexion rétablit le dernier littéral/default selon le contrat existant.

**N02.** Les valeurs Python effectives circulent entre les nodes ; un aperçu textuel, une représentation MIME ou un identifiant graphique n'est jamais utilisé à leur place. Les types complets, expressions de retour, shapes, dtype et previews restent inspectables. Préférer un label lisible à une chaîne de type tronquée affichée en permanence. Les annotations aident l'inspection sans être obligatoires.

**N03.** Identifiants d'instance et de ports stables, distincts des noms affichés. Modifier une disposition ou renommer un label ne détruit pas les connexions existantes. La source Python doit refléter les liaisons et les littéraux ordinaires, conformément au contrat de génération existant.

## 3. Propagation des valeurs et cycles

![Cycle de deux contrôles indépendants](figures/02-cycle.svg)

### 3.1 La décision centrale de l'utilisateur

**R01.** Un slider A et un slider B peuvent être deux nodes indépendants, chacun avec une entrée `value` et une sortie `value`. Connecter `A.out → B.in` et `B.out → A.in` crée deux connexions ordinaires de données. Il ne s'agit pas de fusionner les widgets dans un état partagé, de créer un binding global ni de réserver les boucles à une catégorie spéciale de lien.

Un changement utilisateur dans A produit une nouvelle valeur en sortie. Elle atteint l'entrée de B, ce qui déclenche B si ses entrées effectives ont changé. B actualise son contrôle et publie sa sortie. La valeur retourne à A. A peut devoir s'exécuter une fois si sa dernière entrée traitée différait ; dès lors qu'un node a déjà traité les mêmes entrées effectives, il n'est pas réexécuté automatiquement. La propagation converge. Une modification utilisateur de B suit le chemin inverse. Un troisième node connecté peut afficher une image correspondant à la valeur propagée.

**R02.** La réactivité repose sur le changement des entrées effectives, non sur la seule réception d'un événement ou l'identité de son émetteur. Comparer le vecteur complet des entrées résolues à celui de la dernière exécution réussie pour l'instance et la version de code/configuration concernées. Si rien n'a changé, ignorer le déclenchement automatique. Si une entrée change, le node éligible s'exécute. Ne pas confondre le dernier vecteur traité avec une table globale de toutes les valeurs déjà rencontrées : A→B→A est une modification réelle.

### 3.2 Publication des sorties interactives

**R03.** Le moteur doit distinguer une exécution ponctuelle d'une publication issue d'un contrôle vivant. Un `return slider.value` seul ne peut pas se modifier après la fin de la fonction. Il faut relier les changements de valeur d'un widget vivant à la publication de la sortie de l'instance, sans obliger chaque utilisateur à écrire un framework Graphimo. Le mécanisme concret est à calibrer, par les protocoles/callbacks existants ou une extension générique mince. Ne pas supposer que tout objet Python est observable. Une entrée reçue actualise le contrôle existant ou préserve sa continuité observable, sans multiplier les abonnements ni recréer systématiquement le widget. Un événement utilisateur reste recevable même si les entrées sont inchangées. Le mécanisme doit être démontré avec deux véritables widgets et un troisième node consommateur, pas avec un état React global de démonstration.

### 3.3 Sémantique minimale du moteur

**R04.** Pour chaque instance, conserver au minimum le dernier vecteur d'entrées effectivement traité avec succès, la version de la définition et les sorties publiées. Lorsque plusieurs entrées arrivent, résoudre un instantané cohérent du vecteur et coalescer les déclenchements redondants. Un node n'est pas réentrant par défaut. Une nouvelle valeur arrivée pendant son exécution reste en attente et est traitée selon la politique d'exécution ; ne jamais écraser silencieusement le résultat le plus récent par une exécution obsolète. La coalescence est appropriée pour un slider, mais pas pour une acquisition où chaque échantillon compte : les flux sans perte doivent avoir une politique de file/backpressure explicite.

```text
on_input_change(node):
    if node.disabled or required_inputs_missing(node): return
    inputs = resolve_inputs(node)
    if node.manual: mark_stale(node); return
    if same_effective_inputs(inputs, last_successful_inputs(node))
       and same_definition_and_configuration(node):
        return
    enqueue_or_coalesce(node, inputs)

on_success(node, executed_inputs, returned_values):
    remember_successful_inputs(node, executed_inputs)
    publish_values(node, returned_values)
    notify_consumers_of_changed_outputs(node)

on_widget_user_event(node, changed_value):
    publish_interactive_output(node, changed_value)
    notify_consumers_of_changed_outputs(node)
```

Ce pseudocode définit des comportements, pas une API interne imposée. L'échec d'une exécution ne marque pas les entrées comme traitées avec succès. Une action explicite Run doit pouvoir contourner la déduplication ; la propagation en aval reste soumise à la règle de changement. Une modification de code, un reset du kernel ou une invalidation explicite ne doivent pas être ignorés parce que les entrées sont identiques.

### 3.4 Égalité des valeurs Python — point à calibrer

**R05.** Ne pas appliquer naïvement `a == b` à tous les objets Python. NumPy et PyTorch peuvent retourner un tableau de booléens ; les objets mutables peuvent changer tout en gardant la même identité ; une comparaison ou copie GPU peut être coûteuse ; certains objets n'ont pas d'égalité fiable.

Exigences minimales :
- Scalaires, chaînes, booléens, `None` : égalité de valeur déterministe, avec convention explicite pour NaN et types incompatibles.
- Tuples/listes/dictionnaires simples : comparaison structurelle si sûre et de coût borné ; ne pas confondre un conteneur muté avec son ancien état.
- Tableaux et tenseurs : stratégie testée et documentée (versions fiables, snapshots/fingerprints ciblés ou comparaison adaptée) ; pas de transfert GPU/CPU massif ou de hachage intégral à chaque déplacement d'un slider.
- Objets opaques ou mutables sans signal fiable : traiter comme potentiellement modifiés ou utiliser un mécanisme d'invalidation explicite ; ne jamais prétendre avoir prouvé l'égalité en utilisant seulement l'identité ou le `repr`.
- Les comparaisons incertaines doivent être observables pour le diagnostic.

Le vérificateur doit couvrir les mutations en place et un objet dont `__eq__` lève une exception. Une politique conservatrice peut occasionner des exécutions supplémentaires, mais ne doit pas masquer un changement réel.

### 3.5 Cycles : convergence, démarrage et liberté d’exécution

**R06.** Un cycle convergent se stabilise sans intervention humaine et le moteur redevient inactif. Les deux sliders peuvent être initialisés par des valeurs explicites/defaults ; la règle de démarrage et l'ordre déterministe d'application doivent être documentés. Une boucle sans valeur initiale requise reste bloquée avec un diagnostic actionnable, sans inventer des données. Ne pas exiger une catégorie spéciale de connexion pour initialiser un cycle.

**R07.** Les cycles non convergents sont autorisés et relèvent de la responsabilité du programmeur, comme une boucle infinie en Python. Si les entrées effectives continuent de changer, la propagation continue selon les règles ordinaires R02–R04, même indéfiniment (par exemple `A(x)=x+1`, `B(x)=x+1` ou une oscillation). Graphimo ne doit introduire aucun mécanisme spécifique de détection de non-convergence ou d’oscillation, aucun plafond automatique d’itérations, de durée ou de cascade, aucune suspension, interdiction ou demande d’autorisation déclenchée par le caractère cyclique du graphe. Les commandes ordinaires de contrôle d’exécution restent disponibles ; aucun mécanisme spécial n’est requis pour les cycles. La déduplication porte uniquement sur les entrées effectives de la dernière exécution réussie, et non sur les valeurs rencontrées dans tout l’historique.

**R08.** Conserver l'exécution manuelle pour les opérations coûteuses ou à effets de bord. Une variation d'entrée marque ces nodes stale sans lancer automatiquement un entraînement, un actionneur ou une écriture destructive. Ne jamais rendre automatiquement réactifs des nodes existants sans vérifier leur politique. Les contrôles et les calculs légers peuvent être explicitement réactifs. L'utilisateur garde le contrôle du lancement, de l'arrêt et de la reprise.

### 3.6 Scénario de référence obligatoire

Initialiser A=B=42 et un consommateur `render_image(value)` avec 42. A et B sont des instances indépendantes. Déplacer A vers 61, attendre la stabilisation : A, B et le rendu courant valent 61. Déplacer B vers 27 : A, B et le rendu valent 27. Republier 27 sans changement : aucun node de calcul ne repart. Modifier rapidement les contrôles : état final conforme au dernier événement accepté selon l'ordre documenté. Vérifier séparément qu'un cycle non convergent continue de propager ses valeurs sans intervention de Graphimo ni autorisation supplémentaire ; le banc de test observe un préfixe fini puis termine lui-même son exécution, sans ajouter de limite au moteur. Tester également l'absence de valeur initiale, une erreur, une exécution manuelle et la mutation d'un tableau. Les traces doivent montrer les valeurs propagées et les exécutions réelles, pas seulement la cohérence des sliders affichés.

## 4. Affichages Python

**D01.** L'ambition est la parité avec les sorties affichables dans un notebook Jupyter de référence, dans un environnement comparable et avec les extensions requises. Ne pas introduire d'API graphique Graphimo obligatoire, ni une collection de renderers spécifiques au ML. La bibliothèque qui produit le contenu est un détail tant qu'elle respecte le contrat d'affichage pris en charge. La parité absolue avec toutes les extensions Jupyter, toutes les fenêtres natives et toutes les bibliothèques futures n'est pas prouvable par une suite finie ; mesurer le périmètre concret et signaler explicitement les formats non supportés.

**D02.** Distinguer `return`, `display()` et les logs. Les retours alimentent les ports. Les affichages explicites et implicites du backend d'exécution alimentent les surfaces graphiques. Une fonction peut retourner un modèle et afficher plusieurs courbes, ou afficher sans retourner de valeur. Une éventuelle prévisualisation d'un retour ne doit pas dupliquer une figure déjà produite par l'exécution. Ne pas ajouter automatiquement une carte "Output" pour chaque retour.

**D03.** Respecter la séquence des événements d'exécution, notamment les événements équivalents à `display_data`, `update_display_data`, `execute_result`, `clear_output(wait=...)`, `stream`, `error` et les communications de widgets. Un `display_id` permet des mises à jour d'un affichage existant ; il peut cibler plusieurs vues si le protocole le prévoit. Ne pas assimiler un bundle MIME à plusieurs affichages : les MIME d'un même bundle sont des représentations alternatives d'un seul résultat. Rendre un format adapté et conserver un fallback honnête.

**D04.** Une courbe live actualise le contenu, pas le layout. `clear_output(wait=True)` conserve la vue précédente jusqu'au prochain affichage effectif ; `wait=False` efface selon la portée de l'événement. Préserver le comportement du backend, y compris si plusieurs affichages doivent être effacés, et conserver les panneaux réservés. Ne pas accumuler indéfiniment des images remplaçables. Un affichage explicitement append reste distinct. L'application doit rester manipulable pendant l'exécution.

**D05.** Identité persistante des emplacements : clé stable d'affichage explicite quand disponible ; sinon association prudente par instance, ordinal et contexte compatible. Séparer identité du panneau, identité du display courant, identifiant d'exécution et contenu. Les `display_id` générés peuvent changer au prochain run. L'ordre seul n'est pas une garantie de correspondance : en cas de réordonnancement ambigu, conserver le layout et proposer une réassociation plutôt que déplacer/supprimer silencieusement les panneaux. Les nouveaux affichages rejoignent un emplacement disponible ou les onglets ; une sortie manquante conserve son emplacement vide ou son résultat précédent identifié comme ancien.

**D06.** Les widgets interactifs doivent rester fonctionnels lorsque leur panneau est redimensionné, déplacé, changé d'onglet, replié ou exposé dans un Group Block. Préserver l'état du modèle et la communication avec le kernel ; ne pas réexécuter la fonction pour recréer sa vue. Respecter les restrictions de sécurité du rendu HTML/JS et les autorisations du projet ; une sortie non fiable n'obtient pas implicitement l'accès au host. Les fenêtres natives non intégrables peuvent rester externes.

**D07.** Texte : stdout/stderr, logs et avertissements vers un journal accessible par instance et exécution. `display("texte")`, Markdown, LaTeX, HTML et autres contenus explicitement destinés à être lus sont affichables sur le canvas. Une chaîne retournée est d'abord une donnée de port. L'utilisateur peut exposer un panneau de logs sur le canvas s'il le souhaite. Le journal enregistre également les événements d'affichage ou références d'artefacts utiles, sans dupliquer de gros contenus binaires. Une exception laisse une indication discrète mais immédiatement visible sur le node et un diagnostic détaillé dans les logs.

![Identité des affichages et mise à jour](figures/04-display-lifecycle.svg)

## 5. Design des nodes : référence normative

![Référence esthétique sélectionnée par l'utilisateur](figures/reference-utilisateur.png)

La référence ci-dessus est l'intention esthétique : sobriété, surfaces simples, peu de chrome, typographie claire, connexions fines, résultats généreux. Les SVG suivants précisent la structure cible, sans reprendre les erreurs de topologie présentes dans l'illustration initiale.

![Nodes et composition sur canvas](figures/01-canvas.svg)

**V01.** Un node comprend : un titre (nom de fonction ou label autorisé), une zone de ports lorsque nécessaire et une surface de contenu optionnelle. Les ports sont alignés à gauche (entrées) et à droite (sorties), ancrés à leur ligne. Ne pas inventer des ports décoratifs ni confondre une entrée avec un événement visuel. Le node se dimensionne à son contenu et reste librement redimensionnable. Les nodes sans affichage restent compacts ; les visualisations peuvent occuper toute la largeur. Pas de boîte imbriquée "Output" avec marges excessives.

**V02.** Supprimer du repos visuel : compteurs de ports, statut `Valid`, point vert permanent, durée d'exécution, badge générique, menu `…` permanent, séparateurs ou headers redondants. Les commandes et détails techniques se trouvent au survol, dans le menu contextuel ou l'inspecteur. Aucun pied de bloc obligatoire. Un état actif peut être indiqué par une bordure discrète ; une erreur ou une donnée ancienne doit rester identifiable (ne pas dépendre exclusivement de la couleur). Les progrès ne sont affichés que s'ils sont réellement produits/connus, jamais inventés.

**V03.** Échelle de référence à zoom 100 % : titres ~14–15 px semi-gras, labels ~12–13 px, secondaires ~11–12 px ; rayon ~8 px ; bordure ~1 px ; espacements 8–12 px ; ports ~8–10 px de diamètre avec hitbox confortable ; fond sombre neutre `#202024`, surface `#2D2E33`, bordure `#4E4F58`, texte `#E8E8EE`, secondaire `#AEB0BA`, accent `#AD98E4`. Ces tokens sont des cibles visuelles (tolérance de rendu raisonnable), pas une obligation de changer le moteur de thème. Le thème clair doit offrir la même hiérarchie. Les visualisations gardent leurs propres couleurs, fonds et proportions : Graphimo ne recolore pas arbitrairement un graphique tiers.

**V04.** L'utilisateur peut interagir avec le contenu sans déplacer le bloc : slider, sélection de texte, zoom d'une figure, rotation d'une scène ou clic dans un tableau. Le titre/bordure ou la poignée prévue servent au drag du node ; la surface interne sert au widget. Le zoom/pan du canvas ne doit pas capter les gestes explicitement consommés par le contenu. Les séparateurs de docking ont leur propre hitbox. Vérifier au clavier et à plusieurs zooms. Les labels tronqués restent accessibles au survol/inspecteur. Ne pas faire bouger les anchors des ports lors d'une actualisation graphique interne.

**V05.** En vue éloignée, le moteur peut alléger le rendu (miniature, rendu suspendu hors écran) sans perdre les modèles/widgets, la topologie ni l'état. Ne pas imposer de recalcul pour réafficher un node. Les choix de virtualisation et de zoom sémantique restent techniques.

## 6. Disposition unique : onglets et divisions récursives

![Disposition par défaut et glisser-déposer](figures/03-docking.svg)

**L01.** Première exécution : un affichage occupe toute la surface ; aucune barre d'onglets pour un seul affichage. Plusieurs affichages se présentent par défaut dans des onglets sobres, avec libellés lisibles (nom explicite ou ordinal neutre). Pas de footer "2 outputs". Les onglets ne sont pas une deuxième zone de commandes permanentes.

**L02.** L'utilisateur peut déposer un affichage au centre d'un panneau pour le joindre comme onglet, ou sur ses bords gauche/droite/haut/bas pour diviser le panneau. Le résultat est une grille récursive de panneaux, sans chevauchement ni cellules fixes. Chaque séparation est redimensionnable. Une division peut être divisée à nouveau. Le drag affiche une cible discrète ; une annulation ne modifie rien. Quand un panneau devient vide, l'espace est récupéré, sauf emplacement réservé pour un affichage temporairement absent.

**L03.** Le contenu doit remplir l'espace utile selon son propre mode de rendu : responsive lorsqu'il le supporte, sinon contain/scroll avec accès à la taille originale. Aucun écrasement de l'aspect ratio des images. Le bloc entier et ses divisions doivent rester redimensionnables avec des dimensions minimales raisonnables. Une visualisation n'est pas recadrée silencieusement pour remplir une case.

**L04.** Après une première exécution, l'utilisateur organise les affichages. Les emplacements, ratios, onglet sélectionné, ordre et associations persistent après réexécution, sauvegarde et réouverture. Ce layout est une métadonnée de présentation, pas une modification de la fonction. Une mise à jour de contenu n'altère ni l'arbre de docking ni les positions du canvas. Aucun calcul au drag, resize ou changement d'onglet.

**L05.** Une seule primitive de disposition pour Node, Group Block et MetaBlock. Exemple de représentation conceptuelle (le format concret existant peut être conservé) :

```json
{
  "kind": "split", "axis": "vertical", "ratio": 0.72,
  "children": [
    {"kind": "tabs", "items": ["image"], "active": "image"},
    {"kind": "split", "axis": "horizontal", "ratio": 0.5,
      "children": [
        {"kind": "tabs", "items": ["slice"]},
        {"kind": "tabs", "items": ["contrast"]}
      ]}
  ]
}
```

## 7. Group Blocks et MetaBlocks

![Composition des affichages d'un groupe](figures/05-group.svg)

**B01.** Le Group Block reste un sous-graphe de nodes ordinaires. L'utilisateur choisit quels affichages internes exposer dans le bloc parent, puis les organise avec le même docking. Les contrôles exposés manipulent les véritables instances internes. Ils ne sont ni des copies déconnectées ni des fonctions relancées lors du changement de présentation.

**B02.** Les ports externes du groupe sont son contrat fonctionnel ; exposer un affichage interne ne crée pas automatiquement un nouveau port de données. Entrer dans le groupe permet de retrouver son graphe et de modifier ses connexions. La présentation extérieure peut être une interface compacte avec image principale et deux sliders, sans afficher tous les nodes internes.

**B03.** Un MetaBlock reste une extension spécialisée selon la spec historique. Il peut présenter plusieurs contenus en utilisant la même primitive de layout. Ne pas imposer un MetaBlock pour construire un simple dashboard à partir de nodes Python. Préserver le support des extensions déjà existantes ; ne pas créer un système de plugins parallèle pour le docking.

## 8. Parcours de référence et critères de conformité

Les tests doivent être exécutables sur l'application réelle, avec le backend réel et de véritables bibliothèques Python. Une maquette statique ne prouve aucune interaction. Le fichier `ACCEPTANCE.md` fournit la matrice minimale et les preuves attendues. Compléter cette matrice à partir du dépôt, sans supprimer ni affaiblir les exigences.

Les tests de rendu doivent couvrir au minimum un node compact, un node à image, plusieurs affichages, une image avec deux contrôles groupés, un graphe dense et un cycle. Captures à zoom 100 %, 75 % et 150 %, au moins deux tailles de viewport, thème sombre et clair si supporté. Comparer les captures aux SVG et à la référence utilisateur : vérifier proportions, alignements, lisibilité, absence de chrome redondant, contenu non rogné et ports corrects. Les différences dues au moteur de rendu des contenus scientifiques sont acceptables si l'enveloppe et le comportement respectent la spec.

## 9. Mise en œuvre et livraison

Suivre `CODEX_PROMPT.md` et `ACCEPTANCE.md`. Les tests et preuves de chaque itération doivent être conservés dans le dépôt. La mention « 100 % » désigne toutes les exigences obligatoires satisfaites et vérifiées, sans blocker ni régression connue, et non une garantie universelle sur toutes les bibliothèques Python ou une égalité pixel par pixel entre deux moteurs différents. Les tests non exécutés, ignorés, bloqués ou les exigences partiellement démontrées ne sont pas des passes.

**Choix non explicitement fixés par l'utilisateur :** règles de démarrage des cycles, comparateurs de valeurs complexes, modalités d'invalidation, stratégie de remontée des événements de widgets et clés de rapprochement inter-runs. Les choix techniques ci-dessus doivent être documentés et justifiés. La liberté d'exécution des cycles, y compris non convergents, est une décision explicite de l'utilisateur et ne doit pas être remise en question pendant l'implémentation. Aucun choix de bibliothèque d'interface ou de visualisation n'est imposé.
