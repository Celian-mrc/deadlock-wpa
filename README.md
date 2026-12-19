# Deadlock WPA

[![Tests](https://github.com/Celian-mrc/deadlock-wpa/actions/workflows/tests.yml/badge.svg)](https://github.com/Celian-mrc/deadlock-wpa/actions/workflows/tests.yml)

Probabilité de victoire en cours de partie et *Win Probability Added* (WPA) par événement et par joueur pour Deadlock, à partir du data lake public de [deadlock-api.com](https://deadlock-api.com).

> Projet personnel, non commercial, **non affilié à Valve ni à deadlock-api**. Les données extraites restent en local (`data/` est exclu du dépôt) et les identifiants de joueurs doivent être pseudonymisés avant toute publication.

## Avancement

- [x] Tri des 164 colonnes de `match_player` : [docs/selection-des-colonnes.md](docs/selection-des-colonnes.md)
- [x] Extraction de 24 journées Ranked Beta Season 2, soit 69 069 parties (bronze)
- [x] Tables propres (silver) et table d'états `(match, t)` (gold), avec contrôles qualité et test anti-fuite
- [x] Mécaniques du jeu intégrées et vérifiées sur les données : [docs/mecaniques-du-jeu.md](docs/mecaniques-du-jeu.md)
- [x] Modèle de probabilité de victoire enrichi (draft, rang, objets) et étude d'ablation : [docs/rapport-modele.md](docs/rapport-modele.md)
- [x] WPA par événement, par joueur et par équipe : [docs/rapport-wpa.md](docs/rapport-wpa.md)

## Lancer le pipeline

```bash
pip install -r requirements.txt
python scripts/fetch_reference.py                                 # objets, héros, rangs : data/reference/
python scripts/ingest_sample.py --since 2026-11-05 --n-files 24  # bronze : data/raw/match_player/*.parquet
python scripts/build_tables.py --step 60                          # silver + gold : data/wpa.duckdb
python scripts/check_tables.py                                    # contrôles (code de sortie 1 en cas d'échec)
python scripts/train_model.py                                     # modèles (models/) et docs/rapport-modele.md
python scripts/compute_wpa.py                                     # WPA (tables wpa_*) et docs/rapport-wpa.md
python scripts/plot_wpa_example.py                                # graphique docs/img/remontee.png
```

L'extraction ne lit que les colonnes retenues dans [config/column_selection.csv](config/column_selection.csv), soit environ 16 % du volume. Elle ne garde que les parties Ranked en mode Normal. Il faut environ 3 minutes pour 24 fichiers source. Un fichier déjà extrait n'est pas relu, sauf s'il lui manque une colonne ajoutée depuis à la sélection.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Les tests tournent sur un match fictif construit à la main (`tests/conftest.py`), sans le data lake ni les données locales. GitHub Actions les exécute à chaque pull request. Ils vérifient :

- les règles de la table d'états : morts et temps de mort restant, Last Stand, fenêtre du Rejuvenator, valeur des objets possédés, événements depuis le dernier instantané ;
- l'absence de fuite, en recalculant les états sur des données tronquées ;
- l'attribution du WPA : conservation à ±0,5, partage entre événements simultanés, partage selon les dégâts, Rejuvenator volé, fin de partie.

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

Le modèle est testé sur **18 818 parties jouées du 5 au 17 décembre 2026**. Elles sont postérieures à toutes les parties d'entraînement, qui ont eu lieu du 5 au 25 novembre.

| Modèle | Log loss | Précision | Erreur de calibration (ECE) |
|---|---|---|---|
| Constante 0,5 | 0,693 | 50,5 % | — |
| LightGBM calibré | 0,527 | 71,9 % | 0,004 |
| **Régression logistique calibrée** | **0,524** | **72,2 %** | **0,004** |

**Ce qu'apporte chaque famille de variables** (LightGBM, log loss sur le test) :

| Variables | Log loss | Précision |
|---|---|---|
| État de jeu seul | 0,552 | 69,3 % |
| + objets | 0,551 | 69,4 % |
| + rang | 0,552 | 69,5 % |
| **+ draft** | **0,529** | **71,8 %** |
| Tout | 0,527 | 71,9 % |

- **Le draft fait la différence**, à toutes les phases de jeu et surtout au début.
  - À 5 minutes, la précision passe de 57 % à 62 %. C'est comparable aux 61 % que Batru annonce pour un modèle fondé sur le seul draft.
  - Les taux de victoire par héros vont de 41 % à 58 %, et ils restent corrélés à 0,79 entre novembre et décembre : le signal est réel, mais les patchs le déplacent.
- **La régression logistique devance LightGBM.** Ses interactions héros × temps captent les héros qui montent en puissance ou déclinent au fil de la partie.
- **Les objets n'apportent presque rien.** Le modèle s'en sert pourtant beaucoup, mais à la place du net worth : ils portent la même information économique.
- **Le rang individuel n'aide pas.** Le matchmaking équilibre les équipes : l'écart de rang moyen entre elles est de 0,2 sous-rang en médiane. Deux autres projets avaient fait le même constat.

Précision à minute fixe :

| Minute | Règle « l'équipe la plus riche gagne » | Modèle |
|---|---|---|
| 5 | 56,1 % | 61,6 % |
| 15 | 66,2 % | 69,7 % |
| 30 | 79,3 % | 82,1 % |

Le détail par phase de jeu, la calibration et l'importance des variables sont dans le [rapport](docs/rapport-modele.md).

## WPA : ce que vaut chaque événement

![Courbe de probabilité de victoire d'un match remporté depuis moins de 0,1 % de chances](docs/img/remontee.png)

La probabilité de victoire est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté. Chaque variation revient à quelqu'un :

- à l'événement qui la provoque, pour une variation à l'instant même ;
- au « temps qui passe » entre deux événements (réapparitions, fin des crédits Rejuvenator, horloge) ;
- au draft pour la probabilité de départ ;
- à la destruction du Core pour le passage final à 1 ou 0.

Par construction, les WPA d'une équipe totalisent exactement +0,5 pour le vainqueur et −0,5 pour le perdant ; le script le vérifie. Le calcul porte sur les 18 818 parties de test, jamais vues par le modèle. Il utilise une variante du modèle sans les objets : un achat dépense des souls déjà gagnées, ce n'est pas une action qui crée de la valeur.

**Comment les vainqueurs construisent leur +50 %** (moyenne par match) :

| Famille d'événements | Solde net |
|---|---|
| Kills et morts | +44,2 % |
| Structures | +14,5 % |
| Mid-Boss et Rejuvenator | +3,6 % |
| Draft et rangs | +2,5 % |
| Temps qui passe | −14,4 % |
| Autres (économie, abandons, fin sans Core) | −0,4 % |

Le temps qui passe coûte aux vainqueurs, parce qu'une partie de l'avantage d'un kill s'efface quand la victime réapparaît. Les données le confirment : environ 94 % de cette dérive survient pendant qu'un joueur est mort ou réapparaît.

**Ce que vaut un événement** (gain moyen pour l'équipe qui en profite) :

- **Un kill** vaut +2,0 % avant 10 minutes et +5,5 % après 30, car le temps de mort et les primes augmentent. Il vaut +5,0 % quand la victime est au moins 20 % plus riche que son équipe, contre +4,1 % quand elle est au moins 20 % plus pauvre.
- **Une structure** : Walker +5,5 %, Guardian +4,3 %, Shrine +2,8 %, Base Guardian +2,5 %, Titan +1,7 %. Les structures intérieures valent moins, parce qu'elles tombent quand la partie est déjà jouée.
- **Le Mid-Boss** : sa mort rapporte +1,3 %, la récupération du Rejuvenator +4,1 %, et +4,9 % quand il est volé par l'équipe qui n'a pas tué le boss.
- **Un abandon** fait gagner +13,8 % à l'équipe adverse.

Côté joueurs, seuls les actes individuels sont crédités : kills, assistances, morts, dégâts sur les structures détruites, abandons. Les données ne disent pas qui a assisté chaque kill, seulement combien d'assistances chaque joueur gagne entre deux instantanés. Le gain d'un kill est donc partagé entre le tueur et ses assistants probables : un coéquipier qui a gagné A assistances pendant que son équipe faisait K kills compte pour A / K, le tueur pour 1. Les assistants reçoivent ainsi 61 % du gain des kills, et les héros de soutien, comme Paige ou Rem, ne sont plus pénalisés. Compter le tueur et chaque assistant à égalité reste une convention, que les données publiques ne permettent pas encore de valider. Le classement des héros et l'exemple détaillé sont dans le [rapport WPA](docs/rapport-wpa.md).

## Ce que montrent les contrôles

Les chiffres portent sur 68 846 matchs valides.

- 223 matchs sur 69 069 sont exclus parce qu'ils n'ont pas exactement 12 joueurs.
- La liste des morts concorde à 100 % avec les totaux finaux. Ce n'est pas le cas des compteurs `stats.deaths`, qui dépassent les morts réelles dans 0,6 % des instantanés avant 15 minutes, 6,8 % entre 15 et 30 minutes et 27 % après 30 minutes. La cause reste inconnue.
- **Last Stand.** 13 188 joueurs meurent de nouveau avant la fin du temps de mort affiché. Tous étaient morts au moment où leur propre Titan est tombé. Une fois la règle du Last Stand appliquée, il n'en reste aucun.
- **Rejuvenator.** Les morts annulées par un crédit sont presque absentes des données. Dans les 3 minutes qui suivent la récupération, l'équipe porteuse meurt 0,63 fois par minute, contre 1,50 pour l'autre.
- 10,9 % des bonus de Mid-Boss sont récupérés par l'équipe qui n'a pas tué le boss.
- Toutes les lignes d'achat correspondent à un objet ou à une capacité connus de l'API d'assets.
- Team0 gagne 49,8 % des matchs : la carte ne favorise aucun côté.

## Limites connues

- L'économie peut dater de 5 minutes, et elle est inconnue avant 3 minutes. La valeur des objets possédés, à jour à la seconde, et les variables « depuis le dernier instantané » compensent en partie.
- L'instant de récupération du bonus du Mid-Boss est estimé : mort du boss + chute des cristaux + 1 s.
- `team_claimed` ne donne qu'une équipe alors que les 3 cristaux peuvent être partagés. Dans ce cas, il désigne le plus souvent l'équipe majoritaire, mais pas toujours.
- L'Unstable Rift n'est visible qu'à travers les souls versées aux instantanés : on sait quelle équipe l'a pris, à 3 à 5 minutes près.
- La force des héros dérive d'un patch à l'autre. Plusieurs patchs, les 26, 29 et 30 novembre, séparent l'entraînement du test. Le modèle est donc à réentraîner régulièrement.
- **WPA** : les assistants de chaque kill sont estimés à l'échelle de l'intervalle entre deux instantanés ; les soins et boucliers qui ne mènent pas à un kill ne sont pas crédités ; l'économie est créditée à l'équipe, pas aux joueurs qui farment ; le WPA mesure une association, pas un effet causal.
- La comparaison avec les autres projets n'est pas directe : autres données, autres modes de jeu, autre période. Deadlock Power Curves annonce par exemple 72 % de précision à 15 minutes et 82 % à 30 minutes.
