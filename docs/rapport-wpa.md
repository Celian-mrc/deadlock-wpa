# Rapport WPA (Win Probability Added)

*Généré par `scripts/compute_wpa.py` le 2026-12-19 13:06 UTC. Ne pas modifier à la main : relancer le script.*

## Méthode

La probabilité de victoire vient du modèle de régression logistique calibrée **sans les variables d'objets** (un achat dépense des souls déjà gagnées : il ne doit pas compter comme une action). Elle est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté.

- **Variation à l'instant d'un événement** : elle revient à cet événement, à parts égales si plusieurs tombent à la même seconde.
- **Variation entre deux événements** : « temps qui passe » (réapparitions, fin des crédits Rejuvenator, horloge).
- **Probabilité de départ moins 0,5** : draft et rangs.
- **Fin du match** : la probabilité passe à 1 ou 0 ; la variation revient à la destruction du Core.

Côté joueurs, seules les actions individuelles sont créditées : le tueur reçoit le gain d'un kill et la victime la perte ; le gain d'une structure détruite est partagé entre les attaquants selon leurs dégâts aux objectifs ; le joueur qui abandonne reçoit la perte de son équipe. Le reste revient à l'équipe.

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
| kill | +170.4% |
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
- Corrélation entre le WPA individuel et kills − morts : 0.81.
- Le WPA individuel n'est pas à somme nulle : une structure détruite crédite ses attaquants, mais sa perte est comptée à l'équipe propriétaire, pas à un joueur. D'où un WPA individuel plutôt positif.
- Il mesure les kills, les morts et la destruction de structures. Les soins, les boucliers et les assistances ne sont pas crédités, faute de données : les héros de soutien sont sous-évalués (voir Paige ou Nurse Harrow, qui gagnent souvent malgré un WPA individuel faible).

Héros classés par WPA individuel moyen par match (au moins 1 000 parties) :

| Héros | WPA individuel | dont kills | dont morts | dont structures | Victoires | Parties |
|---|---|---|---|---|---|---|
| Haze | +16.9% | +34.9% | -25.1% | +7.2% | 54.3% | 10,051 |
| Vyper | +15.1% | +30.1% | -25.6% | +10.6% | 50.3% | 2,741 |
| Grey Talon | +12.9% | +27.9% | -19.8% | +4.9% | 46.0% | 3,772 |
| Wraith | +12.7% | +26.4% | -23.9% | +10.3% | 45.8% | 4,971 |
| Vindicta | +12.3% | +31.3% | -25.0% | +6.0% | 49.5% | 6,112 |
| Mina | +12.2% | +28.9% | -22.4% | +5.8% | 44.9% | 6,592 |
| Warden | +11.7% | +27.4% | -24.3% | +8.6% | 51.2% | 4,853 |
| Calico | +11.0% | +30.3% | -24.5% | +5.2% | 51.2% | 4,408 |
| Venator | +11.0% | +28.7% | -25.3% | +7.6% | 44.5% | 7,296 |
| Victor | +9.8% | +27.9% | -25.5% | +7.5% | 53.7% | 4,767 |
| Mirage | +9.6% | +25.7% | -21.6% | +5.6% | 45.5% | 1,870 |
| Shiv | +9.1% | +31.6% | -27.0% | +4.6% | 48.0% | 8,753 |
| Drifter | +8.2% | +33.7% | -29.8% | +4.3% | 51.5% | 9,199 |
| Infernus | +8.0% | +27.7% | -26.9% | +7.3% | 48.6% | 8,402 |
| Holliday | +7.8% | +24.6% | -21.9% | +5.0% | 49.3% | 4,425 |
| Deadman Danny | +7.2% | +31.4% | -27.9% | +3.6% | 49.2% | 2,383 |
| Sinclair | +6.5% | +20.4% | -21.9% | +8.1% | 47.3% | 2,258 |
| Violet | +6.5% | +24.6% | -24.3% | +6.3% | 48.9% | 2,914 |
| Seven | +6.2% | +21.6% | -24.4% | +9.1% | 55.4% | 8,361 |
| Pocket | +6.1% | +23.0% | -23.2% | +6.3% | 44.5% | 4,199 |
| Lash | +6.1% | +24.7% | -23.3% | +4.6% | 52.8% | 9,008 |
| Yamato | +6.0% | +29.9% | -29.4% | +5.6% | 48.9% | 4,517 |
| Silver | +5.8% | +29.0% | -27.9% | +4.7% | 49.8% | 4,963 |
| Apollo | +5.2% | +27.6% | -28.2% | +5.9% | 51.3% | 3,816 |
| Graves | +5.0% | +23.8% | -26.6% | +7.8% | 55.3% | 7,337 |
| Baba | +4.8% | +26.9% | -27.1% | +5.0% | 54.0% | 1,005 |
| Celeste | +4.5% | +23.7% | -25.1% | +6.0% | 48.0% | 5,050 |
| Lady Geist | +4.1% | +21.4% | -25.3% | +8.1% | 51.9% | 5,744 |
| Solomon | +4.1% | +19.1% | -19.7% | +4.7% | 50.1% | 1,688 |
| Billy | +3.3% | +25.8% | -27.8% | +5.4% | 49.4% | 6,436 |
| Paradox | +3.2% | +21.4% | -24.1% | +5.9% | 46.5% | 5,958 |
| Abrams | +2.6% | +24.6% | -27.3% | +5.4% | 51.9% | 6,884 |
| Ivy | +1.8% | +16.2% | -21.9% | +7.6% | 50.1% | 4,095 |
| The Doorman | +1.6% | +17.6% | -20.7% | +4.8% | 45.9% | 3,334 |
| Rat King | +1.4% | +16.6% | -22.8% | +7.6% | 55.1% | 4,851 |
| Mo & Krill | +0.8% | +20.2% | -24.2% | +4.9% | 49.0% | 3,175 |
| Viscous | +0.6% | +17.2% | -21.2% | +4.7% | 46.5% | 2,673 |
| McGinnis | -0.0% | +17.6% | -23.7% | +6.1% | 50.4% | 3,053 |
| Bebop | -0.4% | +23.9% | -28.0% | +3.6% | 46.2% | 9,118 |
| Dynamo | -1.0% | +16.0% | -22.1% | +5.2% | 51.7% | 5,973 |
| Rem | -1.5% | +13.4% | -20.1% | +5.2% | 46.4% | 5,513 |
| Kelvin | -3.3% | +14.5% | -21.6% | +3.9% | 48.4% | 2,107 |
| Paige | -4.1% | +12.9% | -22.0% | +5.0% | 55.4% | 7,704 |
| Nurse Harrow | -6.8% | +10.5% | -19.4% | +2.2% | 50.9% | 3,487 |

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
| 40:31 | kill |  | Mina | vainqueur | +13.3% |
| 37:56 | kill |  | Rat King | vainqueur | +12.5% |
| 41:13 | kill |  | Lash | vainqueur | +12.3% |
| 40:44 | kill |  | Drifter | perdant | +12.1% |
| 39:03 | kill |  | Bebop | perdant | +12.1% |
| 40:37 | kill |  | Kelvin | vainqueur | +11.4% |
| 37:44 | kill |  | Lash | vainqueur | +11.4% |
| 41:42 | kill |  | Lash | vainqueur | +10.6% |
| 37:32 | kill |  | Rat King | vainqueur | +10.4% |
| 42:00 | kill |  | Ivy | vainqueur | +9.1% |

## Limites

- **Pas d'assistants par kill** dans les données : le tueur reçoit tout le gain, ce qui favorise les joueurs qui achèvent.
- **L'économie est créditée à l'équipe** : le farm n'est pas encore réparti entre les joueurs, ce qui défavorise les rôles qui farment.
- **Les dégâts aux objectifs** ne sont connus qu'aux instantanés : la part de chaque attaquant est mesurée sur l'intervalle de 3 à 5 minutes qui contient la destruction.
- **La récupération du Rejuvenator est datée par estimation**, et `team_claimed` ne dit pas comment les cristaux ont été partagés (voir docs/mecaniques-du-jeu.md).
- **Le WPA mesure une association, pas un effet causal** : il dépend du modèle et de sa calibration.

*Calcul : 129 s.*
