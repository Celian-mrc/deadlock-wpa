# Rapport WPA (Win Probability Added)

*Généré par `scripts/compute_wpa.py` le 2026-12-20 14:27 UTC. Ne pas modifier à la main : relancer le script.*

## Méthode

La probabilité de victoire vient du modèle de régression logistique calibrée **sans les variables d'objets** (un achat dépense des souls déjà gagnées : il ne doit pas compter comme une action). Elle est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté.

- **Variation à l'instant d'un événement** : elle revient à cet événement, à parts égales si plusieurs tombent à la même seconde.
- **Variation entre deux événements** : « temps qui passe » (réapparitions, fin des crédits Rejuvenator, horloge).
- **Probabilité de départ moins 0,5** : draft et rangs.
- **Fin du match** : la probabilité passe à 1 ou 0 ; la variation revient à la destruction du Core.

Côté joueurs, seules les actions individuelles sont créditées. Le gain d'un kill est partagé entre le tueur et ses assistants probables : un coéquipier qui a gagné A assistances pendant que son équipe faisait K kills (entre deux instantanés) compte pour A / K, le tueur pour 1. La victime reçoit la perte. Le gain d'une structure détruite est partagé entre les attaquants selon leurs dégâts aux objectifs ; le joueur qui abandonne reçoit la perte de son équipe. Le reste revient à l'équipe.

## Périmètre et contrôle

- **30,842 matchs** de test (2026-12-07 → 2026-12-19), jamais vus par le modèle ; 3,251,989 événements, 6,194,278 états évalués.
- **Conservation** : la somme des WPA de chaque équipe vaut +0,5 (vainqueur) ou -0,5 (perdant). Écart maximal constaté : 3.0e-08.

## Comment les vainqueurs construisent leur victoire

Moyenne par match des WPA de l'équipe gagnante, en solde net par famille d'événements (total : +50 %).

| Famille | WPA net moyen par match |
|---|---|
| Kills et morts | +44.5% |
| Structures (Core compris) | +14.3% |
| Mid-Boss et Rejuvenator | +3.6% |
| Draft et rangs (départ) | +2.6% |
| Abandons | +0.4% |
| Fin de partie sans Core | +0.1% |
| Économie (nouveaux instantanés) | -1.2% |
| Temps qui passe (réapparitions, horloge) | -14.3% |

Le temps qui passe coûte aux vainqueurs : l'avantage d'un kill est en partie temporaire (l'adversaire mort finit par réapparaître), et ce reflux est compté ici plutôt que dans le kill. La décomposition le confirme : la dérive se concentre dans les intervalles où un joueur est mort ou réapparaît.

| Intervalle entre deux événements | Dérive moyenne par match (vainqueur) |
|---|---|
| Au moins une réapparition | -6.9% |
| Un joueur est mort, son temps restant diminue | -6.7% |
| Fin des crédits Rejuvenator | -0.3% |
| Personne n'est mort | -0.2% |
| Entre le dernier événement et la fin | -0.2% |

Détail par type de crédit :

| Crédit | WPA moyen par match |
|---|---|
| assistance | +105.4% |
| kill | +67.0% |
| structure détruite | +44.5% |
| draft | +2.6% |
| Rejuvenator | +2.6% |
| Mid-Boss | +1.1% |
| abandon adverse | +0.5% |
| kill par un PNJ | +0.4% |
| fin de partie | +0.1% |
| abandon | -0.1% |
| économie | -1.2% |
| temps | -14.3% |
| structure perdue | -30.1% |
| mort | -128.3% |

Part des mouvements de la courbe (somme des variations en valeur absolue) :

| Origine | Part |
|---|---|
| kills | 58.1% |
| temps | 17.0% |
| structures | 14.4% |
| économie | 6.5% |
| draft | 2.0% |
| Rejuvenator | 1.4% |
| Mid-Boss | 0.5% |
| abandon | 0.1% |
| abandon adverse | 0.1% |
| fin de partie | 0.0% |

## Valeur des événements

Gain moyen pour l'équipe qui en profite.

| Kill | Gain moyen | Nombre |
|---|---|---|
| 0–10 min | +2.2% | 569,835 |
| 10–20 min | +3.8% | 670,966 |
| 20–30 min | +4.7% | 616,483 |
| 30 min et + | +5.4% | 475,425 |

| Kill après 10 min, selon la richesse de la victime | Gain moyen | Nombre |
|---|---|---|
| victime au moins 20 % plus riche que son équipe | +5.0% | 90,540 |
| victime dans la moyenne de son équipe | +4.5% | 1,640,751 |
| victime au moins 20 % plus pauvre que son équipe | +4.2% | 31,583 |

| Structure détruite | Gain moyen | Nombre |
|---|---|---|
| tier2 | +5.8% | 157,203 |
| tier1 | +4.6% | 183,672 |
| shield_gen | +2.8% | 67,618 |
| barracks | +2.4% | 106,392 |
| titan | +1.6% | 32,040 |
| core (fin du match) | +2.1% | 30,430 |

| Événement | Gain moyen | Nombre |
|---|---|---|
| Abandon (gain pour l'équipe adverse) | +11.9% | 1,467 |
| Mort du Mid-Boss | +1.5% | 51,682 |
| Rejuvenator récupéré par l'équipe qui a tué le boss | +4.1% | 45,876 |
| Rejuvenator volé par l'autre équipe | +5.0% | 5,758 |

## Joueurs

- WPA individuel moyen par match : +14.7% chez les vainqueurs, -2.6% chez les perdants (370,104 joueurs-matchs).
- Les assistants reçoivent 60.4% du gain des kills.
- Corrélation entre le WPA individuel et kills − morts : 0.67 ; avec kills + assistances − morts : 0.73.
- Le WPA individuel n'est pas à somme nulle : une structure détruite crédite ses attaquants, mais sa perte est comptée à l'équipe propriétaire, pas à un joueur. D'où un WPA individuel plutôt positif.
- Il mesure les kills, les assistances, les morts et la destruction de structures. Les soins et les boucliers qui ne mènent pas à un kill ne sont pas crédités, faute de données : les héros de soutien restent en partie sous-évalués.

Héros classés par WPA individuel moyen par match (au moins 1 000 parties) :

| Héros | WPA individuel | dont kills | dont assistances | dont morts | dont structures | Victoires | Parties |
|---|---|---|---|---|---|---|---|
| Rem | +10.4% | +5.6% | +20.0% | -20.4% | +5.3% | 46.4% | 9,077 |
| Sinclair | +10.3% | +8.4% | +15.7% | -22.0% | +8.2% | 46.7% | 3,597 |
| Grey Talon | +10.3% | +11.0% | +14.2% | -19.9% | +5.1% | 46.4% | 6,108 |
| Ivy | +10.0% | +6.5% | +18.0% | -22.3% | +7.9% | 50.7% | 6,504 |
| Solomon | +9.6% | +7.7% | +16.9% | -19.9% | +5.0% | 49.8% | 3,005 |
| Holliday | +9.3% | +9.7% | +16.3% | -21.9% | +5.2% | 47.9% | 7,485 |
| The Doorman | +9.0% | +7.3% | +18.0% | -21.0% | +4.8% | 46.5% | 5,591 |
| Dynamo | +9.0% | +6.6% | +19.7% | -22.6% | +5.4% | 52.4% | 9,418 |
| Wraith | +8.5% | +10.2% | +11.2% | -23.6% | +10.8% | 46.9% | 8,317 |
| Mirage | +8.4% | +10.5% | +14.5% | -22.5% | +5.9% | 45.9% | 3,069 |
| Paige | +8.4% | +5.2% | +20.3% | -22.1% | +5.0% | 54.5% | 12,781 |
| Viscous | +8.4% | +7.0% | +18.2% | -21.6% | +4.9% | 48.2% | 4,317 |
| Violet | +8.2% | +9.9% | +16.3% | -24.3% | +6.2% | 49.5% | 4,743 |
| Vyper | +8.1% | +12.3% | +11.0% | -26.4% | +11.4% | 50.8% | 4,340 |
| Mina | +7.8% | +11.5% | +13.3% | -22.8% | +5.9% | 44.0% | 10,841 |
| Lash | +7.7% | +9.7% | +16.9% | -23.6% | +4.7% | 52.5% | 14,591 |
| Pocket | +7.5% | +9.4% | +15.1% | -23.3% | +6.4% | 44.2% | 7,056 |
| Warden | +7.4% | +10.6% | +12.7% | -24.6% | +8.8% | 50.1% | 7,771 |
| Rat King | +7.4% | +6.3% | +16.8% | -23.3% | +7.6% | 54.7% | 7,835 |
| Seven | +7.1% | +8.2% | +14.5% | -24.6% | +9.0% | 55.6% | 13,972 |
| Calico | +7.0% | +12.7% | +15.0% | -26.1% | +5.5% | 50.8% | 7,016 |
| Vindicta | +7.0% | +12.2% | +14.0% | -25.4% | +6.3% | 49.9% | 10,025 |
| Mo & Krill | +6.9% | +8.2% | +18.5% | -24.7% | +5.0% | 48.8% | 4,988 |
| Kelvin | +6.6% | +6.1% | +18.8% | -22.3% | +4.0% | 48.3% | 3,247 |
| Nurse Harrow | +6.5% | +4.3% | +19.6% | -19.6% | +2.2% | 51.2% | 5,730 |
| Haze | +6.4% | +13.6% | +10.8% | -25.2% | +7.3% | 53.9% | 16,794 |
| Victor | +6.2% | +11.0% | +13.0% | -25.6% | +7.9% | 52.4% | 7,962 |
| Lady Geist | +6.2% | +8.4% | +15.0% | -25.6% | +8.4% | 52.1% | 9,365 |
| Venator | +6.2% | +11.6% | +12.4% | -25.5% | +7.8% | 45.0% | 11,997 |
| Paradox | +5.9% | +8.6% | +15.8% | -24.4% | +6.0% | 46.3% | 9,484 |
| McGinnis | +5.8% | +7.1% | +16.3% | -23.9% | +6.4% | 51.3% | 5,036 |
| Infernus | +5.6% | +11.4% | +13.5% | -27.0% | +7.7% | 48.0% | 13,961 |
| Baba | +5.0% | +11.0% | +14.9% | -26.3% | +5.4% | 55.6% | 1,729 |
| Celeste | +4.9% | +9.5% | +15.1% | -25.9% | +6.2% | 48.9% | 7,877 |
| Graves | +4.0% | +9.4% | +13.6% | -26.7% | +7.8% | 53.9% | 12,064 |
| Apollo | +3.8% | +11.4% | +14.2% | -27.8% | +6.0% | 50.9% | 6,684 |
| Silver | +3.1% | +12.1% | +14.1% | -27.8% | +4.8% | 48.8% | 7,837 |
| Abrams | +2.8% | +9.8% | +15.1% | -27.5% | +5.4% | 53.0% | 11,062 |
| Deadman Danny | +2.7% | +12.8% | +14.3% | -28.2% | +3.8% | 50.3% | 4,084 |
| Billy | +2.7% | +10.5% | +15.0% | -28.3% | +5.5% | 50.0% | 10,295 |
| Shiv | +2.6% | +12.5% | +12.9% | -27.4% | +4.7% | 47.4% | 14,405 |
| Yamato | +2.5% | +12.5% | +14.0% | -29.8% | +5.9% | 49.6% | 7,801 |
| Bebop | +1.7% | +9.9% | +16.9% | -28.7% | +3.8% | 47.6% | 14,962 |
| Drifter | +1.3% | +13.8% | +13.7% | -30.4% | +4.3% | 51.9% | 15,281 |

## Exemple : la plus grande remontée du test

Match 150314240 : la probabilité du vainqueur est descendue à 0.1% après 10 min. Fin du match à 44:59.

| Instant | Probabilité du vainqueur |
|---|---|
| 0:00 | 42.5% |
| 3:00 | 45.3% |
| 6:00 | 30.6% |
| 9:00 | 32.0% |
| 12:00 | 15.9% |
| 15:00 | 9.8% |
| 20:00 | 22.9% |
| 25:00 | 12.3% |
| 30:00 | 0.9% |
| 35:00 | 10.1% |
| 40:00 | 12.3% |

| Instant | Crédit | Détail | Héros | Pour | WPA |
|---|---|---|---|---|---|
| 41:44 | Rejuvenator |  | — | vainqueur | +7.4% |
| 41:44 | Rejuvenator |  | — | perdant | -7.4% |
| 21:45 | structure détruite | tier2 | Haze | vainqueur | +5.7% |
| 25:18 | structure détruite | tier2 | Haze | vainqueur | +5.6% |
| 20:12 | structure détruite | tier2 | Wraith | perdant | +5.4% |
| 41:05 | assistance |  | Wraith | perdant | +5.0% |
| 41:05 | kill |  | Infernus | perdant | +5.0% |
| 19:56 | structure détruite | tier1 | Pocket | vainqueur | +3.8% |
| 43:31 | kill |  | Ivy | vainqueur | +3.7% |
| 43:52 | kill |  | Holliday | vainqueur | +3.6% |

## Limites

- **Les assistants de chaque kill sont estimés** : les données ne donnent que le nombre d'assistances par intervalle de 3 à 5 minutes. Le partage est juste en moyenne, pas kill par kill. Le jeu donne en plus une assistance à tout coéquipier proche de la victime, même sans dégâts. Les métadonnées complètes de chaque partie permettent de partager le kill selon les dégâts, soins et contrôles réels du combat ([etude-partage-kills.md](etude-partage-kills.md)), mais elles ne sont pas dans le data lake.
- **Compter le tueur et chaque assistant à égalité est une convention.** Créditer le tueur seul favorise les héros qui achèvent (Haze passe alors en tête) ; le partage favorise les soutiens. L'[étude sur les joueurs](etude-joueurs.md) a testé les deux règles sur 360 192 parties : une fois corrigé du héros, le WPA « tueur seul » prédit mieux les parties suivantes d'un joueur. Le partage reste la règle de ce rapport, parce qu'il crédite les assistances ; il mesure moins bien le niveau.
- **L'économie est créditée à l'équipe** : le farm n'est pas encore réparti entre les joueurs, ce qui défavorise les rôles qui farment.
- **Les dégâts aux objectifs** ne sont connus qu'aux instantanés : la part de chaque attaquant est mesurée sur l'intervalle de 3 à 5 minutes qui contient la destruction.
- **La récupération du Rejuvenator est datée par estimation**, et `team_claimed` ne dit pas comment les cristaux ont été partagés (voir docs/mecaniques-du-jeu.md).
- **Le WPA mesure une association, pas un effet causal** : il dépend du modèle et de sa calibration.

*Calcul : 197 s.*
