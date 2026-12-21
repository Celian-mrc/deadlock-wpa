# Partager un kill selon la contribution au combat fatal

*Généré par `scripts/kill_sharing_study.py` le 2026-12-21 11:49 UTC. Ne pas modifier à la main : relancer le script.*

## Données

- **1,987 parties classées** du 2026-12-07 au 2026-12-16 (exclu) : toutes les parties de 50 joueurs tirés au hasard parmi ceux qui ont joué au moins 25 parties sur la période. Le modèle n'a vu aucune de ces journées à l'entraînement.
- Pour chacune, les métadonnées complètes de Valve : matrice de dégâts, soins et contrôles par tranche de 180 s, et trajectoires à la seconde. **146,186 kills de joueurs**, dont 97,0 % avec une contribution reconstituée ; les autres gardent la règle du projet.

## Méthode

Pour chaque kill, la contribution de chaque coéquipier du tueur pendant le combat fatal (les `time_to_kill_s` + 1 secondes avant la mort) est reconstituée à la seconde (`scripts/kill_contribution.py`) :

- **dégâts** : ses dégâts sur la victime dans la tranche de 180 s, répartis sur les secondes où il est à moins de 2,500 unités de la victime pendant qu'elle perd des points de vie ;
- **soins** : ses soins aux alliés qui combattent près de la victime, répartis sur les secondes où ils regagnent des points de vie à sa portée (les soins sur soi ne comptent pas) ;
- **contrôles** : ses contrôles sur la victime, pondérés (étourdissement, sommeil, peur : 1 ; enracinement, silence, désarmement, attache : 0,5 ; ralentissement : 0,2) ; une seconde de contrôle vaut une seconde des dégâts de l'équipe sur la victime pendant le combat.

Le gain du kill est partagé au prorata. La somme des WPA de chaque équipe ne change pas.

## 1. Validation sur des démos

Les démos enregistrent chaque coup : qui frappe qui, combien, à quel instant. Sur 3 parties (démos extraites avec `scripts/demo_extract.py`), on compare la part de chaque coéquipier dans les dégâts du combat fatal : vérité, reconstruction à la seconde et simple tranche de 180 s.

| Kills | Nombre | Premier contributeur retrouvé (seconde / tranche) | Écart moyen des parts (seconde / tranche) | Dégâts reconstitués / réels |
|---|---|---|---|---|
| Tous | 285 | 82 % / 73 % | 0.13 / 0.23 | 0.97 |
| Une seule mort dans la tranche | 196 | 84 % / 76 % | 0.11 / 0.20 | 0.97 |
| Plusieurs morts dans la tranche | 89 | 76 % / 67 % | 0.18 / 0.31 | 0.97 |

- L'écart des parts est la moitié de la somme des écarts absolus : 0 = parts identiques, 1 = opposées.
- Dans la vérité, le tueur n'est le premier contributeur aux dégâts que dans 58 % des kills.

## 2. Comment le jeu attribue une assistance

- 22 % des 578 assistances des démos vont à des joueurs qui n'ont pas touché la victime dans ses 10 dernières secondes.
- Distance à la victime au moment du kill : les assistants sans dégâts sont à 1,302 unités en médiane et 2,087 au 95e centile ; les coéquipiers vivants non crédités, à 2,922 unités au 5e centile. Le jeu crédite tout coéquipier proche de la victime, comme l'annonce le wiki.

## 3. Les règles comparées

La fiabilité d'une partie est mesurée sur les 2,730 joueurs d'au moins 2 parties de l'échantillon, la corrélation pair/impair sur les 50 joueurs tirés au hasard (mesures corrigées du héros). Comme dans l'étude des joueurs, plus la fiabilité est haute, moins il faut de parties pour juger un joueur. Les intervalles de la fiabilité viennent de 2,000 rééchantillonnages des joueurs ; l'écart avec la règle du projet est calculé sur les mêmes rééchantillonnages.

| Règle | Part du crédit des kills pour les coéquipiers du tueur | Fiabilité d'une partie (IC 95 %) | Écart avec la règle du projet (IC 95 %) | Parties pour 0,8 | Pair / impair (IC 95 %) |
|---|---|---|---|---|---|
| Tueur et assistants à égalité (règle du projet) | 61 % | 0.075 (0.049 à 0.102) | — | 49 | 0.67 (0.48 à 0.80) |
| Le tueur compte double | 45 % | 0.079 (0.052 à 0.106) | -0.002 à +0.010 | 46 | 0.71 (0.54 à 0.83) |
| Tueur seul | 0 % | 0.069 (0.042 à 0.097) | -0.026 à +0.015 | 54 | 0.74 (0.59 à 0.85) |
| Selon les dégâts du combat fatal | 51 % | 0.079 (0.052 à 0.106) | -0.012 à +0.018 | 47 | 0.71 (0.53 à 0.82) |
| Dégâts + soins | 52 % | 0.081 (0.054 à 0.109) | -0.009 à +0.020 | 45 | 0.71 (0.54 à 0.83) |
| Dégâts + soins + contrôles | 52 % | 0.081 (0.054 à 0.109) | -0.008 à +0.019 | 45 | 0.70 (0.53 à 0.82) |
| Idem, contrôles comptés double (sensibilité) | 53 % | 0.080 (0.053 à 0.108) | -0.009 à +0.018 | 46 | 0.69 (0.52 à 0.81) |

Aucune règle ne se distingue nettement de la règle du projet : tous les intervalles de l'écart contiennent 0. Cet échantillon ne permet pas de les départager sur la stabilité.

La valeur prédictive, critère principal de l'étude des joueurs, demanderait les métadonnées de presque toutes les parties de la période : elle n'est pas mesurée ici.

## 4. Par héros

![WPA moyen par héros selon la règle du projet et selon la contribution](img/etude-partage-kills.png)

WPA individuel moyen par partie, en points de pourcentage. Héros qui gagnent le plus à la contribution :

| Héros | À égalité | Tueur seul | Dégâts | + soins | + contrôles | Parties |
|---|---|---|---|---|---|---|
| Haze | +6.1 | +15.0 | +12.3 | +11.7 | +11.7 | 1,084 |
| Vyper | +9.4 | +17.5 | +14.2 | +13.8 | +13.3 | 299 |
| Drifter | +2.2 | +8.7 | +7.5 | +6.9 | +6.0 | 972 |
| Venator | +7.3 | +13.4 | +12.2 | +11.6 | +10.7 | 790 |
| Lady Geist | +4.6 | +3.2 | +7.8 | +7.3 | +7.2 | 553 |
| Warden | +7.0 | +11.1 | +9.9 | +9.3 | +9.2 | 570 |

Héros qui perdent le plus :

| Héros | À égalité | Tueur seul | Dégâts | + soins | + contrôles | Parties |
|---|---|---|---|---|---|---|
| Paige | +8.8 | -3.3 | +0.4 | +2.0 | +3.5 | 727 |
| Nurse Harrow | +6.2 | -6.2 | -4.6 | +2.8 | +2.6 | 371 |
| Rat King | +8.2 | +1.1 | +4.1 | +3.7 | +4.6 | 457 |
| Rem | +10.5 | -1.2 | -0.2 | +5.9 | +7.1 | 460 |
| Bebop | +2.7 | -0.3 | +1.2 | +0.7 | -0.2 | 1,035 |
| Mirage | +8.0 | +9.5 | +6.2 | +5.7 | +5.0 | 212 |

## Limites

- Les boucliers donnés aux alliés ne sont pas dans la matrice de Valve : les héros qui protègent par des boucliers restent sous-évalués.
- Les poids des contrôles et leur conversion en dégâts sont des choix ; les compter double change peu les résultats (dernière ligne du tableau).
- Le recalage des trajectoires reste incertain de plus de 2 s pour une partie des joueurs, et la répartition à la seconde suppose que les dégâts suivent la perte de points de vie de la victime.
- Les sauvetages (alliés soustraits à une mort probable) ne passent pas par les kills : voir docs/etude-sauvetages.md.

*Calcul : 437 s.*
