# Le WPA d'un joueur reflète-t-il son niveau ?

*Généré par `scripts/player_study.py` le 2026-12-21 11:42 UTC. Ne pas modifier à la main : relancer le script.*

## Données

- **360,192 parties classées**, soit toutes celles du lac de données du 2026-12-07 au 2026-12-15. Le modèle n'a vu aucune de ces journées à l'entraînement.
- **425,193 joueurs** : 150,785 ont au moins 10 parties, 63,464 au moins 20, 6,575 au moins 50 (médiane : 6 parties).
- Chaque mesure est corrigée du héros joué : on retire la moyenne de tous les joueurs de ce héros sur la période.

## 1. Stabilité : un joueur garde-t-il le même score d'une partie à l'autre ?

La **fiabilité d'une partie** est la part de la variance d'une mesure qui distingue durablement les joueurs ; le reste est le bruit d'une partie à l'autre. Elle donne le nombre de parties nécessaires pour que la moyenne d'un joueur atteigne une fiabilité de 0,8. La dernière colonne le vérifie sans modèle sur les 63,464 joueurs d'au moins 20 parties : corrélation entre leur moyenne sur les parties paires et sur les parties impaires.

| Mesure | Fiabilité d'une partie | Sans correction du héros | Parties pour 0,8 | Paires / impaires (IC 95 %) |
|---|---|---|---|---|
| WPA, tueur et assistants à égalité (règle du projet) | 0.109 | 0.117 | 33 | 0.60 (0.59 à 0.60) |
| WPA, le tueur compte double | 0.115 | 0.121 | 31 | 0.61 (0.61 à 0.62) |
| WPA, tueur seul | 0.112 | 0.141 | 32 | 0.61 (0.61 à 0.62) |
| Kills + assistances − morts | 0.091 | 0.097 | 40 | 0.55 (0.55 à 0.56) |
| Part des souls de l'équipe | 0.185 | 0.219 | 18 | 0.77 (0.77 à 0.77) |
| Victoires | 0.009 | 0.009 | 430 | 0.08 (0.07 à 0.08) |

## 2. Valeur prédictive : le passé des 12 joueurs aide-t-il à prédire le vainqueur ?

On prédit le vainqueur des **198,794 parties** jouées à partir du 2026-12-11. Chaque joueur est résumé par sa moyenne sur ses parties précédentes de la période, rapprochée de la moyenne générale quand il en a peu ; on somme par équipe. La référence est la probabilité de départ du modèle, qui connaît déjà le draft et les rangs : le gain mesure ce que l'historique apprend en plus. Validation croisée par jour.

- Les joueurs de ces parties avaient en moyenne 15,7 parties antérieures dans la période ; 5% n'en avaient aucune.
- Référence : log loss 0.6722, précision 58.3%.

| Historique des joueurs | Gain de log loss (× 1 000) | IC 95 % | Gain de précision |
|---|---|---|---|
| WPA, tueur et assistants à égalité (règle du projet) | +10.51 | ± 0.63 | +1.66 pt |
| WPA, le tueur compte double | +13.43 | ± 0.71 | +2.14 pt |
| WPA, tueur seul | +17.63 | ± 0.81 | +2.81 pt |
| Kills + assistances − morts | +16.30 | ± 0.78 | +2.66 pt |
| Part des souls de l'équipe | +9.22 | ± 0.59 | +1.47 pt |
| Victoires | +2.69 | ± 0.32 | +0.45 pt |
| Victoires + WPA (règle du projet) | +10.68 | ± 0.64 | +1.72 pt |
| Victoires + WPA (tueur seul) | +17.64 | ± 0.81 | +2.83 pt |

Les intervalles ci-dessus portent sur l'écart à la référence. Pour comparer deux mesures entre elles, l'écart est calculé partie par partie :

| Écart de gain | Log loss (× 1 000) | IC 95 % |
|---|---|---|
| WPA, tueur seul − WPA, à égalité (projet) | +7.12 | ± 0.40 |
| WPA, tueur compté double − WPA, à égalité (projet) | +2.93 | ± 0.13 |
| WPA, tueur seul − Kills + assistances − morts | +1.33 | ± 0.58 |
| WPA, tueur seul − Part des souls de l'équipe | +8.41 | ± 0.73 |
| WPA, à égalité (projet) − Kills + assistances − morts | -5.80 | ± 0.50 |

## 3. Quelle composante du WPA porte le signal ?

Mêmes calculs pour chaque composante du WPA individuel (règle du projet), corrigée du héros.

Les moyennes par joueur de la composante kills et assistances et de la composante morts sont corrélées à -0,40 (joueurs d'au moins 20 parties) : ceux qui gagnent le plus par leurs kills perdent aussi le plus en mourant.

| Composante | Fiabilité d'une partie | Gain de log loss (× 1 000) | IC 95 % | Gain de précision |
|---|---|---|---|---|
| Kills et assistances | 0.057 | +6.09 | ± 0.48 | +0.97 pt |
| Morts | 0.113 | +0.92 | ± 0.19 | +0.14 pt |
| Structures détruites | 0.087 | +3.08 | ± 0.35 | +0.44 pt |
| Abandons | 0.042 | -0.02 | ± 0.01 | -0.01 pt |
| WPA hors abandons | 0.109 | +10.53 | ± 0.63 | +1.65 pt |

*Calcul : 2165 s.*
