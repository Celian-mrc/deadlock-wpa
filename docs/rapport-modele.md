# Rapport du modèle de probabilité de victoire

*Généré par `scripts/train_model.py` le 2026-12-19 12:41 UTC. Ne pas modifier à la main : relancer le script.*

## Données

| Rôle | Période | Journées | Matchs | États |
|---|---|---|---|---|
| train | 2026-11-05 → 2026-11-25 | 13 | 35,502 | 1,282,697 |
| valid | 2026-11-27 → 2026-11-30 | 3 | 7,942 | 288,461 |
| calib | 2026-12-01 → 2026-12-03 | 3 | 6,584 | 233,668 |
| test | 2026-12-05 → 2026-12-17 | 6 | 18,818 | 668,657 |

Un état par minute de jeu, de la minute 1 jusqu'à la fin du match (exclue). Les journées de test sont postérieures à toutes les autres : le modèle n'a jamais vu ces parties ni leurs patchs.

## Ce qu'apporte chaque famille de variables (LightGBM non calibré, test)

| Variables | Log loss | Précision | Log loss 0–10 min | Log loss 10–20 min | Log loss 20 min et + |
|---|---|---|---|---|---|
| État de jeu seul | 0.5522 | 69.3% | 0.6728 | 0.6118 | 0.4511 |
| + objets | 0.5512 | 69.4% | 0.6726 | 0.6110 | 0.4494 |
| + rang | 0.5517 | 69.5% | 0.6707 | 0.6111 | 0.4514 |
| + draft | 0.5292 | 71.8% | 0.6514 | 0.5816 | 0.4315 |
| Complet | 0.5273 | 71.9% | 0.6492 | 0.5794 | 0.4300 |

État de jeu : économie, morts, structures, Mid-Boss, abandons. Objets : valeur des objets du magasin possédés, à la seconde. Rang : rang individuel avant le match, moyenne, maximum et minimum par équipe. Draft : les 44 héros, codés +1 chez Team0 et -1 chez Team1.

## Résultats du modèle complet sur le test

| Modèle | Log loss | Brier | Précision | ECE |
|---|---|---|---|---|
| Constante 0,5 | 0.6931 | 0.2500 | 50.5% | 0.0049 |
| Régression logistique | 0.5245 | 0.1783 | 72.2% | 0.0122 |
| LightGBM | 0.5273 | 0.1793 | 71.9% | 0.0080 |
| Régression logistique calibrée | 0.5240 | 0.1781 | 72.2% | 0.0043 |
| LightGBM calibré | 0.5271 | 0.1793 | 71.9% | 0.0038 |
| Logistique sans objets, calibrée (WPA) | 0.5252 | 0.1786 | 72.1% | 0.0041 |

Plus bas vaut mieux pour le log loss, le Brier et l'ECE (erreur de calibration). La régression logistique est entraînée sur un état toutes les 3 minutes, avec les interactions avec le temps.

## Par phase de jeu

| Phase | États | Règle « plus riche » | Logistique : log loss | Logistique : précision | LightGBM calibré : log loss | LightGBM calibré : précision |
|---|---|---|---|---|---|---|
| 0–5 min | 75,272 | 53.1% | 0.6672 | 59.6% | 0.6652 | 59.3% |
| 5–10 min | 94,068 | 58.9% | 0.6350 | 63.8% | 0.6353 | 63.6% |
| 10–15 min | 93,843 | 62.9% | 0.5986 | 67.4% | 0.5999 | 67.1% |
| 15–20 min | 93,299 | 66.1% | 0.5564 | 70.7% | 0.5589 | 70.5% |
| 20–25 min | 92,105 | 70.2% | 0.4952 | 75.2% | 0.4988 | 75.1% |
| 25–30 min | 86,130 | 74.6% | 0.4184 | 80.2% | 0.4231 | 79.9% |
| 30–40 min | 105,465 | 76.1% | 0.3671 | 83.2% | 0.3716 | 82.8% |
| 40–+ min | 28,475 | 67.8% | 0.4325 | 79.4% | 0.4421 | 78.7% |

## Précision à minute fixe

| Minute | Matchs | Règle « plus riche » | Logistique | LightGBM calibré |
|---|---|---|---|---|
| 5 | 18,818 | 56.1% | 61.6% | 61.4% |
| 10 | 18,797 | 61.4% | 65.8% | 65.8% |
| 15 | 18,706 | 66.2% | 69.7% | 69.5% |
| 20 | 18,571 | 70.4% | 73.5% | 73.6% |
| 30 | 15,360 | 79.3% | 82.1% | 81.8% |

La règle « plus riche » compte une égalité de net worth (aucun instantané avant 3 min) comme un demi-point. À titre indicatif, Deadlock Power Curves annonce 72 % à 15 min et 82 % à 30 min. Ce chiffre n'est pas directement comparable : autres données, autre période, autres modes de jeu, chiffres auto-déclarés.

## Calibration (LightGBM calibré, déciles de probabilité prédite)

| Probabilité prédite moyenne | Taux de victoire observé | États |
|---|---|---|
| 0.051 | 0.049 | 67,086 |
| 0.195 | 0.188 | 69,285 |
| 0.308 | 0.305 | 66,052 |
| 0.398 | 0.395 | 76,456 |
| 0.468 | 0.461 | 56,375 |
| 0.538 | 0.532 | 76,422 |
| 0.608 | 0.608 | 57,805 |
| 0.689 | 0.695 | 66,008 |
| 0.803 | 0.804 | 67,391 |
| 0.948 | 0.951 | 65,777 |

## Importance des variables (LightGBM complet, part du gain)

| Famille | Part du gain |
|---|---|
| état de jeu | 61.0% |
| objets | 11.3% |
| rang | 3.2% |
| draft | 24.6% |

| Variable (hors draft) | Part du gain |
|---|---|
| net_worth_share | 15.8% |
| net_worth_diff | 13.4% |
| item_value_diff | 11.2% |
| lost_tier2_diff | 6.2% |
| deaths_diff | 5.5% |
| deaths_since_snap_diff | 5.5% |
| lost_shield_gen_diff | 3.3% |
| lost_barracks_diff | 3.2% |
| respawn_wait_s_diff | 1.9% |
| rank_avg_diff | 1.7% |
| average_badge | 1.4% |
| level_diff | 1.3% |
| dead_diff | 0.8% |
| rank_min_diff | 0.8% |
| rank_max_diff | 0.7% |
| rejuv_active_diff | 0.6% |
| lost_titan_diff | 0.5% |
| lost_since_snap_diff | 0.3% |
| lost_tier1_diff | 0.3% |
| abandons_diff | 0.2% |
| t_min | 0.2% |
| ability_points_diff | 0.1% |
| max_net_worth_diff | 0.1% |
| midboss_since_snap_diff | 0.1% |
| assists_diff | 0.0% |
| items_t4_diff | 0.0% |
| info_age_s | 0.0% |
| midboss_diff | 0.0% |
| midboss_kills_diff | 0.0% |
| item_value_since_snap_diff | 0.0% |

| Héros les plus utilisés par le modèle | Part du gain |
|---|---|
| Graves | 1.94% |
| Paige | 1.50% |
| Lady Geist | 1.49% |
| Seven | 1.26% |
| Venator | 1.18% |
| Kelvin | 1.17% |
| Victor | 1.02% |
| Mina | 0.97% |
