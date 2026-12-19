# Rapport WPA (Win Probability Added)

*Généré par `scripts/compute_wpa.py` le 2026-12-19 13:20 UTC. Ne pas modifier à la main : relancer le script.*

## Méthode

La probabilité de victoire vient du modèle de régression logistique calibrée **sans les variables d'objets** (un achat dépense des souls déjà gagnées : il ne doit pas compter comme une action). Elle est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté.

- **Variation à l'instant d'un événement** : elle revient à cet événement, à parts égales si plusieurs tombent à la même seconde.
- **Variation entre deux événements** : « temps qui passe » (réapparitions, fin des crédits Rejuvenator, horloge).
- **Probabilité de départ moins 0,5** : draft et rangs.
- **Fin du match** : la probabilité passe à 1 ou 0 ; la variation revient à la destruction du Core.

Côté joueurs, seules les actions individuelles sont créditées. Le gain d'un kill est partagé entre le tueur et ses assistants probables : un coéquipier qui a gagné A assistances pendant que son équipe faisait K kills (entre deux instantanés) compte pour A / K, le tueur pour 1. La victime reçoit la perte. Le gain d'une structure détruite est partagé entre les attaquants selon leurs dégâts aux objectifs ; le joueur qui abandonne reçoit la perte de son équipe. Le reste revient à l'équipe.

## Périmètre et contrôle

- **18,818 matchs** de test (2026-12-05 → 2026-12-17), jamais vus par le modèle ; 1,993,584 événements, 3,797,638 états évalués.
- **Conservation** : la somme des WPA de chaque équipe vaut +0,5 (vainqueur) ou -0,5 (perdant). Écart maximal constaté : 3.0e-08.

## Comment les vainqueurs construisent leur victoire

Moyenne par match des WPA de l'équipe gagnante, en solde net par famille d'événements (total : +50 %).

| Famille | WPA net moyen par match |
|---|---|
| Kills et morts | +44.2% |
| Structures (Core compris) | +14.5% |
| Mid-Boss et Rejuvenator | +3.6% |
| Draft et rangs (départ) | +2.5% |
| Abandons | +0.4% |
| Fin de partie sans Core | +0.1% |
| Économie (nouveaux instantanés) | -0.9% |
| Temps qui passe (réapparitions, horloge) | -14.4% |

Le temps qui passe coûte aux vainqueurs : l'avantage d'un kill est en partie temporaire (l'adversaire mort finit par réapparaître), et ce reflux est compté ici plutôt que dans le kill. La décomposition le confirme : la dérive se concentre dans les intervalles où un joueur est mort ou réapparaît.

| Intervalle entre deux événements | Dérive moyenne par match (vainqueur) |
|---|---|
| Un joueur est mort, son temps restant diminue | -7.3% |
| Au moins une réapparition | -6.2% |
| Fin des crédits Rejuvenator | -0.4% |
| Personne n'est mort | -0.2% |
| Entre le dernier événement et la fin | -0.2% |

Détail par type de crédit :

| Crédit | WPA moyen par match |
|---|---|
| assistance | +104.6% |
| kill | +65.8% |
| structure détruite | +43.6% |
| Rejuvenator | +2.6% |
| draft | +2.5% |
| Mid-Boss | +1.0% |
| abandon adverse | +0.5% |
| kill par un PNJ | +0.4% |
| fin de partie | +0.1% |
| abandon | -0.1% |
| économie | -0.9% |
| temps | -14.4% |
| structure perdue | -29.1% |
| mort | -126.5% |

Part des mouvements de la courbe (somme des variations en valeur absolue) :

| Origine | Part |
|---|---|
| kills | 57.5% |
| temps | 18.1% |
| structures | 14.0% |
| économie | 6.4% |
| draft | 2.0% |
| Rejuvenator | 1.4% |
| Mid-Boss | 0.5% |
| abandon adverse | 0.1% |
| abandon | 0.1% |
| fin de partie | 0.0% |

## Valeur des événements

Gain moyen pour l'équipe qui en profite.

| Kill | Gain moyen | Nombre |
|---|---|---|
| 0–10 min | +2.0% | 347,300 |
| 10–20 min | +3.6% | 413,188 |
| 20–30 min | +4.7% | 377,661 |
| 30 min et + | +5.5% | 292,972 |

| Kill après 10 min, selon la richesse de la victime | Gain moyen | Nombre |
|---|---|---|
| victime au moins 20 % plus riche que son équipe | +5.0% | 54,234 |
| victime dans la moyenne de son équipe | +4.5% | 1,011,645 |
| victime au moins 20 % plus pauvre que son équipe | +4.1% | 17,942 |

| Structure détruite | Gain moyen | Nombre |
|---|---|---|
| tier2 | +5.5% | 96,091 |
| tier1 | +4.3% | 112,183 |
| shield_gen | +2.8% | 41,544 |
| barracks | +2.5% | 65,169 |
| titan | +1.7% | 19,661 |
| core (fin du match) | +2.2% | 18,587 |

| Événement | Gain moyen | Nombre |
|---|---|---|
| Abandon (gain pour l'équipe adverse) | +13.8% | 844 |
| Mort du Mid-Boss | +1.3% | 31,645 |
| Rejuvenator récupéré par l'équipe qui a tué le boss | +4.1% | 28,074 |
| Rejuvenator volé par l'autre équipe | +4.9% | 3,534 |

## Joueurs

- WPA individuel moyen par match : +14.6% chez les vainqueurs, -2.7% chez les perdants (225,816 joueurs-matchs).
- Les assistants reçoivent 60.6% du gain des kills.
- Corrélation entre le WPA individuel et kills − morts : 0.67 ; avec kills + assistances − morts : 0.73.
- Le WPA individuel n'est pas à somme nulle : une structure détruite crédite ses attaquants, mais sa perte est comptée à l'équipe propriétaire, pas à un joueur. D'où un WPA individuel plutôt positif.
- Il mesure les kills, les assistances, les morts et la destruction de structures. Les soins et les boucliers qui ne mènent pas à un kill ne sont pas crédités, faute de données : les héros de soutien restent en partie sous-évalués.

Héros classés par WPA individuel moyen par match (au moins 1 000 parties) :

| Héros | WPA individuel | dont kills | dont assistances | dont morts | dont structures | Victoires | Parties |
|---|---|---|---|---|---|---|---|
| Rem | +10.3% | +5.4% | +19.8% | -20.1% | +5.2% | 46.4% | 5,513 |
| Sinclair | +9.7% | +8.2% | +15.4% | -21.9% | +8.1% | 47.3% | 2,258 |
| Ivy | +9.6% | +6.2% | +17.8% | -21.9% | +7.6% | 50.1% | 4,095 |
| Grey Talon | +9.6% | +10.8% | +13.8% | -19.8% | +4.9% | 46.0% | 3,772 |
| Solomon | +9.3% | +7.5% | +16.8% | -19.7% | +4.7% | 50.1% | 1,688 |
| Dynamo | +9.0% | +6.3% | +19.7% | -22.1% | +5.2% | 51.7% | 5,973 |
| Holliday | +9.0% | +9.7% | +16.2% | -21.9% | +5.0% | 49.3% | 4,425 |
| The Doorman | +8.7% | +7.2% | +17.5% | -20.7% | +4.8% | 45.9% | 3,334 |
| Paige | +8.5% | +5.2% | +20.4% | -22.0% | +5.0% | 55.4% | 7,704 |
| Rat King | +8.4% | +6.4% | +17.2% | -22.8% | +7.6% | 55.1% | 4,851 |
| Violet | +8.2% | +9.8% | +16.4% | -24.3% | +6.3% | 48.9% | 2,914 |
| Viscous | +8.2% | +6.9% | +17.8% | -21.2% | +4.7% | 46.5% | 2,673 |
| Mirage | +8.0% | +10.1% | +14.0% | -21.6% | +5.6% | 45.5% | 1,870 |
| Lash | +8.0% | +9.6% | +17.0% | -23.3% | +4.6% | 52.8% | 9,008 |
| Mina | +7.9% | +11.2% | +13.4% | -22.4% | +5.8% | 44.9% | 6,592 |
| Warden | +7.5% | +10.5% | +12.7% | -24.3% | +8.6% | 51.2% | 4,853 |
| Seven | +7.4% | +8.2% | +14.6% | -24.4% | +9.1% | 55.4% | 8,361 |
| Calico | +7.4% | +12.2% | +14.5% | -24.5% | +5.2% | 51.2% | 4,408 |
| Vyper | +7.4% | +11.8% | +10.6% | -25.6% | +10.6% | 50.3% | 2,741 |
| Pocket | +7.4% | +9.2% | +15.1% | -23.2% | +6.3% | 44.5% | 4,199 |
| Wraith | +7.2% | +9.9% | +11.0% | -23.9% | +10.3% | 45.8% | 4,971 |
| Mo & Krill | +6.8% | +8.1% | +18.1% | -24.2% | +4.9% | 49.0% | 3,175 |
| Nurse Harrow | +6.8% | +4.3% | +19.8% | -19.4% | +2.2% | 50.9% | 3,487 |
| Vindicta | +6.5% | +12.0% | +13.6% | -25.0% | +6.0% | 49.5% | 6,112 |
| Haze | +6.5% | +13.7% | +10.8% | -25.1% | +7.2% | 54.3% | 10,051 |
| Lady Geist | +6.1% | +8.3% | +15.0% | -25.3% | +8.1% | 51.9% | 5,744 |
| Kelvin | +5.9% | +5.7% | +18.0% | -21.6% | +3.9% | 48.4% | 2,107 |
| Victor | +5.7% | +10.9% | +12.9% | -25.5% | +7.5% | 53.7% | 4,767 |
| Venator | +5.5% | +11.1% | +12.2% | -25.3% | +7.6% | 44.5% | 7,296 |
| Paradox | +5.5% | +8.3% | +15.4% | -24.1% | +5.9% | 46.5% | 5,958 |
| Celeste | +5.3% | +9.3% | +15.1% | -25.1% | +6.0% | 48.0% | 5,050 |
| McGinnis | +5.2% | +6.8% | +16.0% | -23.7% | +6.1% | 50.4% | 3,053 |
| Infernus | +4.7% | +11.2% | +13.2% | -26.9% | +7.3% | 48.6% | 8,402 |
| Graves | +4.1% | +9.3% | +13.6% | -26.6% | +7.8% | 55.3% | 7,337 |
| Baba | +3.6% | +10.7% | +15.0% | -27.1% | +5.0% | 54.0% | 1,005 |
| Apollo | +3.1% | +11.3% | +14.2% | -28.2% | +5.9% | 51.3% | 3,816 |
| Abrams | +2.8% | +9.7% | +15.1% | -27.3% | +5.4% | 51.9% | 6,884 |
| Silver | +2.7% | +11.7% | +14.3% | -27.9% | +4.7% | 49.8% | 4,963 |
| Deadman Danny | +2.7% | +12.7% | +14.2% | -27.9% | +3.6% | 49.2% | 2,383 |
| Billy | +2.6% | +10.3% | +14.7% | -27.8% | +5.4% | 49.4% | 6,436 |
| Shiv | +2.5% | +12.3% | +12.7% | -27.0% | +4.6% | 48.0% | 8,753 |
| Yamato | +2.0% | +12.0% | +13.9% | -29.4% | +5.6% | 48.9% | 4,517 |
| Bebop | +1.7% | +9.6% | +16.4% | -28.0% | +3.6% | 46.2% | 9,118 |
| Drifter | +1.3% | +13.4% | +13.4% | -29.8% | +4.3% | 51.5% | 9,199 |

## Exemple : la plus grande remontée du test

Match 149953651 : la probabilité du vainqueur est descendue à 0.0% après 10 min. Fin du match à 42:32.

| Instant | Probabilité du vainqueur |
|---|---|
| 0:00 | 63.1% |
| 3:00 | 67.2% |
| 6:00 | 56.8% |
| 9:00 | 46.9% |
| 12:00 | 52.2% |
| 15:00 | 40.7% |
| 20:00 | 35.8% |
| 25:00 | 9.6% |
| 30:00 | 1.7% |
| 35:00 | 8.1% |
| 40:00 | 50.6% |

| Instant | Crédit | Détail | Héros | Pour | WPA |
|---|---|---|---|---|---|
| 20:28 | structure détruite | tier2 | Haze | perdant | +5.6% |
| 42:32 | structure détruite | core | Ivy | vainqueur | +4.3% |
| 10:41 | structure détruite | tier1 | Drifter | perdant | +4.2% |
| 18:03 | structure détruite | tier2 | Shiv | perdant | +4.1% |
| 42:32 | structure détruite | core | Rat King | vainqueur | +4.1% |
| 35:46 | Rejuvenator |  | — | vainqueur | +4.1% |
| 35:46 | Rejuvenator |  | — | perdant | -4.1% |
| 39:03 | assistance |  | Haze | perdant | +4.0% |
| 39:03 | kill |  | Bebop | perdant | +4.0% |
| 39:03 | assistance |  | Holliday | perdant | +4.0% |

## Limites

- **Les assistants de chaque kill sont estimés** : les données ne donnent que le nombre d'assistances par intervalle de 3 à 5 minutes. Le partage est juste en moyenne, pas kill par kill.
- **Compter le tueur et chaque assistant à égalité est une convention.** Créditer le tueur seul favorise les héros qui achèvent (Haze passe alors en tête) ; le partage favorise les soutiens. Pour départager les deux règles, il faudrait vérifier laquelle prédit le mieux les résultats futurs d'un joueur, mais trop peu de joueurs reviennent dans l'échantillon actuel pour le tester.
- **L'économie est créditée à l'équipe** : le farm n'est pas encore réparti entre les joueurs, ce qui défavorise les rôles qui farment.
- **Les dégâts aux objectifs** ne sont connus qu'aux instantanés : la part de chaque attaquant est mesurée sur l'intervalle de 3 à 5 minutes qui contient la destruction.
- **La récupération du Rejuvenator est datée par estimation**, et `team_claimed` ne dit pas comment les cristaux ont été partagés (voir docs/mecaniques-du-jeu.md).
- **Le WPA mesure une association, pas un effet causal** : il dépend du modèle et de sa calibration.

*Calcul : 128 s.*
