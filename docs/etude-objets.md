# Étude : ce que vaut chaque objet du magasin

*Généré par `scripts/item_study.py` le 2026-12-20 23:57 UTC (14 min). Ne pas modifier à la main : relancer le script.*

Acheter un objet ne crée pas de valeur en soi : on dépense des souls déjà gagnées. C'est pourquoi le modèle du WPA ignore les objets. Mais à souls égales, tous les choix ne se valent pas : cette étude mesure, pour chaque objet du magasin, si ses acheteurs gagnent plus souvent que ceux qui, dans la même situation, ont acheté autre chose.

## En bref

- **Les objets se distinguent nettement.** D'un objet à l'autre, le WPA varie de 0,60 point (écart type), quand l'incertitude de mesure n'est que de 0,10 point. Mesuré sur deux moitiés disjointes des parties, le classement se reproduit presque à l'identique (corrélation 0,97).
- **Les meilleurs** : Torment Pulse (+2,0), Cheat Death (+1,7), Magic Carpet (+1,7). **Les pires** : Golden Goose Egg (−2,5), Disarming Hex (−2,1), Fury Trance (−2,0).
- **La valeur d'un objet dépend du héros** : pour un même objet, elle varie de 0,81 point (écart type) d'un héros à l'autre, plus encore que d'un objet à l'autre.
- **deadlock-api trouve presque la même chose** avec son propre modèle (corrélation 0,91 objet par objet, 0,87 par héros et objet).
- **Ce n'est pas un effet causal** : un objet acheté dans des situations que le modèle ne voit pas (un adversaire très fort, une composition précise) hérite de leurs résultats. Voir les limites.

## Données et méthode

Toutes les parties classées du 2026-12-07 au 2026-12-15 (360 192 parties), que le modèle n'a jamais vues : 72 966 734 achats d'objets du magasin. Un objet revendu moins de 15 s après l'achat n'est pas un choix (annulation, ou composant absorbé par l'objet acheté dans la foulée) : il reste 70 125 888 achats, dont 70 125 579 ont un point de comparaison.

1. **Probabilité de victoire à l'achat** : celle de l'équipe de l'acheteur, à la seconde de l'achat, par le modèle du WPA (état de jeu, souls par héros, draft, rangs ; pas d'objets).
2. **Écart au modèle** : victoire (1 ou 0) moins cette probabilité. Il dit si l'équipe a fait mieux ou moins bien que prévu ensuite. En moyenne, il vaut +0,29 point sur ces achats.
3. **À situation égale** : on compare cet écart à celui des autres objets achetés dans la même situation, c'est-à-dire même héros, même palier, même tranche de 5 minutes et même dixième de probabilité de victoire. Le WPA d'un objet est la moyenne de ces différences.

**+1,0** veut dire que les équipes de ses acheteurs ont gagné 1 point de pourcentage plus souvent qu'avec les autres objets achetés dans les mêmes situations. L'intervalle de confiance à 95 % regroupe les achats d'une même équipe dans une même partie, qui partagent le même résultat.

### Pourquoi pas le taux de victoire ?

Les gros objets s'achètent quand on a des souls, donc souvent quand on mène :

| Palier | Achats | Taux de victoire des acheteurs | Probabilité de victoire à l'achat | Moment moyen de l'achat |
|---|---|---|---|---|
| 1 | 17 046 270 | 49,8 % | 49,9 % | 6 min |
| 2 | 22 347 673 | 50,5 % | 50,2 % | 14 min |
| 3 | 18 539 118 | 50,6 % | 50,2 % | 21 min |
| 4 | 12 192 518 | 55,3 % | 54,6 % | 30 min |

Un objet de palier 4 « gagne » plus de la moitié du temps avant même d'agir. Le WPA retire cet avantage en comparant l'acheteur à ceux qui, dans la même situation, ont choisi autre chose.

## Les objets se distinguent-ils vraiment ?

- **Reproductibilité.** Les WPA mesurés sur les parties paires et sur les parties impaires (deux moitiés sans aucune partie commune) ont une corrélation de 0,97 sur 156 objets.
- **Stabilité dans le temps.** Du 2026-12-07 au 2026-12-10, puis du 2026-12-11 au 2026-12-15 : corrélation 0,96 sur 156 objets. Il n'y a pas eu de grand changement d'équilibrage pendant la période.
- **Signal et bruit.** Hors bruit de mesure, les objets s'écartent de 0,60 point en écart type ; l'erreur type moyenne d'un objet est de 0,10 point.
- **Indépendance du modèle.** Avec le modèle précédent (sans les souls par héros), sur les jours du 2026-12-07 au 2026-12-13, les WPA d'objets ont une corrélation de 0,999 avec ceux d'aujourd'hui ; le plus grand écart est de 0,12 point.

## Le classement

![WPA des objets en tête et en queue du classement](img/etude-objets.png)

Objets d'au moins 1 000 achats ; la table complète est dans [`donnees/wpa-objets.csv`](donnees/wpa-objets.csv).

### Les 12 meilleurs

| Objet | Palier | Emplacement | Achats | Victoires des acheteurs | Probabilité à l'achat | Écart brut | WPA à situation égale (IC 95 %) |
|---|---|---|---|---|---|---|---|
| Torment Pulse | 3 | esprit | 522 175 | 52,2 % | 50,3 % | +1,8 | +2,0 (+1,8 à +2,1) |
| Cheat Death | 4 | vitalité | 156 521 | 56,2 % | 54,3 % | +2,0 | +1,7 (+1,5 à +1,9) |
| Magic Carpet | 4 | esprit | 65 333 | 58,2 % | 55,8 % | +2,4 | +1,7 (+1,4 à +2,0) |
| Enchanter's Emblem | 2 | vitalité | 891 930 | 51,7 % | 50,1 % | +1,6 | +1,3 (+1,2 à +1,5) |
| Indomitable | 4 | vitalité | 380 263 | 55,6 % | 53,8 % | +1,8 | +1,2 (+1,1 à +1,4) |
| Weapon Shielding | 2 | vitalité | 186 061 | 51,0 % | 49,5 % | +1,5 | +1,1 (+0,9 à +1,3) |
| Spirit Resilience | 3 | vitalité | 1 071 406 | 50,4 % | 48,9 % | +1,4 | +1,1 (+1,0 à +1,2) |
| Heroic Aura | 3 | arme | 114 641 | 53,4 % | 52,0 % | +1,4 | +1,1 (+0,9 à +1,4) |
| Healbane | 2 | vitalité | 1 206 187 | 50,3 % | 49,0 % | +1,3 | +1,0 (+0,9 à +1,2) |
| Silencer | 4 | arme | 260 951 | 59,6 % | 58,0 % | +1,7 | +1,0 (+0,8 à +1,1) |
| Frenzy | 4 | arme | 68 299 | 61,0 % | 59,2 % | +1,8 | +1,0 (+0,7 à +1,2) |
| Rebuttal | 1 | vitalité | 120 821 | 48,3 % | 47,4 % | +0,9 | +0,9 (+0,6 à +1,2) |

### Les 12 moins bons

| Objet | Palier | Emplacement | Achats | Victoires des acheteurs | Probabilité à l'achat | Écart brut | WPA à situation égale (IC 95 %) |
|---|---|---|---|---|---|---|---|
| Golden Goose Egg | 1 | esprit | 86 513 | 47,1 % | 49,4 % | −2,4 | −2,5 (−2,8 à −2,2) |
| Disarming Hex | 3 | esprit | 119 599 | 41,1 % | 42,8 % | −1,6 | −2,1 (−2,4 à −1,9) |
| Fury Trance | 3 | vitalité | 37 913 | 50,8 % | 51,8 % | −1,1 | −2,0 (−2,4 à −1,5) |
| Healing Rite | 1 | vitalité | 188 087 | 49,0 % | 50,8 % | −1,8 | −1,9 (−2,1 à −1,7) |
| Cursed Relic | 4 | esprit | 160 590 | 49,5 % | 50,5 % | −1,0 | −1,8 (−2,0 à −1,6) |
| Silence Wave | 3 | esprit | 30 765 | 47,1 % | 48,2 % | −1,1 | −1,7 (−2,2 à −1,3) |
| Rusted Barrel | 1 | esprit | 125 650 | 45,4 % | 47,0 % | −1,6 | −1,7 (−2,0 à −1,4) |
| Metal Skin | 3 | vitalité | 119 042 | 38,2 % | 39,3 % | −1,1 | −1,6 (−1,8 à −1,3) |
| Kinetic Dash | 2 | arme | 154 757 | 49,8 % | 50,7 % | −0,9 | −1,5 (−1,8 à −1,3) |
| Rescue Beam | 3 | vitalité | 91 702 | 49,9 % | 50,9 % | −1,0 | −1,5 (−1,7 à −1,2) |
| Slowing Hex | 2 | esprit | 490 686 | 48,6 % | 49,6 % | −1,1 | −1,4 (−1,5 à −1,2) |
| Radiant Regeneration | 3 | esprit | 235 700 | 48,7 % | 49,7 % | −1,0 | −1,2 (−1,4 à −1,0) |

L'écart brut (victoires moins probabilité à l'achat) mélange l'objet et le héros, le moment et le palier ; le WPA compare à situation égale.

## Selon le héros

Le même objet ne vaut pas la même chose sur tous les héros : hors bruit de mesure, sa valeur varie de 0,81 point (écart type) d'un héros à l'autre. Pour ne pas prendre le bruit des paires rares pour un effet, la valeur d'un héros est rapprochée de celle de l'objet d'autant plus qu'il en a acheté peu (Bayes empirique) : une paire rare garde surtout la valeur de l'objet, une paire fréquente garde la sienne.

| Héros (les plus joués) | Parties | Meilleurs objets | Moins bons objets |
|---|---|---|---|
| Haze | 193 372 | Enchanter's Emblem (+3,3), Battle Vest (+1,7), Silencer (+1,5) | Kinetic Dash (−3,2), Healing Rite (−2,8), Golden Goose Egg (−2,8) |
| Drifter | 177 666 | Headshot Booster (+1,9), Hollow Point (+1,7), Cheat Death (+1,4) | Disarming Hex (−2,5), Improved Spirit (−2,2), Extra Spirit (−2,1) |
| Bebop | 172 816 | Battle Vest (+2,3), Headshot Booster (+1,8), Rebuttal (+1,6) | Golden Goose Egg (−3,3), Healing Rite (−3,0), Cursed Relic (−2,0) |
| Lash | 171 180 | Magic Carpet (+3,6), Bullet Resist Shredder (+1,8), Battle Vest (+1,5) | Cursed Relic (−2,3), Slowing Hex (−1,8), Disarming Hex (−1,8) |
| Shiv | 168 796 | Torment Pulse (+2,0), Mystic Burst (+1,6), Rebuttal (+1,6) | Disarming Hex (−2,6), Improved Spirit (−2,5), Extra Spirit (−1,9) |
| Seven | 161 861 | Indomitable (+2,5), Lightning Scroll (+2,1), Greater Expansion (+2,1) | Surge of Power (−3,1), Golden Goose Egg (−2,8), Intensifying Magazine (−2,3) |

Objets d'au moins 1 000 achats par le héros. Toutes les paires sont dans [`donnees/wpa-objets-heros.csv`](donnees/wpa-objets-heros.csv), que la revue de partie utilise.

Les objets dont la valeur change le plus d'un héros à l'autre :

| Objet | Meilleur héros | Moins bon héros | Héros comparés |
|---|---|---|---|
| Bullet Lifesteal | Grey Talon (+1,8) | McGinnis (−3,7) | 30 |
| Spirit Strike | Baba (+3,6) | Apollo (−1,8) | 15 |
| Swift Striker | Dynamo (+1,8) | McGinnis (−3,6) | 32 |
| Titanic Magazine | Dynamo (+1,5) | McGinnis (−3,7) | 28 |
| Mystic Expansion | Baba (+3,1) | Warden (−2,1) | 37 |
| Rapid Rounds | Dynamo (+2,0) | McGinnis (−3,0) | 33 |
| Rapid Recharge | Holliday (+1,3) | Baba (−3,7) | 29 |
| Battle Vest | Nurse Harrow (+3,2) | McGinnis (−1,8) | 41 |

## Selon le moment de l'achat

Chaque achat est comparé aux autres achats de la même tranche de temps : le WPA par phase dit si l'objet est un meilleur choix tôt ou tard que les autres objets du moment. Les objets où l'écart est le plus grand :

| Objet | Palier | Acheté avant 10 min | Acheté après 20 min |
|---|---|---|---|
| Torment Pulse | 3 | +3,4 | +1,4 |
| Tesla Bullets | 3 | +1,5 | −0,1 |
| Fortitude | 3 | +0,9 | −0,1 |
| Headhunter | 3 | +0,4 | −0,5 |
| Healing Booster | 2 | −1,5 | −0,6 |
| Tankbuster | 3 | −0,7 | −0,1 |
| Sharpshooter | 3 | +0,4 | −0,2 |
| Arcane Surge | 2 | +0,0 | −0,6 |

## Comparaison avec deadlock-api

deadlock-api publie un WPA des objets expérimental (`/v1/analytics/item-wpa-stats`) avec la même idée : comparer un achat aux autres objets du même palier, achetés par le même héros, au même moment et à la même probabilité de victoire. Son modèle de probabilité et ses données diffèrent (parties classées et non classées, 398 035 677 achats). Sans filtre de héros la requête dépasse le délai du serveur : elle est faite héros par héros, sur la même période et sans pondération par l'ancienneté.

| Niveau | Paires comparées | Corrélation | Corrélation des rangs |
|---|---|---|---|
| Objet | 156 | 0,91 | 0,91 |
| Héros × objet (500 achats ou plus des deux côtés) | 4 456 | 0,84 | pondérée : 0,87 |

Les deux mesures donnent le même signe pour 89,7 % des objets, et leurs valeurs s'étalent autant (écart type des WPA d'objets : 0,75 point ici, 0,85 chez deadlock-api). Deux modèles de probabilité différents mènent au même classement : le résultat tient à la comparaison à situation égale plus qu'au modèle.

## Limites

- **Observationnel.** Les acheteurs d'un objet ne sont pas tirés au hasard. La comparaison retire le héros, le palier, le moment et la probabilité de victoire, pas ce que le modèle ignore : la composition adverse, l'adversaire qui domine sa ligne, la raison de l'achat. Un objet défensif acheté contre un adversaire très fort peut sembler mauvais parce que la situation l'était.
- **Le niveau des joueurs.** Si les bons joueurs choisissent plus souvent certains objets, une partie de leur avantage passe dans le WPA de ces objets.
- **Un objet, pas un build.** Chaque achat est mesuré seul ; les combinaisons et l'ordre d'achat ne sont pas étudiés.
- **Une période.** Les valeurs suivent l'équilibrage du moment et changeront avec les patchs.

## Dans la revue de partie

`scripts/match_review.py` lit `donnees/wpa-objets-heros.csv` : chaque achat du joueur suivi y est montré avec la valeur de l'objet pour son héros.
