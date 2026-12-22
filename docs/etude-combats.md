# Ce qui fait gagner un combat

Étude de `scripts/fight_study.py` sur 61 835 combats d'au moins deux morts, dans 3 967 parties classées. Le modèle apprend sur les 70 % de parties les plus anciennes et il est jugé sur les 30 % suivantes. Le vainqueur d'un combat est l'équipe qui perd le moins de héros ; 26 % des combats finissent à égalité.

## Résultat

Dix secondes avant la première mort, le modèle désigne le vainqueur dans 70,2 % des combats décidés (log loss 0,6286, contre 0,6931 au hasard). Juste après la première mort, c'est 86,8 % (0,5132) : la première mort compte dans le score, et elle retire un joueur au combat.

## Ce que vaut chaque avantage

Chances de gagner le combat en plus, à partir d'une situation égale, dix secondes avant la première mort :

| Avantage | Points | Intervalle à 95 % |
|---|---|---|
| Un joueur de plus sur place (moins de 1 500 unités) | +9,2 | 8,9 à 9,7 |
| Un joueur de plus à proximité (1 500 à 5 000 unités) | +6,2 | 5,9 à 6,6 |
| 10 points de vie moyenne de plus | +3,7 | 3,5 à 3,9 |
| Avance de souls de 5 % du total des deux équipes, à 10 minutes | +8,0 | 7,5 à 8,5 |
| La même avance à 20 minutes | +11,1 | 10,7 à 11,5 |
| Un ulti prêt de plus | +3,8 | 1,4 à 6,3 |

Le poids des ultis vient de 976 combats dans 63 parties dont la démo est lue ; il est plus incertain que les autres.

## Ce qu'apporte chaque facteur

| Facteurs | Log loss | Bon vainqueur |
|---|---|---|
| Joueurs sur place et à proximité | 0,6674 | 61,9 % |
| + vie | 0,6606 | 64,6 % |
| + souls | 0,6286 | 70,2 % |

## Le modèle dit-il vrai ?

| Chances annoncées au favori | Réalité | Combats |
|---|---|---|
| 52 % | 53 % | 4 027 |
| 57 % | 58 % | 3 751 |
| 65 % | 67 % | 5 728 |
| 74 % | 76 % | 3 324 |
| 84 % | 80 % | 1 351 |
| 92 % | 86 % | 234 |

Une égalité compte pour une demi-victoire.

Sur 12 425 combats de 853 parties privées entre habitués, jamais vues : 71,7 % avant la première mort (log loss 0,6050) et 87,1 % juste après (0,4829).

## Limites

- Ce sont des associations. Une équipe plus nombreuse sur place a pu s'y rendre parce que le combat s'annonçait bien.
- Seuls les combats avec au moins deux morts sont étudiés : un combat évité ou sans mort n'est pas vu.
- Les souls datent du dernier relevé de Valve, jusqu'à 5 minutes avant. Les positions sont justes à quelques secondes près.
- Le modèle ignore les héros, les objets, les capacités de base prêtes et le terrain.
