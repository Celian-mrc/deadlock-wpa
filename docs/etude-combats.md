# Ce qui fait gagner un combat

Étude de `scripts/fight_study.py` sur 61 825 combats d'au moins deux morts, dans 3 967 parties classées. Le modèle apprend sur les 70 % de parties les plus anciennes et il est jugé sur les 30 % suivantes. Le vainqueur d'un combat est l'équipe qui perd le moins de héros ; 26 % des combats finissent à égalité.

## Ce que vaut chaque avantage

Chances de gagner le combat en plus, à partir d'une situation égale, dix secondes avant la première mort :

| Avantage | Points | Intervalle à 95 % |
|---|---|---|
| Un joueur de plus sur place (moins de 1 500 unités) | +9,0 | 8,5 à 9,4 |
| Un joueur de plus à proximité (1 500 à 5 000 unités) | +8,2 | 7,8 à 8,6 |
| Équipe plus proche du combat de 1 000 unités en moyenne | +4,7 | 3,9 à 5,5 |
| 10 points de vie moyenne de plus | +4,1 | 3,9 à 4,3 |
| Avance de 5 % en souls et en objets, à 10 minutes | +7,5 | 7,0 à 8,0 |
| La même avance à 20 minutes | +11,0 | 10,6 à 11,5 |
| 10 points de précision de plus que d'habitude, avant le combat | +3,3 | 2,6 à 3,9 |
| Un ulti prêt de plus | +3,7 | 1,3 à 5,9 |

Le poids des ultis vient de 968 combats dans 61 parties à démo : il est moins sûr que les autres.

À situation égale, les héros qui gagnent le plus de combats sont Baba (+5,3), Victor (+4,8), Yamato (+2,6), Lash (+2,5), Warden (+2,2) ; ceux qui en gagnent le moins, Ivy (−2,4), Rem (−4,4), Nurse Harrow (−4,4), Paradox (−4,5), The Doorman (−4,7). L'écart est en points, par rapport au héros moyen.

## Ce qu'apporte chaque facteur

Dix secondes avant la première mort (log loss : plus bas est meilleur, 0,6931 au hasard).

| Facteurs | Log loss | Bon vainqueur |
|---|---|---|
| Joueurs sur place et à proximité | 0,6674 | 61,9 % |
| + dispersion | 0,6660 | 62,3 % |
| + vie | 0,6584 | 65,0 % |
| + souls | 0,6270 | 70,6 % |
| + objets | 0,6224 | 70,6 % |
| + précision | 0,6217 | 70,8 % |
| + héros | 0,6204 | 71,1 % |

## Les chances seconde par seconde

La page trace les chances pendant tout le combat. Le modèle a un jeu de poids par instant ; voici sa qualité à chacun. Après la première mort, seuls les combats encore en cours comptent.

| Instant | Combats | Log loss | Bon vainqueur | Privées : log loss | Privées : bon vainqueur |
|---|---|---|---|---|---|
| 30 s avant | 61 825 | 0,6528 | 64,2 % | 0,6259 | 67,6 % |
| 25 s avant | 61 825 | 0,6500 | 65,1 % | 0,6237 | 68,2 % |
| 20 s avant | 61 825 | 0,6459 | 65,7 % | 0,6198 | 69,3 % |
| 15 s avant | 61 825 | 0,6353 | 68,1 % | 0,6098 | 70,8 % |
| 10 s avant | 61 825 | 0,6204 | 71,1 % | 0,5950 | 72,6 % |
| 5 s avant | 61 825 | 0,5891 | 75,3 % | 0,5600 | 77,3 % |
| 2 s avant | 61 825 | 0,5379 | 81,1 % | 0,5101 | 82,6 % |
| à la première mort | 61 825 | 0,4525 | 88,3 % | 0,4236 | 88,4 % |
| 3 s après | 50 599 | 0,4030 | 89,2 % | 0,3707 | 89,8 % |
| 6 s après | 40 597 | 0,3716 | 89,9 % | 0,3420 | 90,4 % |
| 10 s après | 27 211 | 0,3458 | 89,9 % | 0,3120 | 90,9 % |
| 15 s après | 13 567 | 0,3114 | 89,7 % | 0,2686 | 91,8 % |
| 20 s après | 8 370 | 0,3005 | 90,3 % | 0,2604 | 93,5 % |

Les parties privées (12 425 combats, 853 parties entre habitués) n'ont pas servi à l'apprentissage.

## Le modèle dit-il vrai ?

| Instant | Chances annoncées au favori | Réalité | Combats |
|---|---|---|---|
| 30 s avant | 55 % | 54 % | 10 327 |
| 30 s avant | 64 % | 64 % | 5 165 |
| 30 s avant | 74 % | 75 % | 2 239 |
| 30 s avant | 84 % | 85 % | 644 |
| 10 s avant | 55 % | 56 % | 7 008 |
| 10 s avant | 65 % | 66 % | 5 584 |
| 10 s avant | 75 % | 75 % | 3 712 |
| 10 s avant | 84 % | 82 % | 1 777 |
| 10 s avant | 93 % | 90 % | 331 |
| à la première mort | 55 % | 54 % | 2 050 |
| à la première mort | 65 % | 61 % | 2 628 |
| à la première mort | 75 % | 72 % | 3 562 |
| à la première mort | 85 % | 86 % | 5 398 |
| à la première mort | 94 % | 96 % | 4 774 |

Une égalité compte pour une demi-victoire.

## La précision pendant le combat

Sur 825 combats dans 59 parties à démo : quand une équipe touche 10 points de plus que d'habitude, comparée à l'autre, ses chances montent de 6,5 points par rapport à la situation de départ (4,3 à 8,7). Ce n'est pas forcément une cause : on vise aussi mieux quand le combat tourne bien.

## Limites

- Ce sont des associations. Une équipe plus nombreuse sur place a pu s'y rendre parce que le combat s'annonçait bien.
- Les instants sont comptés autour de la première mort, connue après coup : la courbe explique un combat passé, elle ne le prédit pas en direct.
- Seuls les combats avec au moins deux morts sont étudiés : un combat évité ou sans mort n'est pas vu.
- Souls et précision datent du dernier relevé de Valve avant le combat, jusqu'à 5 minutes avant ; les achats sont datés à la seconde. Les positions sont justes à quelques secondes près.
- Un héros a un poids moyen : le modèle ignore les combinaisons de héros, les effets propres aux objets et le terrain.
