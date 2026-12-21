# Les notes de coach mesurent-elles quelque chose ?

*Généré par `scripts/notes_study.py` le 2026-12-21 20:01 UTC. Ne pas modifier à la main : relancer le script.*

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

*Calcul : 0 min.*
