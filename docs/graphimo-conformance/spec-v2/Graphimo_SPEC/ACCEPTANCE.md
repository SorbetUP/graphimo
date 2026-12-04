# Matrice de conformité — Graphimo

Chaque ligne est un gate obligatoire, avec sous-critères issus de SPEC.md. État initial : **NOT_RUN** (aucun test sur Graphimo n'a été exécuté lors de la rédaction). L'agent vérificateur reporte l'état réel et les preuves, y compris les révisions et commandes. Les captures ne remplacent pas les tests de comportement.

| ID | Parcours / résultat attendu | Preuve minimale | État |
|---|---|---|---|
| G01 | Une fonction `@node` reste appelable hors UI ; export Python lisible et prérequis interactifs explicites | Test script autonome et inspection de source | NOT_RUN |
| G02 | Deux instances d'une fonction, paramètres et sorties indépendants, pas de copie graphique d'objet lourd | Test identité/instances et profil mémoire ciblé | NOT_RUN |
| G03 | Drag, resize, changement d'onglet ne modifient pas le code et n'exécutent aucun node | Diff source + compteurs réels | NOT_RUN |
| G04 | Enveloppe/layout partagés, pas de renderers métier obligatoires ni de régression existante | Revue architecture et suite existante | NOT_RUN |
| N01 | Ordre signature, connexion/littéral/default, tuples stables, dictionnaire unique | Tests source, ports et reconnexion | NOT_RUN |
| N02 | Objet Python effectif transmis, type/shape/expression inspectables | Test objet réel + capture inspecteur | NOT_RUN |
| N03 | Identité stable des ports/instances malgré changement de label/layout | Sauvegarde/réouverture et diff | NOT_RUN |
| R01 | A↔B deux liens de données ordinaires ; A 42→61, B 61→27, consommateur actualisé dans les deux sens | E2E widgets réels + traces A/B/consommateur | NOT_RUN |
| R02 | Répéter vecteur identique : zéro réexécution automatique ; retour A→B→A traité ; changement d'un seul input déclenche | Compteurs réels et traces vecteurs | NOT_RUN |
| R03 | Événement d'un widget vivant publie sa sortie sans réexécution artificielle ; entrée reçue actualise le contrôle ; abonnements stables | E2E + test callbacks et identité modèle | NOT_RUN |
| R04 | Plusieurs inputs, changement pendant run, coalescence slider, politique de flux sans perte, erreur non mémorisée comme succès, Run forcé | Tests déterministes, traces et politique de file documentée | NOT_RUN |
| R05 | Scalaires/NaN, tableaux, tenseurs si disponibles, mutation in-place, `__eq__` ambigu ou exception, objet opaque | Tests réels + justification coût et limite | NOT_RUN |
| R06 | Cycle convergent devient idle ; démarrage déterministe ; absence de seed donne diagnostic | Trace d'exécution et test blocage | NOT_RUN |
| R07 | Cycle divergent et oscillant continuent tant que les entrées changent ; aucun plafond, arrêt automatique, détection de non-convergence ni autorisation spécifique aux cycles | Trace d’un préfixe fini interrompu par le banc de test + revue du moteur confirmant l’absence de garde-fou spécifique | NOT_RUN |
| R08 | Node manuel coûteux/effets de bord ne s'exécute pas sur changement d'entrée ; stale et Run explicite | Test compteurs et état UI | NOT_RUN |
| D01 | Parité sur corpus concret Jupyter ; formats non supportés signalés ; aucune API propriétaire requise pour le corpus | Rapport comparatif et captures de référence | NOT_RUN |
| D02 | Retour modèle/metrics + plusieurs displays + print ; ports distincts ; pas de doublon MIME/figure | E2E kernel réel et nombre d'affichages | NOT_RUN |
| D03 | Messages display/update/clear/result/stream/error/comm traités ; bundle MIME = un display | Traces du backend et tests intégration | NOT_RUN |
| D04 | Courbe live via update et clear(wait=True/False), append distinct ; layout stable ; pas d'accumulation | Vidéo/captures, traces, mesure mémoire | NOT_RUN |
| D05 | Identités sur rerun ; ordre modifié, sortie manquante/nouvelle, identifiants explicites ; ambiguïté signalée | E2E plusieurs runs et diff layout | NOT_RUN |
| D06 | Widget conserve état et callback après drag, resize, onglet, repliement, groupe ; rendu non fiable isolé | E2E widget réel + tests sécurité | NOT_RUN |
| D07 | stdout/stderr/logs/warnings hors canvas ; display texte/Markdown présent ; logs optionnels ; erreur visible | E2E + captures et journal | NOT_RUN |
| V01 | Shell minimal, ports alignés, résultat pleine surface, calcul compact | Captures et revue SVG 01/05 | NOT_RUN |
| V02 | Aucun chrome interdit au repos ; commandes accessibles ; état actif/erreur/stale honnêtes | Captures idle/running/error/stale et interactions | NOT_RUN |
| V03 | Hiérarchie typographique, proportions, contrastes, contenu tiers respecté | Captures comparées, thème clair si présent | NOT_RUN |
| V04 | Interaction widget/table/figure sans drag ni zoom canvas parasite ; anchors stables ; clavier | E2E à 75/100/150 % | NOT_RUN |
| V05 | Sortie hors écran puis retour sans recalcul ni perte d'état | Compteurs, trace et mesure de rendu | NOT_RUN |
| L01 | Un display sans onglet ; plusieurs displays en onglets ; aucune déco redondante | Capture première exécution | NOT_RUN |
| L02 | Drop centre et quatre bords, split imbriqué, resize, annulation et suppression | E2E glisser-déposer réel + modèle layout | NOT_RUN |
| L03 | Contenu responsive ou scroll/contain ; pas de déformation/rognage silencieux | Captures deux viewports et resize | NOT_RUN |
| L04 | Disposition, ratios, onglet et emplacements persistent après run/save/reopen ; zéro calcul lors d'édition | E2E + traces/diff | NOT_RUN |
| L05 | Primitive de docking partagée Node/Group/MetaBlock | Revue code + tests de chaque hôte | NOT_RUN |
| B01 | Exposer une image et deux sliders internes ; interaction sur le parent atteint les instances originales | E2E réel + identité/compteurs | NOT_RUN |
| B02 | Ports externes distincts des displays, ouvrir le groupe et éditer son graphe | E2E navigation et connexions | NOT_RUN |
| B03 | MetaBlock existant conserve comportement, même primitive de présentation ; groupe ordinaire suffit au dashboard | Revue code et test extension réelle | NOT_RUN |

## Corpus minimum de compatibilité affichage

Exécuter des exemples identiques dans un environnement Jupyter de référence et Graphimo : texte/Markdown/LaTeX, HTML, PNG/JPEG/SVG, DataFrame, figure Matplotlib, figure Plotly interactive, JSON, audio/vidéo si le backend de référence le supporte, ipywidgets (slider, boîte composée, callback), anywidget, un objet personnalisé `_repr_mimebundle_`, plusieurs displays, update_display_data, clear_output avec les deux valeurs de wait, tqdm ou une progression live. Ajouter au moins un affichage issu d'une bibliothèque scientifique autre que ML, par exemple géométrie ou acquisition simulée. Épingler les versions réellement testées. Ne pas déclarer un format PASS s'il est seulement remplacé par `repr` ou une image statique alors que le cas de référence est interactif. Les extensions supplémentaires et environnements non testés restent explicitement hors preuve.

## Critères visuels transversaux

Comparer l'application réelle aux SVG avec un contenu équivalent, sans imposer le dessin du graphique tiers. À vérifier : ports ancrés, labels lisibles, surfaces sans padding excessif, titres cohérents, connexions fines, aucun compteur/badge/menu permanent superflu, pas de contenu tronqué sans accès, panneaux sans chevauchement, une seule figure pour un seul display, état stale/erreur compréhensible. Capturer au moins le scénario de référence en mode sombre, les tailles/zooms de SPEC.md et le thème clair si présent. La revue indépendante doit indiquer les écarts observés au lieu d'attribuer un score subjectif unique.

## Rapport final

`conformité = nombre de lignes PASS / 35` (vérifier le nombre de lignes si la matrice est enrichie ; toutes les nouvelles exigences obligatoires s'ajoutent au dénominateur). Les preuves doivent référencer la version finale. Ne pas interpréter ce ratio comme une garantie de fonctionnement universel pour toutes les bibliothèques Python.
