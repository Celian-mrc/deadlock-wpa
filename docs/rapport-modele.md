# Rapport du modèle de probabilité de victoire

*Généré par `scripts/train_model.py` le 2026-12-20 23:00 UTC. Ne pas modifier à la main : relancer le script.*

## Données

| Rôle | Période | Journées | Matchs | États |
|---|---|---|---|---|
| train | 2026-11-05 → 2026-12-02 | 28 | 91,766 | 3,313,876 |
| calib | 2026-12-03 → 2026-12-06 | 4 | 15,151 | 540,395 |
| test | 2026-12-07 → 2026-12-19 | 10 | 30,842 | 1,093,163 |

L'entraînement est pondéré : le poids d'un état est divisé par deux tous les 7 jours d'ancienneté, car le jeu change chaque semaine. LightGBM s'arrête sur 10% des matchs d'entraînement, tirés au hasard.

Un état par minute de jeu, de la minute 1 jusqu'à la fin du match (exclue). Les journées de test sont postérieures à toutes les autres : le modèle n'a jamais vu ces parties ni leurs patchs.

## Ce qu'apporte chaque famille de variables (LightGBM non calibré, test)

| Variables | Log loss | Précision | Log loss 0–10 min | Log loss 10–20 min | Log loss 20 min et + |
|---|---|---|---|---|---|
| État de jeu seul | 0.5499 | 69.6% | 0.6703 | 0.6112 | 0.4473 |
| + objets | 0.5486 | 69.6% | 0.6700 | 0.6101 | 0.4455 |
| + rang | 0.5481 | 69.8% | 0.6669 | 0.6093 | 0.4466 |
| + draft | 0.5267 | 72.1% | 0.6471 | 0.5800 | 0.4290 |
| + draft + souls par héros | 0.5256 | 72.1% | 0.6450 | 0.5793 | 0.4283 |
| + objets + objets possédés | 0.5428 | 70.1% | 0.6700 | 0.6041 | 0.4366 |
| Complet sans souls par héros | 0.5215 | 72.4% | 0.6432 | 0.5752 | 0.4229 |
| Complet sans objets possédés | 0.5226 | 72.4% | 0.6415 | 0.5764 | 0.4254 |
| Complet | 0.5206 | 72.5% | 0.6416 | 0.5746 | 0.4222 |

État de jeu : économie, morts, structures, Mid-Boss, abandons. Objets : valeur des objets du magasin possédés, à la seconde. Rang : rang individuel avant le match, moyenne, maximum et minimum par équipe. Draft : les 44 héros, codés +1 chez Team0 et -1 chez Team1. Souls par héros : net worth de chaque héros au dernier instantané (+ chez Team0, - chez Team1) ; l'équipe a déjà ses souls dans l'état de jeu, ces variables disent qui les détient. Objets possédés : pour chacun des 90 objets de palier 3 et plus, le nombre d'exemplaires chez Team0 moins chez Team1.

## Souls par héros et objets possédés : ce qu'ils apportent

| Famille ajoutée | Modèle | Baisse du log loss par partie (×1 000, IC 95 %) |
|---|---|---|
| Souls par héros, ajoutées à l'état de jeu et au draft | LightGBM | +1,32 (± 0,36) |
| Objets possédés, ajoutés à l'état de jeu et à la valeur des objets | LightGBM | +5,60 (± 0,80) |
| Souls par héros, dans le modèle complet | LightGBM | +1,19 (± 0,38) |
| Objets possédés, dans le modèle complet | LightGBM | +2,17 (± 0,52) |
| Souls par héros, dans le modèle du WPA | Régression logistique calibrée | +0,56 (± 0,20) |

Écart apparié sur les parties de test : chaque partie est prédite avec et sans la famille, et l'intervalle tient compte de la variabilité entre parties. Une baisse positive dont l'intervalle exclut 0 est une amélioration réelle. Les objets possédés restent hors du modèle du WPA : un achat dépense des souls déjà gagnées. La valeur de chaque choix d'achat est mesurée à part ([étude des objets](etude-objets.md)).

## Ce que valent 1 000 souls selon le héros qui les détient (modèle du WPA)

Gain de probabilité de victoire, en points, quand un héros a 1 000 souls de plus, toutes choses égales par ailleurs. Moyenne sur les états de test où le héros joue, à la minute indiquée.

| Héros | 10 min | 20 min | 30 min | Rapport à la moyenne, 30 min |
|---|---|---|---|---|
| Nurse Harrow | 2,53 | 1,28 | 0,71 | 1,36 |
| Solomon | 2,48 | 1,27 | 0,71 | 1,34 |
| Vyper | 2,63 | 1,33 | 0,70 | 1,33 |
| Victor | 2,55 | 1,29 | 0,70 | 1,33 |
| Wraith | 2,54 | 1,33 | 0,70 | 1,32 |
| Vindicta | 2,46 | 1,24 | 0,67 | 1,28 |
| Deadman Danny | 2,33 | 1,14 | 0,65 | 1,25 |
| Kelvin | 2,47 | 1,23 | 0,63 | 1,20 |
| Haze | 2,45 | 1,23 | 0,61 | 1,15 |
| Paige | 2,28 | 1,08 | 0,58 | 1,11 |
| Celeste | 2,29 | 1,11 | 0,58 | 1,10 |
| Infernus | 2,32 | 1,13 | 0,57 | 1,08 |
| Sinclair | 2,35 | 1,14 | 0,57 | 1,08 |
| Warden | 2,34 | 1,14 | 0,56 | 1,08 |
| Baba | 2,38 | 1,12 | 0,56 | 1,07 |
| Grey Talon | 2,28 | 1,07 | 0,56 | 1,06 |
| Seven | 2,28 | 1,13 | 0,55 | 1,06 |
| Mirage | 2,12 | 1,03 | 0,55 | 1,06 |
| Silver | 2,25 | 1,07 | 0,55 | 1,05 |
| Mina | 2,23 | 1,07 | 0,55 | 1,04 |
| Graves | 2,32 | 1,10 | 0,54 | 1,04 |
| Venator | 2,19 | 1,07 | 0,54 | 1,03 |
| Pocket | 2,20 | 1,06 | 0,53 | 1,01 |
| Rem | 2,23 | 1,05 | 0,53 | 1,01 |
| McGinnis | 2,26 | 1,06 | 0,52 | 1,00 |
| Ivy | 2,23 | 1,05 | 0,52 | 0,99 |
| Lady Geist | 2,17 | 1,03 | 0,52 | 0,98 |
| Bebop | 2,09 | 0,98 | 0,51 | 0,97 |
| Viscous | 2,14 | 1,00 | 0,49 | 0,94 |
| Shiv | 2,11 | 0,97 | 0,47 | 0,90 |
| The Doorman | 2,07 | 0,93 | 0,47 | 0,90 |
| Drifter | 2,04 | 0,91 | 0,45 | 0,86 |
| Violet | 2,00 | 0,90 | 0,44 | 0,83 |
| Paradox | 2,04 | 0,88 | 0,42 | 0,80 |
| Yamato | 2,01 | 0,89 | 0,42 | 0,80 |
| Dynamo | 2,00 | 0,89 | 0,41 | 0,79 |
| Holliday | 1,96 | 0,87 | 0,41 | 0,79 |
| Abrams | 1,98 | 0,85 | 0,41 | 0,79 |
| Rat King | 1,96 | 0,88 | 0,40 | 0,77 |
| Mo & Krill | 1,93 | 0,82 | 0,39 | 0,75 |
| Billy | 2,00 | 0,87 | 0,39 | 0,74 |
| Apollo | 1,84 | 0,77 | 0,37 | 0,71 |
| Calico | 1,78 | 0,73 | 0,34 | 0,65 |
| Lash | 1,77 | 0,72 | 0,33 | 0,63 |

Les mêmes souls valent moins à mesure que la partie avance, car elles pèsent moins dans le total. L'écart entre héros dit à qui le modèle prête le plus de valeur par soul, pas pourquoi : un build qui se renforce avec les souls, mais aussi l'information que portent ces souls (un soutien riche signale souvent une équipe qui domine). C'est une association, pas un effet causal.

## Résultats du modèle complet sur le test

| Modèle | Log loss | Brier | Précision | ECE |
|---|---|---|---|---|
| Constante 0,5 | 0.6931 | 0.2500 | 50.3% | 0.0028 |
| Régression logistique | 0.5217 | 0.1772 | 72.4% | 0.0089 |
| LightGBM | 0.5206 | 0.1766 | 72.5% | 0.0054 |
| Régression logistique calibrée | 0.5214 | 0.1771 | 72.4% | 0.0020 |
| LightGBM calibré | 0.5205 | 0.1766 | 72.5% | 0.0021 |
| Logistique du WPA sans souls par héros, calibrée | 0.5232 | 0.1777 | 72.3% | 0.0020 |
| Logistique sans objets, calibrée (WPA) | 0.5228 | 0.1775 | 72.3% | 0.0019 |

Plus bas vaut mieux pour le log loss, le Brier et l'ECE (erreur de calibration). La régression logistique est entraînée sur un état toutes les 3 minutes, avec les interactions avec le temps.

## Par phase de jeu

| Phase | États | Règle « plus riche » | Logistique : log loss | Logistique : précision | LightGBM calibré : log loss | LightGBM calibré : précision |
|---|---|---|---|---|---|---|
| 0–5 min | 123,368 | 53.4% | 0.6612 | 60.2% | 0.6576 | 60.6% |
| 5–10 min | 154,138 | 59.2% | 0.6299 | 64.2% | 0.6290 | 64.2% |
| 10–15 min | 153,627 | 62.9% | 0.5946 | 67.9% | 0.5937 | 67.9% |
| 15–20 min | 152,700 | 66.0% | 0.5557 | 71.0% | 0.5550 | 70.9% |
| 20–25 min | 150,608 | 70.8% | 0.4933 | 75.5% | 0.4925 | 75.5% |
| 25–30 min | 140,784 | 74.6% | 0.4183 | 79.9% | 0.4167 | 80.1% |
| 30–40 min | 172,401 | 76.5% | 0.3648 | 83.1% | 0.3637 | 83.2% |
| 40–+ min | 45,537 | 67.9% | 0.4262 | 79.6% | 0.4256 | 79.7% |

## Précision à minute fixe

| Minute | Matchs | Règle « plus riche » | Logistique | LightGBM calibré |
|---|---|---|---|---|
| 5 | 30,840 | 56.9% | 62.2% | 62.6% |
| 10 | 30,783 | 62.0% | 66.6% | 66.6% |
| 15 | 30,629 | 66.1% | 69.6% | 69.6% |
| 20 | 30,353 | 71.0% | 73.8% | 73.8% |
| 30 | 25,055 | 79.5% | 82.2% | 82.4% |

La règle « plus riche » compte une égalité de net worth (aucun instantané avant 3 min) comme un demi-point. À titre indicatif, Deadlock Power Curves annonce 72 % à 15 min et 82 % à 30 min. Ce chiffre n'est pas directement comparable : autres données, autre période, autres modes de jeu, chiffres auto-déclarés.

## Calibration (LightGBM calibré, déciles de probabilité prédite)

| Probabilité prédite moyenne | Taux de victoire observé | États |
|---|---|---|
| 0.042 | 0.044 | 110,104 |
| 0.178 | 0.184 | 110,045 |
| 0.295 | 0.297 | 111,645 |
| 0.387 | 0.382 | 106,557 |
| 0.459 | 0.462 | 111,244 |
| 0.536 | 0.534 | 108,596 |
| 0.608 | 0.612 | 109,003 |
| 0.702 | 0.703 | 109,115 |
| 0.820 | 0.815 | 107,813 |
| 0.956 | 0.953 | 109,041 |

## Importance des variables (LightGBM complet, part du gain)

| Famille | Part du gain |
|---|---|
| état de jeu | 56.1% |
| objets | 10.6% |
| rang | 3.0% |
| draft | 14.1% |
| souls par héros | 11.5% |
| objets possédés | 4.6% |

| Variable (hors draft, les 25 premières) | Part du gain |
|---|---|
| net_worth_share | 15.8% |
| item_value_diff | 10.6% |
| net_worth_diff | 8.6% |
| lost_tier2_diff | 6.1% |
| deaths_since_snap_diff | 5.3% |
| deaths_diff | 4.4% |
| lost_barracks_diff | 3.2% |
| level_diff | 3.2% |
| lost_shield_gen_diff | 3.0% |
| respawn_wait_s_diff | 1.7% |
| rank_avg_diff | 1.5% |
| average_badge | 1.4% |
| dead_diff | 1.0% |
| souls de Graves | 0.8% |
| rank_max_diff | 0.8% |
| rank_min_diff | 0.8% |
| souls de Seven | 0.7% |
| souls de Haze | 0.6% |
| rejuv_active_diff | 0.6% |
| souls de Paige | 0.5% |
| souls de Lady Geist | 0.5% |
| lost_titan_diff | 0.5% |
| souls de Bebop | 0.5% |
| souls de Victor | 0.4% |
| souls de McGinnis | 0.4% |

| Héros les plus utilisés par le modèle | Part du gain |
|---|---|
| Graves | 0.94% |
| Haze | 0.87% |
| Paige | 0.82% |
| Seven | 0.80% |
| Lady Geist | 0.76% |
| Mina | 0.59% |
| Pocket | 0.54% |
| Bebop | 0.53% |
