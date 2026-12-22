# Deadlock WPA

[![Tests](https://github.com/Celian-mrc/deadlock-wpa/actions/workflows/tests.yml/badge.svg)](https://github.com/Celian-mrc/deadlock-wpa/actions/workflows/tests.yml)

Probabilité de victoire en cours de partie et *Win Probability Added* (WPA) par événement et par joueur pour Deadlock, à partir du data lake public de [deadlock-api.com](https://deadlock-api.com).

> Projet personnel, non commercial, **non affilié à Valve ni à deadlock-api**. Les données extraites restent en local (`data/` est exclu du dépôt) et les identifiants de joueurs doivent être pseudonymisés avant toute publication.

## Avancement

- [x] Tri des 164 colonnes de `match_player` : [docs/selection-des-colonnes.md](docs/selection-des-colonnes.md)
- [x] Extraction de 48 fichiers source Ranked Beta Season 2 (42 journées), soit 138 206 parties (bronze)
- [x] Tables propres (silver) et table d'états `(match, t)` (gold), avec contrôles qualité et test anti-fuite
- [x] Mécaniques du jeu intégrées et vérifiées sur les données : [docs/mecaniques-du-jeu.md](docs/mecaniques-du-jeu.md)
- [x] Modèle de probabilité de victoire enrichi (draft, rang, souls par héros, objets possédés) et étude d'ablation : [docs/rapport-modele.md](docs/rapport-modele.md)
- [x] WPA par événement, par joueur et par équipe : [docs/rapport-wpa.md](docs/rapport-wpa.md)
- [x] Le WPA d'un joueur reflète-t-il son niveau ? Étude sur 360 192 parties : [docs/etude-joueurs.md](docs/etude-joueurs.md)
- [x] Partager chaque kill selon la contribution réelle au combat (dégâts, soins, contrôles), reconstituée à la seconde et vérifiée sur des démos : [docs/etude-partage-kills.md](docs/etude-partage-kills.md)
- [x] Ce que valent les sauvetages de Quantum Entanglement (Dynamo) : [docs/etude-sauvetages.md](docs/etude-sauvetages.md)
- [x] Ce que vaut chaque objet du magasin (WPA des objets), par héros et par moment d'achat : [docs/etude-objets.md](docs/etude-objets.md)
- [x] Revue d'une partie, y compris une partie du jour : page HTML interactive (`scripts/match_review.py`), avec une synthèse de coach, la macro (ligne de front des voies, présence sur la carte, objectifs neutres, ganks, économie), les combats (mise en place, engagement, focus, ultis, conversion), les morts, les sauvetages, les objectifs, la précision au tir et aux capacités
- [x] Les notes de coach de la revue mesurent-elles quelque chose ? Seuils réglés sur 23 844 joueurs-parties, et sur 60 démos pour les notes qui en demandent une : [docs/etude-notes.md](docs/etude-notes.md)
- [x] Ce qui fait gagner un combat : modèle appris sur 61 825 combats, seconde par seconde, qui remplace les explications écrites à la main dans la revue : [docs/etude-combats.md](docs/etude-combats.md)

## Lancer le pipeline

```bash
pip install -r requirements.txt
python scripts/fetch_reference.py                                 # objets, héros, rangs : data/reference/
python scripts/ingest_sample.py --since 2026-11-05 --n-files 48  # bronze : data/raw/match_player/*.parquet
python scripts/build_tables.py --step 60                          # silver + gold : data/wpa.duckdb
python scripts/check_tables.py                                    # contrôles (code de sortie 1 en cas d'échec)
python scripts/train_model.py                                     # modèles (models/) et docs/rapport-modele.md
python scripts/compute_wpa.py                                     # WPA (tables wpa_*) et docs/rapport-wpa.md
python scripts/plot_wpa_example.py                                # graphique docs/img/remontee.png
```

L'extraction ne lit que les colonnes retenues dans [config/column_selection.csv](config/column_selection.csv), soit environ 16 % du volume. Elle ne garde que les parties Ranked en mode Normal. Il faut environ 6 minutes pour 48 fichiers source. Un fichier déjà extrait n'est pas relu, sauf s'il lui manque une colonne ajoutée depuis à la sélection. Le nom de chaque fichier local inclut sa partition, car des partitions différentes contiennent des fichiers de même nom.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Les tests tournent sur un match fictif construit à la main (`tests/conftest.py`), sans le data lake ni les données locales. GitHub Actions les exécute à chaque pull request. Ils vérifient :

- les règles de la table d'états : morts et temps de mort restant, Last Stand, fenêtre du Rejuvenator, valeur des objets possédés, événements depuis le dernier instantané ;
- l'absence de fuite, en recalculant les états sur des données tronquées ;
- l'attribution du WPA : conservation à ±0,5, partage entre événements simultanés, partage d'un kill avec les assistants, partage selon les dégâts, Rejuvenator volé, fin de partie ;
- l'étude sur les joueurs : les trois règles de partage d'un kill, les composantes de variance, et un niveau estimé qui n'utilise que les parties précédentes ;
- la lecture des métadonnées de Valve (décodage protobuf) et la reconstruction des contributions : matrice par tranche, recalage d'une trajectoire décalée, deux morts dans la même tranche, soins, conversion des contrôles en dégâts ;
- la conversion des métadonnées d'une partie au format du data lake, pour la revue : rang moyen, rang absent, structures, Mid-Boss, objets, souls des assistances ;
- les moments de la revue : combats (kills groupés dans le temps et l'espace, début lu dans les dégâts de la démo), multi-kills, kills qui suivent un ulti, morts isolées, rapprochement des kills de la démo et des métadonnées, Rifts, Urne et cristaux ;
- le rapport de combat et la précision : ulti prêt ou en recharge, balles tirées estimées à partir du chargeur, mise en place, engagement, focus, ultis gardés, conversion, capacités touchées en combat (pièges et invocations écartés) ;
- les modèles de la revue : combats seconde par seconde, symétrie entre équipes, parts des facteurs, moment de bascule, précision pendant un combat, Mid-Boss et structures ;
- la macro et les notes de coach : présence minute par minute (jungle séparée selon la moitié de la carte, centre compté avec la voie bleue), voies à 10 minutes, contrôle des voies minute par minute, présence aux Rifts et au Mid-Boss, économie et comparaison au héros au même rang, participation aux combats, points forts et points à corriger avec leurs seuils ;
- les nouvelles variables du modèle (souls de chaque héros au dernier instantané, objets possédés à la seconde près) et le WPA des objets : comparaison à situation égale, achats annulés écartés ;
- le nommage des fichiers extraits, qui ne doit pas confondre deux partitions, et le choix des fichiers source qui couvrent une période.

`check_tables.py` complète ces tests sur les vraies données.

## Tables (`data/wpa.duckdb`)

| Table | Une ligne par | Contenu |
|---|---|---|
| `matches` | match | Date, rang moyen, version du mode, label `team0_won`, durée (contrôle uniquement) |
| `players` | joueur dans un match | Équipe, héros, lane, rang avant le match, abandon, totaux finaux (contrôle uniquement) |
| `snapshots` | joueur × instantané | Stats cumulées à 180…900 s, puis toutes les 300 s |
| `deaths` | mort | Instant, victime, tueur, temps de mort |
| `objectives` | structure | Catégorie, équipe propriétaire, instant de destruction |
| `mid_boss` | Mid-Boss | Mort du boss, récupération estimée du bonus (`claim_t`), équipes |
| `items` | achat | Instant, objet, revente, type (objet du magasin ou capacité), palier, prix |
| `match_context` | match | Draft des deux équipes, rang moyen, maximum et minimum par équipe |
| `states` | match × instant t | État de la partie à t, vu par équipe (`t0_*`, `t1_*`) |

La table `states` contient trois familles de variables :

- **Économie.** Net worth total et du joueur le plus riche, niveau, points de capacité, assists. Ces valeurs viennent du dernier instantané, et `info_age_s` dit depuis combien de secondes elles datent. S'y ajoutent la valeur des objets possédés (`item_value`) et le nombre d'objets de palier 4 (`items_t4`), qui sont à jour à la seconde.
- **Événements, exacts à la seconde.** Morts cumulées, joueurs actuellement morts et temps de mort restant (`respawn_wait_s`), structures perdues par catégorie, Mid-Boss tués, bonus récupérés, crédits Rejuvenator actifs, abandons.
- **Événements depuis le dernier instantané.** Morts, structures, bonus et achats pas encore reflétés dans le net worth.

## Règle anti-fuite

L'état à l'instant t n'utilise que ce qui est connu à t : les événements d'instant ≤ t et le dernier instantané d'instant ≤ t. Les stats ne sont jamais interpolées entre deux instantanés. Ni la durée du match ni les totaux finaux ne servent de variables. Le draft et les rangs sont connus avant la partie.

`check_tables.py` le vérifie. Il tronque toutes les données à 10, 20, 30 puis 40 minutes, recalcule les états et exige qu'ils soient identiques à ceux calculés sur les données complètes. Le test porte sur 2 000 matchs tirés au hasard pour chaque coupure, soit 200 000 états comparés, sans aucune différence.

## Résultats du modèle

Le modèle est testé sur **30 842 parties jouées du 7 au 19 décembre 2026**, postérieures à toutes les autres. Il est entraîné sur les parties du 5 novembre au 2 décembre, en divisant le poids d'une partie par deux tous les 7 jours d'ancienneté, car le jeu change chaque semaine. Il est calibré sur celles du 3 au 6 décembre. La probabilité calibrée est bornée entre 0,1 % et 99,9 % : des remontées existent, le modèle n'annonce jamais de certitude.

| Modèle | Log loss | Précision | Erreur de calibration (ECE) |
|---|---|---|---|
| Constante 0,5 | 0,6931 | 50,3 % | — |
| Régression logistique calibrée (sans objets possédés) | 0,5214 | 72,4 % | 0,002 |
| **LightGBM calibré** | **0,5205** | **72,5 %** | **0,002** |
| Régression logistique du WPA (sans objets), calibrée | 0,5228 | 72,3 % | 0,002 |

**Ce qu'apporte chaque famille de variables** (LightGBM, log loss sur le test) :

| Variables | Log loss | Précision |
|---|---|---|
| État de jeu seul | 0,5499 | 69,6 % |
| + valeur des objets | 0,5486 | 69,6 % |
| + rang | 0,5481 | 69,8 % |
| **+ draft** | **0,5267** | **72,1 %** |
| + draft + souls par héros | 0,5256 | 72,1 % |
| Tout, sauf les souls par héros | 0,5215 | 72,4 % |
| Tout, sauf les objets possédés | 0,5226 | 72,4 % |
| Tout | 0,5206 | 72,5 % |

- **Le draft fait la différence**, à toutes les phases de jeu et surtout au début.
  - À 5 minutes, le modèle a raison 62 % du temps, contre 57 % pour la règle « l'équipe la plus riche gagne ». C'est comparable aux 61 % que Batru annonce pour un modèle fondé sur le seul draft.
  - Les taux de victoire par héros vont de 42 % à 58 %, et ils sont corrélés à 0,86 entre la période d'entraînement et celle de test : le signal est réel, mais les patchs le déplacent.
- **Les mêmes souls ne valent pas autant sur tous les héros.** Savoir qui détient les souls de l'équipe (son net worth, héros par héros) améliore le log loss de 1,2 ×10⁻³ par partie (± 0,4), et celui du modèle du WPA de 0,56 ×10⁻³ (± 0,20). À 30 minutes, 1 000 souls de plus valent 0,7 point de probabilité de victoire sur Nurse Harrow, Solomon ou Vyper, deux fois plus que sur Lash ou Calico (0,3 point). Le modèle ne dit pas pourquoi : un build qui se renforce avec les souls, ou l'information qu'elles portent (un soutien riche signale une équipe qui domine). Le tableau complet est dans le [rapport](docs/rapport-modele.md).
- **Le build compte, pas la valeur des objets.** La valeur totale des objets possédés n'apporte presque rien : elle répète le net worth. Savoir quels objets de palier 3 et 4 chaque équipe possède améliore en revanche le log loss de 2,2 ×10⁻³ par partie (± 0,5), plus que le rang. Ces objets restent hors du modèle du WPA, car un achat dépense des souls déjà gagnées. La valeur de chaque choix d'achat est mesurée à part (voir plus bas).
- **LightGBM passe devant la régression logistique** grâce aux objets possédés, qu'elle n'utilise pas. Sans eux, la régression logistique reste meilleure (log loss 0,5217 contre 0,5226, avant calibration) : ses interactions héros × temps captent les héros qui montent en puissance ou déclinent au fil de la partie.
- **Le rang individuel aide peu.** Le matchmaking équilibre les équipes : l'écart de rang moyen entre elles est de 0,2 sous-rang en médiane. Deux autres projets avaient fait le même constat.

Précision à minute fixe :

| Minute | Règle « l'équipe la plus riche gagne » | Modèle |
|---|---|---|
| 5 | 56,9 % | 62,6 % |
| 15 | 66,1 % | 69,6 % |
| 30 | 79,5 % | 82,4 % |

Le détail par phase de jeu, la calibration et l'importance des variables sont dans le [rapport](docs/rapport-modele.md).

## WPA : ce que vaut chaque événement

![Courbe de probabilité de victoire d'un match remporté depuis 0,1 % de chances, le plancher du modèle](docs/img/remontee.png)

La probabilité de victoire est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté. Chaque variation revient à quelqu'un :

- à l'événement qui la provoque, pour une variation à l'instant même ;
- au « temps qui passe » entre deux événements (réapparitions, fin des crédits Rejuvenator, horloge) ;
- au draft pour la probabilité de départ ;
- à la destruction du Core pour le passage final à 1 ou 0.

Par construction, les WPA d'une équipe totalisent exactement +0,5 pour le vainqueur et −0,5 pour le perdant ; le script le vérifie. Le calcul porte sur les 30 842 parties de test, jamais vues par le modèle. Il utilise une variante du modèle sans les objets, mais avec les souls de chaque héros : un achat dépense des souls déjà gagnées, ce n'est pas une action qui crée de la valeur (sa valeur de choix est mesurée à part, voir [Ce que vaut chaque objet](#ce-que-vaut-chaque-objet)).

**Comment les vainqueurs construisent leur +50 %** (moyenne par match) :

| Famille d'événements | Solde net |
|---|---|
| Kills et morts | +44,3 % |
| Structures | +14,2 % |
| Mid-Boss et Rejuvenator | +3,6 % |
| Draft et rangs | +2,4 % |
| Temps qui passe | −14,2 % |
| Autres (économie, abandons, fin sans Core) | −0,4 % |

Le temps qui passe coûte aux vainqueurs, parce qu'une partie de l'avantage d'un kill s'efface quand la victime réapparaît. Les données le confirment : environ 95 % de cette dérive survient pendant qu'un joueur est mort ou réapparaît.

**Ce que vaut un événement** (gain moyen pour l'équipe qui en profite) :

- **Un kill** vaut +2,4 % avant 10 minutes et +5,4 % après 30, car le temps de mort et les primes augmentent. Il vaut +5,0 % quand la victime est au moins 20 % plus riche que son équipe, contre +4,2 % quand elle est au moins 20 % plus pauvre.
- **Une structure** : Walker +5,7 %, Guardian +4,5 %, Shrine +2,8 %, Base Guardian +2,3 %, Titan +1,6 %. Les structures intérieures valent moins, parce qu'elles tombent quand la partie est déjà jouée.
- **Le Mid-Boss** : sa mort rapporte +1,4 %, la récupération du Rejuvenator +4,1 %, et +4,9 % quand il est volé par l'équipe qui n'a pas tué le boss.
- **Un abandon** fait gagner +11,8 % à l'équipe adverse.

Côté joueurs, seuls les actes individuels sont crédités : kills, assistances, morts, dégâts sur les structures détruites, abandons. Les données ne disent pas qui a assisté chaque kill, seulement combien d'assistances chaque joueur gagne entre deux instantanés. Le gain d'un kill est donc partagé entre le tueur et ses assistants probables : un coéquipier qui a gagné A assistances pendant que son équipe faisait K kills compte pour A / K, le tueur pour 1. Les assistants reçoivent ainsi 60 % du gain des kills, et les héros de soutien, comme Paige ou Rem, ne sont plus pénalisés. Compter le tueur et chaque assistant à égalité reste une convention : l'étude ci-dessous montre que créditer le tueur seul mesure mieux le niveau d'un joueur. Le classement des héros et l'exemple détaillé sont dans le [rapport WPA](docs/rapport-wpa.md).

## Le WPA d'un joueur reflète-t-il son niveau ?

![Parties nécessaires pour juger un joueur et gain de prédiction du vainqueur, pour six mesures](docs/img/etude-joueurs.png)

Pour répondre, il faut beaucoup de parties par joueur. L'étude porte sur toutes les parties classées du 7 au 15 décembre : 360 192 parties et 425 193 joueurs, dont 63 464 ont au moins 20 parties. Le modèle n'a vu aucune de ces journées à l'entraînement. Chaque mesure est corrigée du héros joué, et deux questions sont posées :

- **Stabilité** : un joueur garde-t-il le même score d'une partie à l'autre ?
- **Valeur prédictive** : le passé des 12 joueurs aide-t-il à prédire le vainqueur, au-delà de ce que le modèle sait avant la partie (draft et rangs) ? La prédiction porte sur les 198 794 parties du 11 au 15 décembre, avec une validation croisée par jour.

Le WPA est comparé avec trois règles de partage d'un kill (tueur et assistants à égalité, tueur compté double, tueur seul) et avec trois mesures simples :

| Mesure | Parties pour juger un joueur | Gain de prédiction (log loss × 1 000) | Précision avant la partie |
|---|---|---|---|
| Aucune (draft et rangs seuls) | — | — | 58,3 % |
| WPA, tueur et assistants à égalité (règle du projet) | 33 | +10,5 | 59,9 % |
| WPA, tueur compté double | 31 | +13,4 | 60,4 % |
| **WPA, tueur seul** | 32 | **+17,6** | **61,1 %** |
| Kills + assistances − morts | 40 | +16,3 | 60,9 % |
| Part des souls de l'équipe | 18 | +9,2 | 59,8 % |
| Victoires | 430 | +2,7 | 58,7 % |

« Parties pour juger un joueur » : nombre de parties pour que la moyenne d'un joueur atteigne une fiabilité de 0,8.

- **Le WPA distingue les joueurs.** Il suffit d'environ 33 parties pour juger un joueur sur son WPA, contre 430 sur ses victoires. Chez les joueurs d'au moins 20 parties, la moyenne sur les parties paires et celle sur les parties impaires sont corrélées à 0,60.
- **Il aide à prédire les parties suivantes.** Avec le WPA passé des 12 joueurs, la précision avant la partie passe de 58,3 % à 61,1 %. Le modèle connaissait déjà les rangs : le rang ne résume donc pas tout le niveau d'un joueur.
- **Créditer le tueur seul donne un meilleur indicateur de niveau que le partage à égalité.** Son gain est plus élevé de 7,1 ± 0,4 (écart calculé partie par partie), pour une stabilité comparable. Deux raisons possibles. D'abord, on ne connaît les assistants de chaque kill qu'à l'intervalle près. Ensuite, le jeu donne une assistance à tout joueur proche de la victime, même s'il n'a rien fait ([mécaniques du jeu](docs/mecaniques-du-jeu.md#assistances--qui-est-crédité-dun-kill-)). Une assistance mesure donc surtout la présence dans le combat.
- **Kills + assistances − morts fait presque aussi bien** : 1,3 ± 0,6 de moins que le WPA tueur seul. Pour juger un joueur, donner à chaque kill sa valeur selon la situation apporte peu. Le WPA reste utile pour mesurer ce que vaut chaque événement et pour raconter une partie.
- **La part des souls est la mesure la plus stable, mais pas la plus prédictive.** Elle reflète peut-être le rôle pris dans l'équipe plus que le niveau.
- **Les morts, seules, ne prédisent presque rien** (+0,9), alors qu'elles sont aussi stables que le WPA total. Les joueurs qui gagnent le plus par leurs kills sont aussi ceux qui perdent le plus en mourant : les deux composantes sont corrélées à −0,40. Mourir souvent va avec un style agressif.
- **Les victoires ne disent presque rien sur 9 jours**, et les ajouter au WPA n'améliore pas la prédiction.

Le WPA du reste du projet garde le partage à égalité : il sert à créditer chaque action, assistances comprises, pas à classer les joueurs. Le détail est dans le [rapport de l'étude](docs/etude-joueurs.md).

Pour refaire l'étude :

```bash
WPA_DATA_DIR=data/joueurs python scripts/ingest_sample.py --since 2026-12-07 --until 2026-12-16 --all  # 111 fichiers source, 1,1 Go
WPA_DATA_DIR=data/joueurs python scripts/build_tables.py --no-grid  # tables silver seulement, sans la table d'états
WPA_DATA_DIR=data/joueurs python scripts/player_study.py            # docs/etude-joueurs.md et docs/img/etude-joueurs.png
```

`WPA_DATA_DIR` range ces données dans un dossier à part : l'échantillon principal (`data/`) n'est pas touché. Le WPA est calculé jour par jour avec le modèle de `models/`, chacun dans un processus neuf : environ 6 minutes par jour, et un jour déjà calculé n'est pas refait. La base occupe 7 Go. Le script refuse une période qui commence avant les journées de test du modèle.

## Partager un kill selon la contribution au combat

![WPA moyen par héros avec le partage à égalité et avec le partage selon la contribution](docs/img/etude-partage-kills.png)

Le data lake ne dit pas qui a fait les dégâts d'un kill. Valve publie pourtant, pour chaque partie, un fichier de métadonnées complet (environ 180 Ko) :

- une matrice des dégâts, soins et contrôles de chaque joueur sur chaque autre, cumulée par tranches de 3 minutes ;
- la trajectoire de chaque joueur à la seconde : position et pourcentage de vie.

`scripts/kill_contribution.py` croise les deux pour reconstituer chaque combat fatal à la seconde. Les dégâts d'un joueur sur la victime pendant une tranche sont répartis sur les secondes où il est à moins de 2 500 unités d'elle pendant qu'elle perd des points de vie. On garde la part qui tombe dans le combat fatal, c'est-à-dire les `time_to_kill_s` + 1 secondes avant la mort. Les soins aux alliés qui combattent près de la victime et les contrôles sur elle sont reconstitués de la même façon. Une seconde d'étourdissement vaut une seconde des dégâts de l'équipe sur la victime ; un ralentissement compte pour 0,2.

**Vérification sur des démos.** Les démos enregistrent chaque coup. Sur 285 kills de 3 parties :

| | Reconstruction à la seconde | Tranche de 3 minutes |
|---|---|---|
| Premier contributeur aux dégâts retrouvé | 82 % | 73 % |
| Écart moyen des parts de dégâts (0 = identiques, 1 = opposées) | 0,13 | 0,23 |

Les dégâts reconstitués représentent 97 % des dégâts réels. Le tueur n'est le premier contributeur aux dégâts que dans 58 % des kills. Les démos confirment aussi la règle des assistances : 22 % vont à des joueurs qui n'ont pas touché la victime dans ses 10 dernières secondes. Ces assistants sont à 1 300 unités d'elle en médiane, alors que 95 % des coéquipiers non crédités sont à plus de 2 900 unités.

**Sept règles de partage comparées** sur 1 987 parties classées du 7 au 15 décembre : toutes celles de 50 joueurs tirés au hasard parmi ceux qui ont au moins 25 parties sur la période, soit 146 186 kills, dont 97 % reconstitués.

| Règle | Part du crédit des kills pour les coéquipiers du tueur | Fiabilité d'une partie (IC 95 %) |
|---|---|---|
| Tueur et assistants à égalité (règle du projet) | 61 % | 0,075 (0,049 à 0,102) |
| Le tueur compte double | 45 % | 0,079 (0,052 à 0,106) |
| Tueur seul | 0 % | 0,069 (0,042 à 0,097) |
| Selon les dégâts du combat fatal | 51 % | 0,079 (0,052 à 0,106) |
| Dégâts + soins | 52 % | 0,081 (0,054 à 0,109) |
| Dégâts + soins + contrôles | 52 % | 0,081 (0,054 à 0,109) |

- **Sur la stabilité, aucune règle ne se distingue.** L'écart de fiabilité avec la règle du projet, calculé sur les mêmes rééchantillonnages des joueurs, contient 0 pour toutes les règles. Sur un premier échantillon de même taille, le tueur seul et le partage selon les dégâts arrivaient en tête : avec 50 joueurs suivis, ces différences sont du bruit. La valeur prédictive, qui départageait les règles dans l'étude des joueurs, demanderait les métadonnées de presque toutes les parties de la période.
- **La contribution change surtout le classement des héros.** Les héros qui font eux-mêmes les dégâts gagnent (Haze passe de +6,1 à +11,7 points de probabilité de victoire par partie, Drifter de +2,2 à +6,0). Ceux qui récoltent des assistances par leur présence perdent (Paige de +8,8 à +3,5, Nurse Harrow de +6,2 à +2,6).
- **Les soins et les contrôles comptent pour les soutiens.** Avec les dégâts seuls, Rem tombe à −0,2 et Nurse Harrow à −4,6 ; les soins les remontent à +5,9 et +2,8. Les contrôles font de même pour Dynamo, de +3,4 à +5,5.

Le WPA principal du projet garde le partage à égalité : la contribution demande un fichier par partie, et elle ne rend pas la mesure plus stable. Elle décrit en revanche mieux qui a fait chaque kill. Le détail est dans le [rapport de l'étude](docs/etude-partage-kills.md).

Pour refaire l'étude, après celle des joueurs :

```bash
WPA_DATA_DIR=data/joueurs python scripts/kill_sharing_study.py  # métadonnées de 1 987 parties (360 Mo), docs/etude-partage-kills.md
pip install -r requirements-demos.txt                           # facultatif, pour lire les démos
WPA_DATA_DIR=data/joueurs python scripts/demo_extract.py <match_id> ...  # extraits de démos (environ 300 Mo par démo, effacée une fois lue)
WPA_DATA_DIR=data/joueurs python scripts/saves_study.py         # docs/etude-sauvetages.md
```

Le téléchargement espace les requêtes de 1,5 s et reprend là où il s'est arrêté. Sans extraits de démos, le rapport omet la vérification coup par coup.

## Ce que valent les sauvetages de Dynamo

Quantum Entanglement téléporte Dynamo et, en lancement alternatif, les alliés proches. Pendant 1,4 s, ils sont invulnérables : l'effet appliqué porte l'étiquette `MODIFIER_STATE_INVULNERABLE` dans les fichiers du jeu. Un allié soustrait à une mort probable ne produit aucun événement, donc aucun WPA. `scripts/saves_study.py` estime cet apport en trois temps :

1. **Le risque de mort.** Un modèle estime la probabilité de mourir dans les 10 s selon la santé, sa baisse sur 3 s, les adversaires et alliés proches et la minute de jeu. Il apprend sur les trajectoires des 1 987 parties de l'étude précédente, soit 8,6 millions de situations. Sur des parties tenues à l'écart, son AUC est de 0,946, et il reste bien calibré dans les situations dangereuses.
2. **Les lancers.** Seules les démos les contiennent. Pour chaque joueur protégé, le modèle donne son risque de mourir sans le sort, d'après son état juste avant le lancer.
3. **La valeur.** Morts évitées = morts attendues sans le sort − morts réelles dans les 10 s. Chacune vaut le gain moyen d'un kill à ce moment de la partie.

| Joueurs protégés | Cas | Morts attendues sans le sort | Morts réelles | Morts évitées | WPA (points de %) |
|---|---|---|---|---|---|
| Alliés emmenés | 38 | 4,0 | 1 | +3,0 | +10,8 |
| Dynamo lui-même | 39 | 7,9 | 6 | +1,9 | +9,5 |
| Total | 77 | 12,0 | 7 | +5,0 | +20,3 |

Sur ces 39 lancers de 2 parties, le sort rapporte environ 10 points de probabilité de victoire par partie. C'est du même ordre que tout le WPA individuel moyen d'un Dynamo : +8,4 points par partie avec la règle du projet, +5,5 avec le partage selon la contribution. Ce chiffre illustre la méthode, ce n'est pas une estimation : deux parties, un seul joueur de Dynamo. Le modèle ne voit pas non plus les menaces que Dynamo anticipe, comme une capacité ultime adverse sur le point d'être lancée. Le détail est dans le [rapport](docs/etude-sauvetages.md). Le script enregistre aussi le modèle de risque (`models/risque_mort.txt`, local) : la page de revue s'en sert pour repérer les sauvetages de chaque partie, avec n'importe quelle capacité qui atteint un allié.

## Ce que vaut chaque objet

![WPA des objets en tête et en queue du classement](docs/img/etude-objets.png)

Acheter un objet ne crée pas de valeur en soi : on dépense des souls déjà gagnées, et c'est pourquoi le modèle du WPA ignore les objets. Mais à souls égales, tous les choix ne se valent pas. `scripts/item_study.py` mesure, pour chaque objet du magasin, si ses acheteurs gagnent plus souvent que ceux qui, dans la même situation, ont acheté autre chose. Il porte sur les 360 192 parties classées du 7 au 15 décembre, que le modèle n'a jamais vues, soit 70 millions d'achats.

- Pour chaque achat, on calcule la probabilité de victoire de l'équipe à la seconde de l'achat, puis l'écart au modèle : victoire (1 ou 0) moins cette probabilité.
- On le compare à celui des autres objets achetés dans la même situation : même héros, même palier, même tranche de 5 minutes, même dixième de probabilité de victoire. C'est la méthode du [WPA des objets de deadlock-api](https://github.com/deadlock-api/deadlock-api/tree/master/workers/wpa-tool), appliquée avec notre propre modèle.
- Le taux de victoire brut serait trompeur : un objet de palier 4 « gagne » 55 % du temps, parce qu'on l'achète quand on mène (54,6 % de probabilité de victoire au moment de l'achat).

Résultats :

- **Les objets se distinguent nettement.** Hors bruit de mesure, leurs WPA s'écartent de 0,60 point (écart type), pour une incertitude de 0,10 point par objet. Mesuré sur deux moitiés disjointes des parties, le classement se reproduit presque à l'identique (corrélation 0,97), et il reste stable d'une semaine à l'autre (0,96).
- **En tête** : Torment Pulse (+2,0 points), Cheat Death (+1,7), Magic Carpet (+1,7). **En queue** : Golden Goose Egg (−2,5), Disarming Hex (−2,1), Fury Trance (−2,0).
- **La valeur d'un objet dépend du héros** : pour un même objet, elle varie de 0,81 point d'un héros à l'autre, plus que d'un objet à l'autre. Bullet Lifesteal vaut +1,8 point sur Grey Talon et −3,7 sur McGinnis. Les paires rares sont rapprochées de la valeur de l'objet (Bayes empirique), pour ne pas prendre le bruit pour un effet.
- **deadlock-api trouve presque la même chose** avec son propre modèle et ses propres données : corrélation de 0,91 objet par objet, et de 0,87 par héros et objet. Avec notre modèle d'avant les souls par héros, la corrélation est de 0,999 : le résultat tient à la comparaison à situation égale, pas au modèle.
- **Ce n'est pas un effet causal.** Un objet acheté dans des situations que le modèle ne voit pas (un adversaire qui domine, une composition précise) hérite de leurs résultats, et le niveau des joueurs qui le choisissent passe en partie dans sa valeur.

```bash
WPA_DATA_DIR=data/joueurs python scripts/item_study.py   # environ 40 min : docs/etude-objets.md et docs/donnees/
```

Les valeurs par objet et par héros sont publiées dans [`docs/donnees/`](docs/donnees/) (agrégats, sans identifiant). Le détail par héros et par moment d'achat est dans le [rapport](docs/etude-objets.md).

## Revue d'une partie

![Revue d'une partie : la probabilité de victoire à côté de la carte, les quatre onglets et les trois points à revoir](docs/img/revue-partie.png)

`scripts/match_review.py` produit la revue d'une partie : une page HTML autonome, en anglais, qui s'ouvre dans un navigateur sans connexion, sur ordinateur ou sur téléphone. En haut, la courbe de probabilité de victoire et la carte restent toujours visibles. Dessous, quatre onglets :

- **Overview**, la vue d'équipe :
  - **trois points à revoir** : ce qui a coûté le plus de probabilité de victoire à l'équipe (combat perdu, Mid-Boss laissé, structure perdue, morts isolées), avec les faits. Pour un combat, un modèle donne les chances de le gagner seconde par seconde, le moment où elles basculent, et ce que pèse chaque facteur : joueurs, distance, vie, souls et objets, précision, héros, ultis prêts. Pour un Mid-Boss ou une structure, un autre dit ce qui se jouait juste avant ;
  - **ce qui a marché** : les gains les plus grands compte tenu de chances au plus bas, comme un combat renversé ;
  - **les moments clés** : les combats et les objectifs qui ont le plus fait bouger la probabilité de victoire ;
  - l'histoire de la partie, ses trois phases, et le bilan des objectifs ;
- **Fights** : tous les combats d'au moins 2 kills, le rapport de chacun, les deux équipes à cet instant et la chronologie ;
- **Macro** : les voies à 10 minutes, puis la macro minute par minute ;
- **Players** : pour le héros choisi, ce qu'il faut garder et travailler, son impact sur les kills et les objectifs, ses moments clés, ses achats et sa précision. L'impact ne compte ni les sauvetages, ni la protection, ni l'espace créé, ni le farm : la page le dit, ce n'est pas une note.

Sur la courbe, les gros marqueurs sont les moments clés, et les petits points les autres objectifs, dans la couleur de l'équipe qui en profite. Un clic ouvre une fiche sur place.

![Revue d'une partie : la fiche d'un combat, ouverte depuis la courbe](docs/img/revue-carte.png)

![Revue d'une partie : les moments clés](docs/img/revue-moments.png)

![Revue d'une partie : l'histoire de la partie, ses phases et le bilan des objectifs](docs/img/revue-coach.png)

![Revue d'une partie : la macro, avec le contrôle des voies, la présence des héros classés par voie de départ, les objectifs neutres et l'économie](docs/img/revue-macro.png)

Dans le détail, la page montre :

- **les moments clés du héros** : ses ultis et les héros qu'ils touchent, ses sauvetages (avec le risque que courait l'allié), ses multi-kills, et ses kills et morts qui ont le plus compté. Une mort porte une mention quand elle survient loin de tout allié (« isolated »), avec l'ulti prêt, loin devant sa propre vague dans la moitié adverse (« ahead of wave »), ou juste avant un objectif perdu (« objective lost ») ;
- **l'état de la partie à n'importe quel instant**, sur la carte du jeu : position et santé de chaque héros, structures encore debout, Rift actif, kills récents. Les équipes s'affichent avec leurs objets, et la partie peut se lire en accéléré ;
- **le détail de chaque moment** : kills d'un combat et dégâts infligés et subis par chaque héros, cibles et suites d'un ulti, part de chaque coéquipier dans un kill selon ses dégâts, soins et contrôles ; pour une mort, la distance à sa vague et les objectifs pris par l'adversaire pendant le temps de mort ; pour un sauvetage, la santé de l'allié, les adversaires autour et son risque de mourir ;
- **la macro** :
  - ses conclusions en quelques phrases : la voie la plus tenue par l'adversaire et la mieux tenue, les minutes passées dans la jungle adverse par chaque équipe, les Rifts, qui a le mieux et le moins bien farmé pour son héros, qui a manqué des combats d'équipe ;
  - minute par minute, sur un même axe : où se rencontrent les vagues de chaque voie (d'après les troopers de la démo, plus foncé au-delà d'un Guardian), avec les structures tombées, puis où était chaque héros (voie, jungle alliée ou adverse, base alliée ou adverse, mort) ;
  - qui était là à chaque Rift et au Mid-Boss, les Urnes livrées et les bonus des statues ;
  - les ganks avant 10 minutes : combats livrés dans une voie avec au moins un héros venu d'une autre voie, de quelle voie il vient, et le bilan du combat ;
  - l'économie de chaque joueur : souls à 10 et 20 minutes comparées à la médiane de son héros au même rang, souls par source, souls perdues à la mort, temps mort, premier objet de palier 4 comparé à la médiane, combats d'équipe joués ;
- **le rapport de chaque combat**, comme le ferait un coach :
  - la mise en place : qui est là, qui est mort ou ailleurs, les ultis prêts de chaque côté, l'écart de souls ;
  - qui engage, et avec quoi ;
  - la première mort ;
  - sur qui part le focus de chaque équipe ;
  - pour chaque héros : dégâts infligés et subis, balles qui touchent un héros sur les balles tirées, capacités qui touchent, ulti lancé, gardé ou en recharge ;
  - ce que l'équipe prend dans la minute qui suit ;
  - un bouton rejoue le combat sur la carte, zoomée sur la zone ;
- **la précision du héros** : sa précision au tir comparée à la médiane de son héros (calculée sur 3 967 parties classées), la part de ses balles qui touchent un héros, ses headshots, et pour chaque capacité faite pour toucher un adversaire, la part des lancers en combat qui touchent ;
- **le bilan des 12 joueurs** : dégâts aux héros, dégâts subis, soins et boucliers donnés aux alliés, dégâts aux objectifs, last hits, précision et écart à la médiane du héros, capacités touchées, impact. Une phrase signale qui tire nettement moins bien que d'habitude sur son héros, et quelles capacités ratent le plus ;
- **la chronologie** de la partie, filtrable (kills, objectifs, héros choisi), et **les achats du héros** avec la valeur de chaque objet pour lui, tirée de l'étude des objets.

![Revue d'une partie : le rapport d'un combat, avec la mise en place, le déroulé, le focus et chaque héros](docs/img/revue-combat.png)

![Revue d'une partie : la précision du héros au tir et aux capacités, comparée à son héros](docs/img/revue-precision.png)

![Revue d'une partie : la chronologie et les achats du héros](docs/img/revue-achats.png)

Dans la revue, un kill est partagé selon la contribution au combat plutôt qu'à égalité. L'étude précédente montre que cette règle n'est pas plus stable, mais elle décrit mieux qui a fait chaque kill, et c'est ce qu'une revue doit montrer.

```bash
python -m venv .venv-demos && .venv-demos/Scripts/pip install -r requirements-demos.txt  # une fois, pour lire les démos
python scripts/match_review.py <match_id> --ouvrir         # data/reviews/<match_id>.html, ouverte dans le navigateur
python scripts/match_review.py <match_id> --joueur Dynamo  # joueur sélectionné à l'ouverture
python scripts/match_review.py <match_id> --joueur Dynamo --noms NousAutres EnFace  # noms des équipes, celle du joueur en premier
python scripts/match_review.py <match_id> --anonyme        # sans numéro de partie ni date
python scripts/match_review.py <match_id> --sans-demo      # métadonnées seules
WPA_DATA_DIR=data/joueurs python scripts/hero_reference.py  # références de précision par héros (docs/donnees/), 4 min
WPA_DATA_DIR=data/joueurs python scripts/farm_reference.py  # références de farm et d'objets par héros et par rang, 15 s
WPA_DATA_DIR=data/joueurs python scripts/saves_study.py     # modèle de risque de mort, pour les sauvetages (models/), 1 min
WPA_DATA_DIR=data/joueurs python scripts/notes_study.py     # seuils des notes de coach (docs/etude-notes.md), 11 min
WPA_DATA_DIR=data/joueurs python scripts/notes_study.py --demos 70  # + notes de la démo : 70 démos, environ 15 Go, 45 min
```

La revue fonctionne pour toute partie que deadlock-api a enregistrée, y compris celles du jour. Le script télécharge le fichier de métadonnées de la partie (environ 1 Mo) et le convertit au format du data lake. Il applique ensuite le même SQL et le même modèle que le reste du projet. Sur 25 parties tirées au hasard, les tables obtenues sont identiques, ligne à ligne, à celles construites depuis le data lake.

**Les parties privées** (tournois, entraînements). Le jeu n'y enregistre pas de rang : le modèle ne sait donc pas quelle équipe est la plus forte, et il a appris la valeur du draft sur des parties classées. Deux corrections, réglées sur 853 parties privées de décembre 2026 entre habitués :

- **le draft compte pour moitié** : seul, il désigne le vainqueur dans 56 % des cas (intervalle à 95 % : 52 à 59 %), mais environ deux fois moins fort qu'annoncé (pente de calibration de 0,54, de 0,29 à 0,80) ;
- **l'écart de rang des équipes** s'ajoute, d'après le rang classé actuel de chaque joueur (deadlock-api). Il est plafonné à un rang et s'efface avec le temps. Il faut au moins quatre rangs connus par équipe ; sinon, seul le draft compte.

Avec les deux, le modèle désigne le vainqueur dans 67 % des cas au départ. Toujours jugé sur des groupes de joueurs qui n'ont pas servi au réglage, le rang améliore la log loss de 0,067 au départ (de 0,039 à 0,095) et de 0,024 à 10 minutes (de 0,006 à 0,041) ; à 20 minutes, le gain n'est plus net. Le rang d'aujourd'hui donne le même résultat que le dernier rang connu avant chaque partie. L'expérience et le winrate des joueurs sur leur héros ont été testés aussi : leur gain n'est pas prouvé sur cet échantillon, ils ne sont pas utilisés. Ces joueurs ne sont pas tous des pros.

**La voie de départ** est celle où le joueur se trouve vraiment entre 0:30 et 4:00. Le jeu attribue une voie à chacun (`assigned_lane`), mais les équipes les échangent : c'est le cas d'au moins un joueur dans 92 % de 216 parties privées, contre 7,5 % de 120 parties classées.

**La précision.** Les tirs, les tirs qui touchent, les balles sur les héros et les headshots viennent des compteurs de Valve ; ils sont exacts pour toute partie. La précision dépend surtout de l'arme : chaque joueur est donc comparé à la médiane de son héros, que `scripts/hero_reference.py` calcule sur les 3 967 parties dont les métadonnées sont déjà téléchargées (`docs/donnees/precision-heros.csv`). Combat par combat, la démo donne les balles qui touchent un héros : elles retombent exactement sur le compte de Valve pour 8 joueurs sur 12 de la partie de test, et la revue recale les autres sur ce total. La démo n'enregistre pas les tirs, mais le niveau du chargeur à chaque tick : les chargeurs vidés, convertis en balles grâce aux compteurs de Valve, donnent les balles tirées pendant le combat. Côté capacités, ne comptent que l'ulti et les capacités qui touchent un héros adverse dans la plupart des parties (`docs/donnees/capacites-heros.csv`) ; un piège ou une invocation, dont les effets arrivent surtout plus de 3 secondes après le lancer, n'est pas compté comme raté.

**La macro et les notes de coach.** `scripts/farm_reference.py` calcule, sur les 362 098 parties classées de la base, le net worth à 10, 20 et 30 minutes et l'instant du premier objet de palier 3 et 4, par héros et par rang moyen de la partie (`docs/donnees/farm-heros.csv`). La revue compare chaque joueur à son héros au même rang. Une voie est la bande de 1 000 unités de part et d'autre de sa ligne de tyrolienne : 47 des 51 camps de neutres de la carte tombent hors des voies, et les laners y restent 87 % du temps entre 1:30 et 6:00. Chaque case de la présence d'un héros donne la zone où il a passé le plus de temps dans la minute ; les pourcentages sont des parts du temps sur toute la partie (une position toutes les 3 secondes), pour qu'une incursion courte compte. Le contrôle de chaque voie est, minute par minute, l'endroit où se rencontrent les vagues : le milieu entre les troopers les plus avancés des deux équipes, relevés dans la démo toutes les 5 secondes. Les Guardians marquent le seuil entre « sa moitié » et « au-delà du Guardian ». La jungle est séparée selon la moitié de la carte où elle se trouve : violet uni pour la jungle alliée, violet rayé pour la jungle adverse ; les rayures les distinguent aussi sans compter sur la couleur, et le violet reste distinct des trois voies, y compris pour les daltoniens (vérifié avec le validateur de palette, en clair et en sombre). Les bases sont en gris, plus clair chez soi. Les notes de coach ne signalent que des écarts nets, avec des seuils réglés sur 23 844 joueurs-parties (voir plus bas) ; la page donne chaque seuil. Ce sont des pistes de revue, pas des verdicts.

**Les morts, les sauvetages et les ganks.** Une mort est « ahead of wave » quand elle survient dans une voie, à 1 500 unités ou plus devant le trooper le plus avancé de sa propre vague (relevé dans la démo au plus 10 s avant), dans la moitié adverse de la carte. Un objectif compte comme perdu après une mort quand l'adversaire le prend dans les 30 secondes qui suivent, le héros étant toujours mort : en fin de partie, le temps de mort dépasse la minute, et un objectif perdu bien plus tard tient au combat plus qu'à cette mort. Un sauvetage reprend la méthode de l'étude des sauvetages de Dynamo, étendue à toute capacité qui atteint un allié (soin, bouclier, téléportation, invulnérabilité…) : juste avant le lancer, le modèle de risque de `scripts/saves_study.py` estime la probabilité que l'allié meure dans les 10 secondes, d'après sa santé, la santé perdue sur 3 s, les adversaires et alliés proches et la minute de jeu. Le lancer devient un sauvetage si ce risque atteint 25 % et que l'allié survit. Les fuites sur soi-même ne sont pas comptées. Sur les deux parties de test, la revue trouve 5 et 1 sauvetages, 6 et 1 morts devant sa vague, et 3 et 7 combats avec un gank avant 10 minutes. Un gank est un combat livré dans une voie avant 10 minutes, auquel prend part au moins un héros d'une autre voie de départ ; prennent part le tueur, ses assistants (démo) ou, sans démo, les adversaires de la victime à portée d'assistance. Une tentative sans kill n'est pas vue. Les notes de coach signalent deux morts ou plus devant sa vague (démo), trois morts ou plus suivies d'un objectif perdu, deux ganks gagnés, et chaque sauvetage.

**La démo de la partie** apporte ce que les métadonnées ne donnent pas, ou seulement à 3 minutes près : chaque ulti et les héros qu'il touche (par ses dégâts ou ses effets), la capacité de chaque coup fatal, les assistants exacts, les Rifts, l'Urne, chaque cristal du Mid-Boss et les dégâts entre héros seconde par seconde. `scripts/demo_events.py` la télécharge (environ 300 Mo), en extrait ces événements (quelques dizaines de Ko, dans `data/reviews/demos/`) puis l'efface. Il tourne dans l'environnement des démos (`.venv-demos`, ou l'interpréteur que donne `WPA_DEMO_PYTHON`). Une revue prend alors environ une minute, contre quelques secondes sans démo. Quand la démo n'est pas disponible, la page se construit avec les métadonnées seules : combats, objectifs et morts isolées restent, sans les ultis, les Rifts, l'Urne ni les cristaux.

Les icônes des héros, des objets et des capacités et la carte viennent de l'API d'assets de deadlock-api. Elles sont gardées dans `data/reference/assets/` et intégrées à la page, qui n'appelle aucun serveur à l'affichage. L'API place chaque structure par le coin d'une case de 10 % de la carte : la page la recentre, ce qui la pose sur la position relevée dans les démos.

La mise en forme suit le skill [unslop](https://github.com/heydamir/unslop) de Damir Sokolovsky (CC BY 4.0) : cadre neutre, une seule couleur d'accent, le bleu et le rouge réservés aux deux équipes, des timecodes qui placent la lecture à l'instant.

La page ne contient ni identifiant de compte ni nom de joueur : les joueurs y sont désignés par leur héros. `--compte` sélectionne un joueur par son identifiant sans l'écrire dans la page. Les revues restent dans `data/reviews/`, hors du dépôt. Le modèle a appris sur les parties classées du 5 novembre au 2 décembre : pour une partie récente, il ignore les patchs suivants, et le script prévient si la partie n'est pas une partie classée en mode Normal.

## Ce qui fait gagner un combat

La probabilité de victoire dit combien un combat a coûté, pas pourquoi. `scripts/fight_study.py` apprend donc un second modèle, sur 61 825 combats d'au moins deux morts dans 3 967 parties classées. Il donne les chances de gagner **à chaque seconde**, de 30 secondes avant la première mort à la fin du combat. La page en tire une courbe, et dit quand elle a basculé et qui est arrivé à ce moment-là.

| Instant | Bon vainqueur, parties classées | Bon vainqueur, parties privées |
|---|---|---|
| 30 s avant la première mort | 64 % | 68 % |
| 10 s avant | 71 % | 73 % |
| À la première mort | 88 % | 88 % |

Aucune de ces parties n'a servi à l'apprentissage. Dix secondes avant la première mort, à partir d'une situation égale :

| Avantage | Chances de gagner le combat |
|---|---|
| Avance de 5 % en souls et en objets, à 20 minutes | +11 points |
| Un joueur de plus sur place (moins de 1 500 unités) | +9 points |
| Un joueur de plus à proximité (1 500 à 5 000 unités) | +8 points |
| Équipe plus proche du combat de 1 000 unités en moyenne | +5 points |
| 10 points de vie moyenne de plus | +4 points |
| Un ulti prêt de plus (61 démos, entre +1 et +6) | +4 points |
| 10 points de précision de plus que d'habitude, avant le combat | +3 points |

Les héros comptent aussi, chacun par un poids moyen. La précision **pendant** le combat est affichée à côté, comparée à celle de chaque joueur dans ses autres combats ; elle n'entre pas dans les chances, car on vise aussi mieux quand le combat tourne bien.

`scripts/objective_study.py` fait de même pour les objectifs : 30 secondes avant la mort du Mid-Boss, le modèle sait qui va le prendre dans 96 % des cas (91 % en parties privées), et il estime le risque qu'une structure attaquée tombe dans les 30 secondes.

Ce sont des associations, pas des causes. Méthode, calibration et limites : [combats](docs/etude-combats.md), [objectifs](docs/etude-objectifs.md). Les poids sont dans `docs/donnees/` : la page les applique sans appeler aucun service, et aucun texte n'est écrit pour une partie en particulier.

```bash
WPA_DATA_DIR=data/joueurs python scripts/fight_study.py       # 4 min, 30 s une fois les parties lues
WPA_DATA_DIR=data/joueurs python scripts/objective_study.py   # 5 s ensuite
```

## Les notes de coach mesurent-elles quelque chose ?

La revue donne à chaque joueur au plus trois points à garder et trois à travailler. Leurs seuils étaient fixés à la main. `scripts/notes_study.py` les éprouve sur les 1 987 parties de l'étude du partage des kills : il refait la revue de chacune sans démo, avec le code de la page, soit 23 844 joueurs-parties dont 61 joueurs réguliers (au moins 20 parties). Les 17 notes qui ne demandent pas la démo sont jugées sur trois critères :

- **la fréquence** : une note qui sort pour un joueur sur trois ne distingue personne ;
- **la constance** : un joueur souvent signalé sur ses parties paires l'est-il aussi sur ses parties impaires ? Une note qui révèle une habitude mérite d'être travaillée ; une note qui tombe au hasard des parties décrit seulement la partie ;
- **le lien avec la victoire** : l'équipe du joueur signalé gagne-t-elle plus ou moins souvent que ne le prévoit le modèle au début de la partie ?

Résultats :

1. **Les seuils fixés à la main étaient trop larges.** La plupart des notes sortaient pour 20 à 43 % des joueurs. Les nouveaux seuils les ramènent à 10 à 14 % : précision à 8 points de la médiane du héros (au lieu de 5), voie à 2 500 souls d'écart à 10 minutes (au lieu de 1 000), farm à +20 % ou −12 % de la médiane du héros au même rang (au lieu des quartiles), premier objet de palier 4 à 5 minutes d'avance ou de retard, temps mort à 18 % de la partie, trois morts isolées faisant 40 % des morts, trois morts suivies d'un objectif perdu, triple kill.
2. **La précision et le timing des objets sont des habitudes.** La note de précision revient d'une moitié des parties à l'autre avec une corrélation de 0,85 à 0,90, et 4 parties suffisent pour que la précision moyenne d'un joueur soit fiable à 0,8. Le premier objet de palier 4 suit (0,74 à 0,83), puis le farm au-dessus du héros (0,69) et le temps mort (0,66). À l'inverse, le farm sous le héros (0,25), la voie perdue (0,30) ou les morts suivies d'un objectif perdu (0,19) varient surtout d'une partie à l'autre : ces notes décrivent la partie plus que le joueur.
3. **Les notes connues à 10 ou 20 minutes n'apprennent rien de plus que le modèle à cet instant.** Une voie perdue de 2 500 souls coûte 17,8 points de victoire par rapport à la prévision du début, mais 1,4 point seulement (non significatif) par rapport à celle de la 10e minute : le modèle voit déjà les souls de l'équipe. Ces notes disent où la partie s'est jouée, pas ce qui va arriver.
4. **Les notes mesurées sur toute la partie suivent le résultat.** Temps mort (−26,6 points) ou morts suivies d'un objectif perdu (−38,1) : une équipe qui perd meurt davantage, et l'écart mêle cause et conséquence.
5. **Deux notes sont retirées.** « Absent des combats d'équipe » : les équipes de ces joueurs gagnent même un peu plus que prévu (+1,7 point), sans doute parce qu'ils poussent une voie pendant ce temps. La page montre toujours les combats joués, sans jugement. « Ganks perdus » : rare (1 %) et sans constance (0,11).

**Les notes qui demandent la démo.** `notes_study.py --demos 70` lit la démo de 70 parties de l'échantillon (5 parties de 14 joueurs réguliers tirés au hasard). 8 n'avaient plus de démo et 3 démos sont inutilisables (deux vides, une décalée de 23 minutes), soit 60 parties et 720 joueurs-parties. C'est peu : les intervalles sont larges, et trop peu de joueurs reviennent d'une partie à l'autre pour mesurer la constance.

1. **Trois règles changent.** « Ulti décisif » sortait pour 54 % des joueurs, sans lien avec la victoire (+0,5 point) : 3 héros touchés *ou* 2 kills récompensait surtout les ultis de zone. Il faut désormais 3 héros touchés *et* 2 d'entre eux tués ensuite par l'équipe : 13 % des joueurs, dont les équipes gagnent 24 points de plus que prévu. « Ulti gardé dans un combat perdu » sortait pour 83 % des joueurs, la plupart des combats n'étant qu'un kill : la note ne compte plus que les combats d'équipe perdus (3 morts ou plus) où l'ulti était prêt dès le début, et en demande deux (8 %). « Morts avec l'ulti prêt » visait surtout Vindicta, dont l'ulti est prêt à 82 % de ses morts : la note compare désormais à la part habituelle du héros (`docs/donnees/ulti-heros.csv`) et sort pour 9 % des joueurs.
2. **Trois notes sont retirées.** La part des lancers qui touchent ne dit rien du résultat, même rapportée à la médiane de chaque capacité : « capacité qui touche peu » et « capacité qui touche souvent » vont plutôt à l'inverse de ce qu'elles annoncent. Un ulti qui ne touche aucun héros sert souvent à se déplacer ou à fuir, et les équipes de ces joueurs gagnent plutôt plus que prévu (+5,3 points). Le détail des combats montre toujours ces chiffres, sans jugement.
3. **Morts devant sa vague et sauvetages restent tels quels** : 9 % et 14 % des joueurs.
4. **L'étude a révélé deux défauts de la revue.** Une démo vide ou décalée dans le temps faisait planter la page ; la revue l'ignore désormais et le dit (ses kills doivent tomber sur les morts des métadonnées). L'ulti de Grey Talon, un hibou qu'il pilote, n'apparaît pas parmi les lancers de la démo : la page le croyait gardé dans tous les combats. Une recharge qui commence pendant le combat compte maintenant comme un lancer.

Le téléchargement des démos reprend là où la connexion a coupé : avec quatre téléchargements simultanés, les coupures étaient fréquentes et silencieuses, et la démo tronquée devenait illisible.

Le lecteur de métadonnées (`scripts/match_metadata.py`) décode désormais tous les champs que lit la revue, ce qui permet de la construire depuis les fichiers déjà téléchargés : sur deux parties, la revue obtenue est identique à celle construite depuis l'API, à un pixel de trajectoire près.

## Ce que montrent les contrôles

Les chiffres portent sur 137 759 matchs valides.

- 447 matchs sur 138 206 sont exclus parce qu'ils n'ont pas exactement 12 joueurs.
- La liste des morts concorde à 100 % avec les totaux finaux. Ce n'est pas le cas des compteurs `stats.deaths`, qui dépassent les morts réelles dans 0,6 % des instantanés avant 15 minutes, 6,7 % entre 15 et 30 minutes et 27 % après 30 minutes. La cause reste inconnue.
- **Last Stand.** 26 140 joueurs meurent de nouveau avant la fin du temps de mort affiché. Tous étaient morts au moment où leur propre Titan est tombé. Une fois la règle du Last Stand appliquée, il n'en reste aucun.
- **Rejuvenator.** Les morts annulées par un crédit sont presque absentes des données. Dans les 3 minutes qui suivent la récupération, l'équipe porteuse meurt 0,63 fois par minute, contre 1,51 pour l'autre.
- 10,9 % des bonus de Mid-Boss sont récupérés par l'équipe qui n'a pas tué le boss.
- Toutes les lignes d'achat correspondent à un objet ou à une capacité connus de l'API d'assets.
- Team0 gagne 49,7 % des matchs : la carte ne favorise aucun côté.

## Limites connues

- L'économie peut dater de 5 minutes, et elle est inconnue avant 3 minutes. La valeur des objets possédés, à jour à la seconde, et les variables « depuis le dernier instantané » compensent en partie.
- L'instant de récupération du bonus du Mid-Boss est estimé : mort du boss + chute des cristaux + 1 s.
- `team_claimed` ne donne qu'une équipe alors que les 3 cristaux peuvent être partagés. Dans ce cas, il désigne le plus souvent l'équipe majoritaire, mais pas toujours.
- L'Unstable Rift n'est visible qu'à travers les souls versées aux instantanés : on sait quelle équipe l'a pris, à 3 à 5 minutes près.
- La force des héros dérive d'un patch à l'autre. L'entraînement privilégie les parties récentes et inclut des parties d'après les patchs des 26, 29 et 30 novembre, mais le modèle reste à réentraîner régulièrement.
- **WPA** : les assistants de chaque kill sont estimés à l'échelle de l'intervalle entre deux instantanés (l'étude du partage selon la contribution les reconstitue à la seconde, sur un échantillon) ; les soins et boucliers qui ne mènent pas à un kill ne sont pas crédités, pas plus que les alliés sauvés d'une mort probable ; l'économie est créditée à l'équipe, pas aux joueurs qui farment ; le WPA mesure une association, pas un effet causal.
- La comparaison avec les autres projets n'est pas directe : autres données, autres modes de jeu, autre période. Deadlock Power Curves annonce par exemple 72 % de précision à 15 minutes et 82 % à 30 minutes.
- **WPA des objets** : chaque objet est mesuré seul, sans les combinaisons ni l'ordre d'achat ; les valeurs suivent l'équilibrage de la période étudiée et changeront avec les patchs.
