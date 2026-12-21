# Les notes de coach mesurent-elles quelque chose ?

*Généré par `scripts/notes_study.py` le 2026-12-21 22:48 UTC. Ne pas modifier à la main : relancer le script.*

La revue de chacune des 1,987 parties de l'étude du partage des kills est refaite sans démo, avec le code de la page : 23,844 joueurs-parties, dont 61 joueurs réguliers (au moins 20 parties dans l'échantillon). Seuils : ceux de `scripts/review_macro.py` au moment du calcul.

## Les notes

- **Seuil** : celui de la revue après cette étude, choisi pour que chaque note se déclenche pour un joueur sur dix environ. **Fréquence** : part des joueurs-parties pour qui la note se déclenche, avec les seuils fixés à la main avant l'étude, puis avec ceux d'aujourd'hui. Les colonnes suivantes portent sur les seuils d'aujourd'hui (sur ceux d'avant pour une note retirée).
- **Écart au modèle** : victoires de l'équipe du joueur signalé moins la prévision du modèle, en points de pourcentage, avec un intervalle de confiance à 95 % (bootstrap des parties). Au début de la partie, la prévision ne connaît que la composition et les rangs. Pour une note mesurée sur toute la partie, l'écart mêle cause et conséquence : une équipe qui perd meurt davantage.
- **Constance** : corrélation, entre les joueurs réguliers, de la fréquence de la note sur leurs parties paires et impaires (corrigée du héros). Proche de 0 : la note tombe au hasard des parties.

| Note | Seuil | Fréquence avant | Fréquence | Écart au modèle du début | Écart au modèle à l'instant | Constance |
|---|---|---|---|---|---|---|
| Voie gagnée à 10 min | +2 500 souls | 33,8 % | 14,0 % | +17,8 [15,3 ; 20,2] | +1,4 [−0,9 ; 3,5] (à 10 min) | 0,51 |
| Voie perdue à 10 min | −2 500 souls | 33,8 % | 14,0 % | −17,8 [−20,2 ; −15,4] | −1,4 [−3,5 ; 0,7] (à 10 min) | 0,30 |
| Farm au-dessus du héros | +20 % sur la médiane | 25,9 % | 10,0 % | +22,1 [20,1 ; 24,1] | +0,6 [−1,0 ; 2,1] (à 20 min) | 0,69 |
| Farm en dessous du héros | −12 % sous la médiane | 24,1 % | 11,9 % | −15,9 [−17,8 ; −13,9] | −0,3 [−1,9 ; 1,3] (à 20 min) | 0,25 |
| Premier objet de palier 4 en avance | 5 min d'avance | 30,0 % | 12,2 % | +5,1 [3,2 ; 6,7] | — | 0,83 |
| Premier objet de palier 4 en retard | 5 min de retard | 21,0 % | 10,2 % | −9,1 [−10,8 ; −7,3] | — | 0,74 |
| Précision au tir au-dessus du héros | +8 points | 22,8 % | 11,6 % | +12,4 [10,7 ; 14,2] | — | 0,85 |
| Précision au tir en dessous du héros | −8 points | 21,9 % | 12,4 % | −10,8 [−12,5 ; −9,1] | — | 0,90 |
| Multi-kill | triple kill ou plus | 28,6 % | 2,7 % | +25,2 [21,6 ; 28,7] | — | 0,15 |
| Morts isolées | 3 morts et 40 % des morts | 42,8 % | 11,8 % | −12,0 [−13,6 ; −10,3] | — | 0,27 |
| Morts suivies d'un objectif perdu | 3 morts | 33,7 % | 12,9 % | −38,1 [−39,4 ; −36,9] | — | 0,19 |
| Souls perdues à la mort | 8 % du net worth | 6,8 % | 6,8 % | −26,2 [−28,3 ; −24,3] | — | 0,46 |
| Temps mort | 18 % de la partie | 26,8 % | 13,2 % | −26,6 [−28,2 ; −25,0] | — | 0,66 |
| Absent des combats d'équipe | retirée | 26,8 % | — | +1,7 [0,9 ; 2,4] | — | 0,34 |
| Présent aux combats d'équipe | 80 % des combats | 10,3 % | 10,3 % | +7,2 [5,6 ; 8,8] | — | 0,32 |
| Ganks gagnés | 2 ganks | 4,6 % | 4,6 % | +6,7 [3,4 ; 9,7] | — | 0,55 |
| Ganks perdus | retirée | 1,0 % | — | −7,0 [−14,5 ; −0,1] | — | 0,11 |

Notes retirées : absent des combats d'équipe, les équipes des joueurs signalés ne gagnent pas moins que prévu ; ganks perdus, rare, et ne revient pas d'une moitié des parties d'un joueur à l'autre.

## Les mesures derrière les notes

Corrigées du héros. La fiabilité d'une partie est la part de la variance due au joueur ; les parties nécessaires sont celles qu'il faut pour que la moyenne d'un joueur soit fiable à 0,8.

| Mesure | 10e centile / médiane / 90e | Fiabilité d'une partie | Parties pour 0,8 | Corrélation paires/impaires |
|---|---|---|---|---|
| Écart de souls de sa voie à 10 min | −3049,0 / 0,0 / 3049,0 | 0,079 | 47 | 0,56 [0,35 ; 0,71] |
| Farm : écart relatif à la médiane du héros | −0,1 / 0,0 / 0,2 | 0,149 | 23 | 0,78 [0,65 ; 0,86] |
| Premier objet de palier 4 : écart à la médiane (s) | −353,0 / −7,0 / 319,0 | 0,246 | 12 | 0,89 [0,83 ; 0,93] |
| Précision : écart à la médiane du héros | −0,091 / 0,003 / 0,087 | 0,499 | 4 | 0,94 [0,90 ; 0,96] |
| Plus long multi-kill | 0,0 / 0,0 / 2,0 | 0,028 | 138 | 0,33 [0,09 ; 0,54] |
| Morts isolées | 0,0 / 1,0 / 3,0 | 0,101 | 36 | 0,67 [0,50 ; 0,79] |
| Morts suivies d'un objectif perdu | 0,0 / 1,0 / 3,0 | 0,042 | 91 | 0,43 [0,20 ; 0,61] |
| Souls perdues / net worth final | 0,002 / 0,024 / 0,070 | 0,149 | 23 | 0,77 [0,65 ; 0,86] |
| Part de la partie passée mort | 0,039 / 0,112 / 0,190 | 0,153 | 22 | 0,80 [0,68 ; 0,87] |
| Part des combats d'équipe manqués | 0,136 / 0,304 / 0,500 | 0,041 | 94 | 0,40 [0,17 ; 0,59] |
| Part des combats d'équipe joués | 0,429 / 0,615 / 0,800 | 0,053 | 72 | 0,64 [0,47 ; 0,77] |
| Ganks gagnés avant 10 min | 0,0 / 0,0 / 1,0 | 0,071 | 52 | 0,78 [0,65 ; 0,86] |
| Ganks perdus avant 10 min | 0,0 / 0,0 / 0,0 | 0,059 | 64 | 0,21 [−0,05 ; 0,44] |

## Les notes qui demandent la démo

La démo de 60 parties de l'échantillon a été lue : 5 parties de joueurs réguliers tirés au hasard, et tous les autres joueurs de ces parties (720 joueurs-parties). La page a écarté 3 autres démos, vides ou décalées dans le temps (leurs kills ne tombent pas sur les morts des métadonnées). Mêmes colonnes que plus haut, sauf la constance : seuls 25 joueurs reviennent dans plusieurs de ces parties, trop peu pour la mesurer. Avec si peu de parties, les intervalles sont larges : ces seuils sont à revoir avec davantage de démos. L'ulti gardé et les morts sont comptés dans des combats perdus : leur écart au modèle suit en partie le résultat.

| Note | Seuil | Fréquence avant | Fréquence | Écart au modèle, règle d'avant | Écart au modèle, règle d'aujourd'hui |
|---|---|---|---|---|---|
| Capacité qui touche peu | retirée | 23,8 % | — | +1,8 [−5,5 ; 8,6] | — |
| Capacité qui touche souvent | retirée | 62,4 % | — | −0,9 [−3,8 ; 1,8] | — |
| Ulti décisif | 3 héros touchés et 2 tués ensuite | 54,4 % | 13,1 % | +0,5 [−2,6 ; 3,8] | +24,4 [13,3 ; 35,0] |
| Ulti dans le vide | retirée | 47,5 % | — | +5,3 [0,2 ; 10,2] | — |
| Ulti gardé dans un combat perdu | 2 combats d'équipe perdus | 82,9 % | 7,8 % | −4,8 [−6,9 ; −2,5] | −21,1 [−37,6 ; −5,6] |
| Morts avec l'ulti prêt | 3 morts, 1,5 de plus qu'attendu pour le héros | 41,0 % | 8,9 % | −11,7 [−17,2 ; −6,8] | −16,7 [−28,5 ; −3,9] |
| Morts devant sa vague | 2 morts | 8,6 % | 8,6 % | −10,8 [−22,7 ; −0,4] | −10,8 [−22,5 ; 1,0] |
| Sauvetages | 1 sauvetage | 13,6 % | 13,6 % | +3,5 [−5,3 ; 12,1] | +3,5 [−5,6 ; 12,9] |

Ce qui a changé :

- **Ulti décisif** : un ulti qui touche 3 héros *ou* suivi de 2 kills sortait pour 54 % des joueurs, sans lien avec la victoire ; il récompensait surtout les ultis de zone. Il faut désormais 3 héros touchés *et* 2 d'entre eux tués ensuite par l'équipe.
- **Ulti gardé** : la plupart des « combats » sont un seul kill. La note ne compte plus que les combats d'équipe (au moins 3 morts) perdus, où l'ulti était prêt dès le début, et en demande 2.
- **Morts avec l'ulti prêt** : certains ultis rechargent vite (celui de Vindicta est prêt à la plupart de ses morts). La note compare au héros : part de ses morts avec l'ulti prêt dans ces démos (`docs/donnees/ulti-heros.csv`, au moins 30 morts), et demande 3 morts et 1,5 de plus qu'attendu.
- **Morts devant sa vague** et **sauvetages** : inchangés, leur fréquence convient.
- Notes retirées : capacité qui touche peu, la part des lancers qui touchent ne dit rien du résultat, même rapportée à la médiane de chaque capacité (voir plus bas) ; capacité qui touche souvent, même raison ; ulti dans le vide, un ulti qui ne touche aucun héros sert souvent à se déplacer ou à fuir, et les équipes des joueurs signalés gagnent plutôt plus que prévu.

Capacités : rapportée à la médiane de chaque capacité dans ces démos (au moins 8 lancers en combat, référence d'au moins 5 joueurs-parties, 15 points d'écart), « touche peu » sort pour 14,2 % des joueurs, écart au modèle +7,7 [−1,6 ; 16,7] ; « touche souvent » pour 8,1 %, −9,8 [−21,4 ; 0,7]. Aucune des deux ne va dans le sens de la note, et l'écart de la capacité la moins réussie n'est pas corrélé à la victoire (r = −0,07).

| Mesure | 10e centile / médiane / 90e |
|---|---|
| Capacité la moins réussie : écart à la médiane de la capacité | −0,175 / −0,029 / 0,069 |
| Capacité la mieux réussie : écart à la médiane de la capacité | −0,074 / 0,033 / 0,143 |
| Ultis lancés | 2,0 / 6,0 / 12,0 |
| Ultis décisifs | 0,0 / 0,0 / 1,0 |
| Ultis sans cible | 0,0 / 0,0 / 4,0 |
| Combats d'équipe perdus avec l'ulti gardé | 0,0 / 0,0 / 1,0 |
| Morts avec l'ulti prêt | 0,0 / 1,0 / 4,0 |
| Morts avec l'ulti prêt, au-delà de l'attendu pour le héros | −1,3 / −0,1 / 1,4 |
| Morts devant sa vague | 0,0 / 0,0 / 1,0 |
| Sauvetages | 0,0 / 0,0 / 1,0 |

*Calcul : 1 min.*
