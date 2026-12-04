# Prompt à transmettre à Codex

Tu es responsable de livrer l'évolution de Graphimo décrite dans `SPEC.md`, avec `ACCEPTANCE.md` et les SVG du dossier `figures/` comme contrat de référence. Ton objectif n'est pas de proposer des idées mais de livrer une implémentation réelle, simple, maintenable et vérifiée.

## Préparation

1. Identifie le checkout actif, la branche, les instructions AGENTS.md et la documentation locale. Lis le code réel du moteur d'exécution, des nodes, du frontend, des Group Blocks/MetaBlocks, de la capture d'outputs et des tests. Ne présume pas que l'ancienne architecture marimo est toujours utilisée. Protège les changements utilisateur non commités. Ne réinitialise pas le dépôt.
2. Lance les tests de référence et établis un inventaire des fonctionnalités existantes. Reproduis les défauts visuels dans l'application réelle. Sauvegarde les captures et résultats de baseline. Cherche les primitives existantes réutilisables avant d'en écrire de nouvelles.
3. Crée un plan de lots vérifiables, avec les identifiants de `ACCEPTANCE.md`, les fichiers concernés et le scénario de validation. Les décisions techniques non imposées sont à ta charge ; choisis la solution la plus simple compatible avec le contrat. Documente les compromis. N'introduis pas un second moteur ou un système graphique propriétaire uniquement pour contourner un bug.

**Décision normative sur les cycles (R07) :** ne pas introduire de protection spécifique contre les boucles infinies, de plafond de propagation, de détection d’oscillation ou de demande d’autorisation. Un cycle non convergent reste un programme valide dont le comportement relève de l’utilisateur. Conserver la déduplication des entrées inchangées. Les bornes d’observation utilisées par les tests ne doivent jamais devenir des limites du moteur en production.

## Organisation des agents

- Agent implémenteur : responsable des changements de code, tests et corrections.
- Agent vérificateur indépendant : lit la spec et les références directement, examine le diff, lance les tests et utilise l'application réelle ; ne se contente pas des déclarations de l'implémenteur. Il produit les écarts précis avec preuve, reproduction et gravité. Il ne valide pas ses propres modifications.
- Si des sous-agents sont disponibles, délègue effectivement les deux rôles et attends leurs résultats. Sinon, indique explicitement que l'indépendance n'a pas pu être obtenue ; effectue une revue séparée et ne la présente pas comme une validation indépendante.
- Une seule responsabilité d'écriture sur les mêmes fichiers à un instant donné. Ne laisse pas les agents modifier simultanément le même composant sans coordination.

## Boucle obligatoire

Pour chaque lot :

1. Lire les exigences et la dernière itération ; reproduire les écarts avant de corriger.
2. Implémenter le plus petit changement cohérent. Ajouter des tests de comportement et de régression.
3. Lancer les tests ciblés, puis les tests transverses pertinents. Lancer la vraie application et effectuer les interactions réelles. Capturer les screenshots, logs et traces nécessaires.
4. Demander au vérificateur indépendant de contrôler les résultats sur la révision exacte. Il doit comparer les captures aux SVG et à la référence utilisateur, et rejouer les parcours réels. Il attribue `PASS`, `FAIL`, `BLOCKED` ou `NOT_RUN` à chaque exigence, avec preuve. Les passes précédentes impactées doivent être revérifiées.
5. Enregistrer l'itération (format ci-dessous). Corriger chaque FAIL et résoudre les BLOCKED lorsque possible. Recommencer. Ne pas modifier le résultat attendu ou désactiver un test pour obtenir une passe. Ne pas maquiller une maquette, un mock ou un screenshot retouché en application réelle.
6. Passer au lot suivant seulement lorsque son gate est satisfait, ou documenter une dépendance bloquante réelle et avancer sur les lots indépendants.

Ordre indicatif : baseline → contrat d'identité/ports et exécution cyclique (tests unitaires + intégration) → publication interactive réelle → événements d'affichage → enveloppe visuelle → docking et persistance → exposition Group/MetaBlock → tests bout en bout/performance/revue finale. Adapter l'ordre si le code existant l'exige, sans omettre les gates.

## Journal obligatoire

Créer `docs/graphimo-conformance/` (ou l'emplacement équivalent déjà utilisé), avec :

- `baseline.md` : branche, SHA, environnement, commandes, état initial et liens vers preuves.
- `matrix.md` : exigences, statut courant, dernière preuve, SHA, liens vers itérations.
- `iterations/0001.md`, `0002.md`, etc. : une fiche par itération, append-only ; ne pas effacer l'historique.
- `evidence/` : captures de la vraie application, traces et rapports reproductibles (ou références stables vers artefacts volumineux).
- `decisions.md` : décisions techniques, alternatives rejetées, justification, limites connues.

Format minimal d'une fiche :

```markdown
# Itération 0001
- Révision avant / après :
- Exigences ciblées :
- Résultat de l'itération précédente :
- Écarts reproduits :
- Changements et raison :
- Commandes exécutées, environnement et résultats :
- Captures / traces (avant et après) :
- Revue indépendante (agent, SHA, constats, reproduction) :
- Matrice : PASS / FAIL / BLOCKED / NOT_RUN :
- Régressions vérifiées :
- Écarts restants et prochaine action :
```

## Gate final — 100 % de conformité vérifiée

Le dénominateur est l'ensemble des IDs obligatoires de la matrice, non le nombre de tests écrits par l'implémenteur. Un ID est PASS seulement si tous ses sous-critères sont satisfaits et vérifiés sur la version finale. Aucune pondération ni moyenne pour cacher un défaut. `NOT_RUN`, `FAIL`, `BLOCKED`, partiel et skipped ne valent pas PASS. Les exigences ne peuvent être supprimées sans décision explicite de l'utilisateur. Des tests de non-régression préexistants doivent rester verts ou leurs échecs préexistants être isolés et documentés sans masquer une régression.

Livrer : code, commandes de lancement, tests, matrice avec preuves, journal des itérations, captures finales et décisions techniques. Le vérificateur doit rejouer au moins les scénarios cycles, docking, réexécution, live display et group sur le build exact final.

Continue à itérer tant que des écarts corrigibles subsistent et que tes outils/budget le permettent. Si tu ne peux pas atteindre 100 %, donne le résultat réel, les blockers et les étapes restantes ; ne prétends jamais être arrivé à 100 % sans preuve. Ne demande une décision utilisateur que si une ambiguïté produit majeure ou une action irréversible empêche de poursuivre ; continue les travaux indépendants entre-temps.
