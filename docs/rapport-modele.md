# Rapport du modèle de probabilité de victoire

*Généré par `scripts/train_model.py` le 2026-12-19 14:22 UTC. Ne pas modifier à la main : relancer le script.*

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
| Complet | 0.5237 | 72.3% | 0.6443 | 0.5768 | 0.4261 |

État de jeu : économie, morts, structures, Mid-Boss, abandons. Objets : valeur des objets du magasin possédés, à la seconde. Rang : rang individuel avant le match, moyenne, maximum et minimum par équipe. Draft : les 44 héros, codés +1 chez Team0 et -1 chez Team1.

## Résultats du modèle complet sur le test

| Modèle | Log loss | Brier | Précision | ECE |
|---|---|---|---|---|
| Constante 0,5 | 0.6931 | 0.2500 | 50.3% | 0.0028 |
| Régression logistique | 0.5222 | 0.1773 | 72.4% | 0.0096 |
| LightGBM | 0.5237 | 0.1778 | 72.3% | 0.0066 |
| Régression logistique calibrée | 0.5219 | 0.1772 | 72.4% | 0.0017 |
| LightGBM calibré | 0.5236 | 0.1778 | 72.3% | 0.0034 |
| Logistique sans objets, calibrée (WPA) | 0.5232 | 0.1777 | 72.3% | 0.0020 |

Plus bas vaut mieux pour le log loss, le Brier et l'ECE (erreur de calibration). La régression logistique est entraînée sur un état toutes les 3 minutes, avec les interactions avec le temps.

## Par phase de jeu

| Phase | États | Règle « plus riche » | Logistique : log loss | Logistique : précision | LightGBM calibré : log loss | LightGBM calibré : précision |
|---|---|---|---|---|---|---|
| 0–5 min | 123,368 | 53.4% | 0.6627 | 60.0% | 0.6610 | 60.3% |
| 5–10 min | 154,138 | 59.2% | 0.6304 | 64.1% | 0.6304 | 64.0% |
| 10–15 min | 153,627 | 62.9% | 0.5953 | 67.8% | 0.5953 | 67.8% |
| 15–20 min | 152,700 | 66.0% | 0.5567 | 70.9% | 0.5582 | 70.7% |
| 20–25 min | 150,608 | 70.8% | 0.4937 | 75.5% | 0.4959 | 75.3% |
| 25–30 min | 140,784 | 74.6% | 0.4180 | 79.9% | 0.4200 | 79.9% |
| 30–40 min | 172,401 | 76.5% | 0.3648 | 83.1% | 0.3679 | 83.0% |
| 40–+ min | 45,537 | 67.9% | 0.4258 | 79.7% | 0.4326 | 79.2% |

## Précision à minute fixe

| Minute | Matchs | Règle « plus riche » | Logistique | LightGBM calibré |
|---|---|---|---|---|
| 5 | 30,840 | 56.9% | 62.1% | 62.1% |
| 10 | 30,783 | 62.0% | 66.6% | 66.5% |
| 15 | 30,629 | 66.1% | 69.7% | 69.4% |
| 20 | 30,353 | 71.0% | 73.7% | 73.5% |
| 30 | 25,055 | 79.5% | 82.3% | 82.1% |

La règle « plus riche » compte une égalité de net worth (aucun instantané avant 3 min) comme un demi-point. À titre indicatif, Deadlock Power Curves annonce 72 % à 15 min et 82 % à 30 min. Ce chiffre n'est pas directement comparable : autres données, autre période, autres modes de jeu, chiffres auto-déclarés.

## Calibration (LightGBM calibré, déciles de probabilité prédite)

| Probabilité prédite moyenne | Taux de victoire observé | États |
|---|---|---|
| 0.047 | 0.048 | 113,673 |
| 0.187 | 0.191 | 109,885 |
| 0.305 | 0.303 | 113,410 |
| 0.392 | 0.389 | 107,768 |
| 0.461 | 0.467 | 105,758 |
| 0.536 | 0.536 | 110,760 |
| 0.608 | 0.611 | 105,242 |
| 0.694 | 0.700 | 109,018 |
| 0.816 | 0.813 | 111,048 |
| 0.955 | 0.951 | 106,601 |

## Importance des variables (LightGBM complet, part du gain)

| Famille | Part du gain |
|---|---|
| état de jeu | 59.0% |
| objets | 11.0% |
| rang | 3.9% |
| draft | 26.1% |

| Variable (hors draft) | Part du gain |
|---|---|
| net_worth_share | 14.7% |
| net_worth_diff | 13.0% |
| item_value_diff | 11.0% |
| lost_tier2_diff | 6.5% |
| deaths_since_snap_diff | 5.7% |
| deaths_diff | 3.9% |
| lost_barracks_diff | 3.4% |
| lost_shield_gen_diff | 3.1% |
| average_badge | 2.1% |
| rank_avg_diff | 1.9% |
| respawn_wait_s_diff | 1.9% |
| level_diff | 1.1% |
| rank_max_diff | 1.0% |
| rank_min_diff | 1.0% |
| dead_diff | 0.9% |
| rejuv_active_diff | 0.6% |
| lost_titan_diff | 0.5% |
| lost_since_snap_diff | 0.3% |
| t_min | 0.3% |
| lost_tier1_diff | 0.2% |
| abandons_diff | 0.2% |
| max_net_worth_diff | 0.1% |
| midboss_since_snap_diff | 0.1% |
| ability_points_diff | 0.1% |
| assists_diff | 0.1% |
| items_t4_diff | 0.0% |
| midboss_kills_diff | 0.0% |
| info_age_s | 0.0% |
| item_value_since_snap_diff | 0.0% |
| midboss_diff | 0.0% |

| Héros les plus utilisés par le modèle | Part du gain |
|---|---|
| Graves | 1.76% |
| Seven | 1.42% |
| Haze | 1.41% |
| Paige | 1.39% |
| Lady Geist | 1.26% |
| Bebop | 0.99% |
| Kelvin | 0.89% |
| Victor | 0.89% |
