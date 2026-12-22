# Mid-Boss et structures : ce qui se joue avant

Étude de `scripts/objective_study.py` sur 6 905 Mid-Boss et 488 662 relevés de structures attaquées, dans 3 967 parties classées. Apprentissage sur les 70 % les plus anciennes, jugement sur les suivantes.

## Mid-Boss

Part des Mid-Boss dont le modèle désigne la bonne équipe :

| Instant | Log loss | Bonne équipe | Privées : log loss | Privées : bonne équipe |
|---|---|---|---|---|
| 45 s avant | 0,3440 | 85,3 % | 0,4634 | 78,9 % |
| 30 s avant | 0,1186 | 95,9 % | 0,2405 | 91,0 % |
| 20 s avant | 0,0547 | 98,5 % | 0,1166 | 97,1 % |
| 15 s avant | 0,0428 | 98,8 % | 0,0799 | 98,2 % |
| 10 s avant | 0,0373 | 98,9 % | 0,0679 | 98,3 % |

La page lit la situation 30 secondes avant. À partir d'une situation égale :

| Avantage | Points |
|---|---|
| Un joueur de plus près du Mid-Boss (2 500 unités) | +15,7 |
| Un joueur de plus en vie | +31,3 |
| 10 points de vie moyenne de plus | +8,6 |
| Avance de 5 % en souls | +15,3 |

## Structures

Un relevé toutes les dix secondes dès qu'un attaquant vivant est à moins de 2 000 unités. Dans 17 % des cas, la structure tombe dans les 30 secondes.

| Risque annoncé | Réalité | Relevés | Privées : annoncé | Privées : réalité |
|---|---|---|---|---|
| 2 % | 1 % | 63 401 | 2 % | 1 % |
| 7 % | 7 % | 23 516 | 7 % | 7 % |
| 14 % | 16 % | 21 479 | 14 % | 16 % |
| 27 % | 29 % | 15 018 | 27 % | 30 % |
| 42 % | 44 % | 8 513 | 42 % | 44 % |
| 59 % | 60 % | 7 679 | 60 % | 59 % |
| 83 % | 78 % | 6 899 | 84 % | 79 % |

À partir d'un risque moyen, un attaquant de plus à portée ajoute 19,2 points et un défenseur de plus en retire 9,6.

## Limites

- Ce sont des associations : « un défenseur de plus » décrit les situations où il y en avait un, pas ce qu'il aurait changé à coup sûr.
- Mid-Boss : seuls ceux qui ont été tués sont étudiés, pas les tentatives abandonnées.
- La vie de la structure et la vague de sbires ne sont pas dans les métadonnées. Le temps déjà passé par les attaquants à portée les remplace en partie.
- En parties privées, les structures tombent plus souvent à situation égale (jusqu'à 12 points). Une constante, réglée sur ces mêmes parties, corrige le risque ; les colonnes « Privées » la comprennent.
