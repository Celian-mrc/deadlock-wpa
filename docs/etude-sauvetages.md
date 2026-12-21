# Ce que valent les sauvetages de Quantum Entanglement

*Généré par `scripts/saves_study.py` le 2026-12-21 11:54 UTC. Ne pas modifier à la main : relancer le script.*

## Le sort

Quantum Entanglement téléporte Dynamo jusqu'à 10 m ; en lancement alternatif, il emmène les alliés à moins de 13 m. Pendant 1,4 s, les joueurs téléportés sont invulnérables et inciblables : l'effet appliqué, `modifier_void_sphere`, porte l'étiquette `MODIFIER_STATE_INVULNERABLE` dans les fichiers du jeu. Le sort restaure aussi l'endurance. Un allié soustrait à une mort probable ne produit aucun événement : son apport échappe au WPA des kills.

## 1. Le risque de mort

Un modèle LightGBM estime la probabilité de mourir dans les 10 s à partir de la santé, de sa baisse sur 3 s, des adversaires (à moins de 2,300 et 1,000 unités) et alliés (2,300) proches et de la minute de jeu. Il est entraîné sur 8,622,181 situations (une toutes les 5 s pour chaque joueur vivant) de 1,987 parties, et évalué sur 20 % des parties tenues à l'écart : log loss 0.0804 (constante 0.1476), AUC 0.946.

Calibration dans les situations dangereuses (santé sous 40 %, au moins un adversaire proche) :

| Risque prédit | Situations | Prédit | Observé |
|---|---|---|---|
| (0.0, 0.1] | 36,054 | 0.047 | 0.051 |
| (0.1, 0.2] | 14,539 | 0.145 | 0.150 |
| (0.2, 0.3] | 9,422 | 0.248 | 0.248 |
| (0.3, 0.4] | 7,659 | 0.348 | 0.359 |
| (0.4, 0.5] | 6,440 | 0.449 | 0.453 |
| (0.5, 0.6] | 5,729 | 0.549 | 0.552 |
| (0.6, 0.8] | 10,492 | 0.697 | 0.692 |
| (0.8, 1.0] | 6,218 | 0.870 | 0.876 |

## 2. Les sauvetages

39 lancers dans 2 parties de démonstration (démos extraites avec `scripts/demo_extract.py`). Pour chaque joueur protégé : risque de mourir dans les 10 s sans le sort (modèle, état juste avant le lancer), morts réelles dans les 10 s, et morts évitées valorisées au gain moyen d'un kill à ce moment de la partie (+2,1 points de probabilité de victoire avant 5 min, +8,6 points après 45 min).

| Joueurs protégés | Cas | Morts attendues sans le sort | Morts réelles | Morts évitées | WPA (points de %) |
|---|---|---|---|---|---|
| Alliés emmenés | 38 | 4.0 | 1 | +3.0 | +10.8 |
| Dynamo lui-même | 39 | 7.9 | 6 | +1.9 | +9.5 |
| Total | 77 | 12.0 | 7 | +5.0 | +20.2 |

Soit 10,1 points de probabilité de victoire par partie. Les cas les plus décisifs :

| Instant | Protégé | Santé | Santé perdue en 3 s (points) | Adversaires proches | Risque sans le sort | Mort dans les 10 s | WPA |
|---|---|---|---|---|---|---|---|
| 24:44 | Dynamo | 16 % | 79 | 2 | 84 % | non | +3.7 |
| 23:11 | Dynamo | 36 % | 22 | 3 | 64 % | non | +2.8 |
| 25:56 | allié | 2 % | 22 | 1 | 47 % | non | +2.1 |
| 43:49 | Dynamo | 35 % | 1 | 2 | 27 % | non | +1.8 |
| 4:50 | allié | 5 % | 48 | 2 | 88 % | non | +1.8 |
| 30:11 | Dynamo | 8 % | 10 | 2 | 35 % | non | +1.6 |
| 41:43 | allié | 40 % | 25 | 5 | 23 % | non | +1.6 |
| 19:00 | Dynamo | 48 % | 22 | 3 | 31 % | non | +1.3 |

## Limites

- **Très peu de parties** : le chiffre est une démonstration de la méthode, pas une estimation stable. Les lancers ne figurent que dans les démos (environ 300 Mo chacune).
- **Le modèle ne voit que l'état observable.** Dynamo lance souvent le sort parce qu'il voit venir un danger absent des données (une capacité ultime adverse, par exemple) : le risque réel était alors plus élevé, et l'estimation est prudente. À l'inverse, certains alliés auraient pu fuir seuls ; le modèle en tient compte en moyenne.
- **Un sauvetage vaut une mort évitée**, au gain moyen d'un kill. Celui qui retourne un combat d'équipe vaut probablement plus.
- **Le sort sert aussi à engager** : les morts qui suivent un lancer comptent contre lui.

*Calcul : 309 s.*
