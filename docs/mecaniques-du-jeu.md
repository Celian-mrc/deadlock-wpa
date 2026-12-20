# Mécaniques du jeu utiles au modèle

*Recherches des 19 et 20 décembre 2026.*

*Sources :*

- *[deadlock.wiki](https://deadlock.wiki), qui reprend les notes de patch officielles ;*
- *les fichiers du jeu suivis par [GameTracking-Deadlock](https://github.com/SteamTracking/GameTracking-Deadlock) (protobufs, VData, convars, localisation), au commit `f01138f` du 12/12/2026 ;*
- *le code de [deadlock-api](https://github.com/deadlock-api/deadlock-api), au commit `ac4ed35` du 16/12/2026.*

*Les constantes changent souvent : chaque point indique sa date d'entrée en vigueur. Les points marqués **vérifié** ont été confrontés à nos données ; les autres viennent des sources.*

## Pris en compte dans la table d'états

### Last Stand : réapparition anticipée des défenseurs

Quand le Titan (Patron, phase 1) d'une équipe tombe, ses joueurs déjà morts voient leur temps restant raccourci [[Respawn](https://deadlock.wiki/Respawn)] :

- s'il reste 30 s ou plus, il est réduit de 20 s ;
- s'il reste entre 10 et 30 s, il passe à 10 s.

**Vérifié** (137 759 matchs). 26 140 morts sont suivies d'une nouvelle mort avant la fin du temps affiché. Toutes concernent des joueurs morts au moment où leur propre Titan est tombé. Après recalcul avec cette règle, aucun joueur ne remeurt avant son heure de réapparition. `build_tables.py` applique la règle à l'instant de la chute du Titan.

### Mid-Boss et Rejuvenator

[[Rejuvenator](https://deadlock.wiki/Rejuvenator), [historique](https://deadlock.wiki/Rejuvenator/Update_history)]

- **La mort du boss.** L'équipe qui l'a tué reçoit 1 500 + 25 souls par minute de jeu, et chacun de ses joueurs 2 buffs permanents. → variable `midboss_kills`, à l'instant de la mort.
  - Ces buffs apparaissent dans `power_up_buffs`, horodatés à la mort du boss, ce qui confirme l'équipe qui a tué.
- **Les 3 cristaux** tombent puis se cassent au sol, d'une attaque lourde. Chacun rapporte 500 + 9 souls par minute et un crédit à l'équipe qui le frappe, quelle qu'elle soit.

  | Depuis le | Temps de chute des cristaux |
  |---|---|
  | 6 mars 2026 | 6 s |
  | 30 octobre 2026 | 7,5 s |
  | 30 novembre 2026 | 6,5 s |

  → variable `midboss` (bonus récupéré), à un instant **estimé** : mort du boss + chute + 1 s.
- **Un crédit** fait ressusciter sur place, au bout de 3 s, un porteur qui meurt. Chaque joueur n'en a qu'un, et les crédits expirent après 3 minutes. → variable `rejuv_active`, active pendant 180 s après la récupération.

**Vérifié : les morts annulées par un crédit n'apparaissent presque pas dans les données.** Dans les 3 minutes qui suivent la récupération :

- l'équipe porteuse meurt 0,63 fois par minute, contre 1,51 pour l'autre ;
- les morts de 3 s ou moins représentent 1,4 % de ses morts, contre 0,008 % ailleurs.

#### À qui reviennent les cristaux ?

- **`team_claimed` vient tel quel de Valve.** deadlock-api recopie la valeur fournie par le jeu, sans la calculer (`clickhouse_match_metadata.rs`). Le format des données ne contient ni compteur de cristaux ni commentaire, et **aucune source ne dit ce que vaut ce champ quand les cristaux sont partagés**.
- **Les souls des cristaux passent par la source « Neutrals »**, donc par `stats.gold_neutral_creep`, et non par `gold_boss`. Même chose pour la prime de la mort du boss. Elles sont réparties à parts égales sur toute l'équipe depuis le 26 novembre 2026 ; avant, elles allaient au seul joueur qui cassait le cristal. Le wiki annonce 1 500 + 9 par minute par cristal, mais les fichiers du jeu (`generic_data.vdata`) et nos données donnent 500 + 9.
- **Vérifié, avec du bruit.** On peut reconstituer le nombre de cristaux par équipe à partir de la part de souls commune aux 6 joueurs. Mais le farm de neutres et le bonus de l'équipe en retard s'y ajoutent : la somme des deux équipes ne retombe sur 3 que dans 59 % des cas. Sur les cas propres (2 177 parties du 17/12/2026) :

  | Cristaux : équipe du kill – autre équipe | Cas | `team_claimed` = équipe du kill |
  |---|---:|---:|
  | 3 – 0 | 1 750 | 100 % |
  | 2 – 1 | 361 | 53 % |
  | 1 – 2 | 122 | 21 % |
  | 0 – 3 | 30 | 0 % |

  `team_claimed` penche vers l'équipe qui a le plus de cristaux, sans que ce soit une règle. Il désigne peut-être l'équipe du premier ou du dernier cristal cassé, mais seules les démos permettraient de le savoir.
- **Choix retenu.** On garde `team_claimed`. Les partages concernent environ 20 % des Mid-Boss, et une reconstitution qui n'est juste qu'une fois sur deux n'est pas meilleure. De plus, elle ne serait connue qu'à l'instantané suivant, alors que les crédits expirent en 3 minutes.

### Temps de mort

Le temps de mort suit un calendrier par paliers, plafonné à 90 s [[Respawn](https://deadlock.wiki/Respawn)] :

| Minute de jeu | 5 | 20 | 30 | 40 |
|---|---|---|---|---|
| Temps de mort | 8 s | 38 s | 70 s | 85 s |

Il s'allonge de 10 s pour une mort causée par un PNJ, et de 6 à 22 s pour un joueur plus riche que la moyenne de l'équipe qui le tue.

La durée réelle de chaque mort figure dans les données. La variable `respawn_wait_s` additionne le temps restant de tous les morts d'une équipe : 6 joueurs morts pour 8 s ne pèsent pas autant que 6 joueurs morts pour 90 s.

### Structures

[[Walker](https://deadlock.wiki/Walker), [Shrine](https://deadlock.wiki/Shrine), [Base Guardian](https://deadlock.wiki/Base_Guardian), [Patron](https://deadlock.wiki/Patron)]

Le jeu compte 3 voies depuis février 2025 : York, Broadway et Greenwich. C'est pour ça que les numéros de voie dans les données sont 1, 3 et 4.

| Nom dans les données | Nom en jeu | Effet de sa destruction |
|---|---|---|
| `Tier1` | Guardian | — |
| `Tier2` | Walker | Un emplacement d'objet de plus pour l'équipe qui le détruit |
| `BarrackBoss` | Base Guardians | Une paire détruite rend les Shrines vulnérables |
| `TitanShieldGenerator` | Shrines | Super Troopers : +60 % de dégâts, +40 % de PV |
| `Titan` | Patron, phase 1 | Déclenche le Last Stand |
| `Core` | Patron affaibli, phase 2 | Sa destruction donne la victoire. Il est donc exclu des variables |

### Objets

Les prix et les paliers viennent de l'API d'assets de deadlock-api (`/v1/assets/items`, voir `scripts/fetch_reference.py`). Il y a quatre paliers, à 800, 1 600, 3 200 et 6 400 souls.

**Vérifié.** Toutes les lignes d'achat sont reconnues : 53,5 % d'objets du magasin et 46,5 % d'améliorations de capacités. 37 % des objets sont revendus en cours de partie. La variable `item_value` additionne la valeur des objets possédés à chaque seconde, ce qui en fait une mesure de l'économie qui, contrairement au net worth, ne date jamais.

## Assistances : qui est crédité d'un kill ?

**Proximité ou dégâts.** D'après le wiki [[Souls](https://deadlock.wiki/Souls)], un joueur compte comme assistant d'un kill de héros dans deux cas :

- il a infligé des dégâts à la victime dans les 10 secondes avant sa mort ;
- **il se trouvait à proximité de la victime quand elle est morte**, même sans rien avoir fait. Le rayon n'est pas donné.

Les assistants partagent la prime du kill avec le tueur, qui reçoit 120 % de plus que chacun d'eux. Un joueur mort peut aussi être crédité, s'il a touché la victime juste avant de mourir.

**Effets sans dégâts.** Les fichiers du jeu ajoutent un troisième cas. Chaque effet (`CCitadelModifierVData`) a une rubrique « Kill & Assist Credit » :

- `m_bCasterCountsAsAssister`, activé par défaut : celui qui a lancé l'effet compte comme assistant ;
- `m_flLingeringAssistWindow` : quand l'effet expire, une marque invisible reste encore un moment sur la cible. Le jeu précise que c'est « pour donner le crédit d'assistance aux effets qui ne font aucun dégât (ex. le Lasso d'Astro) ».

Ni le wiki ni les fichiers du jeu ne disent si soigner le tueur ou lui donner un bouclier rapporte une assistance.

**Vérifié, à l'instantané près.**

- **1,9 coéquipier sur 5** est crédité d'une assistance par kill, en moyenne sur les 362 098 parties classées du 7 au 16 décembre.
- **Les assistances vont presque toujours à des joueurs qui se battent.** Le test porte sur 3 893 parties classées du 10/12/2026 et sur 254 121 intervalles entre deux instantanés où un joueur gagne au moins une assistance.
  - Dans 99,8 % de ces intervalles, le joueur a aussi infligé des dégâts à des héros (2 149 en médiane pour une seule assistance).
  - Les assistances gagnées sans dégâts, sans soins et sans boucliers sur tout l'intervalle ne font que 0,1 % du total.
  - Presque toutes suivent des dégâts dans l'intervalle précédent : le joueur a touché la victime juste avant l'instantané, et le kill est tombé juste après.
- **Ce test ne tranche pas kill par kill.** Un joueur présent dans un combat tire presque toujours sur quelqu'un, mais pas forcément sur la victime. Les vrais assistants de chaque kill figurent dans le journal de combat des démos (`assist_players` dans `CMsgCitadelCombatLogEntry`), pas dans le data lake.

**Vérifié sur des démos, kill par kill** (20/12/2026, 3 parties, 595 assistances ; détail dans [etude-partage-kills.md](etude-partage-kills.md)) :

- **23 % des assistances vont à des joueurs qui n'ont pas touché la victime** dans ses 10 dernières secondes.
- **La règle de proximité se lit dans les positions.** Au moment du kill, les assistants qui n'ont fait aucun dégât sont tous à moins d'environ 2 300 unités de la victime ; les coéquipiers vivants non crédités sont presque tous plus loin, à une ou deux exceptions près par partie. Les exceptions viennent sans doute des effets sans dégâts (marque persistante).

**Conséquence pour le WPA.** Une assistance signale surtout la présence dans le combat. Un joueur proche, ou qui a ralenti la victime une seconde, la reçoit au même titre que celui qui a fait l'essentiel des dégâts. Elle dit donc moins de la contribution d'un joueur qu'un kill. C'est cohérent avec l'[étude sur les joueurs](etude-joueurs.md) : le WPA « tueur seul » mesure mieux le niveau que le partage à égalité.

## Unstable Rift (« Koth »)

**« Koth » est le nom interne du Rift.** Dans les fichiers du jeu, `Citadel_HUD_KothCompleted` s'affiche « Rift Secured! » et `modifier_koth_trooper_buff` utilise les effets `unstable_rift_trooper`. Le patch du 30/06/2026 a renommé `UrnCapture` en `KothCapture`.

**Mécanique actuelle** (fichiers du jeu au 12/12/2026, [wiki](https://deadlock.wiki/Unstable_Rift)) :

- **Apparition** : un premier Rift vers 12 min, puis un toutes les 7 min environ, sur les ponts des deux voies latérales.
- **Capture** : 12 s dans un rayon de 20 m. L'équipe en retard capture en 6 s, l'équipe en avance en 18 s. Un point contesté se bloque à 99 % ; au bout de 60 s de contestation, c'est un match nul et 13 orbes tombent.
- **Rift Troopers** : leurs PV et dégâts montent à 100, 120, 140 puis 160 % selon le numéro du Rift.

**Ce que contiennent les données post-match** :

- L'événement de capture (`KothCapture`) n'existe que dans un message envoyé par le serveur de jeu au coordinateur de Valve, jamais recopié dans les métadonnées publiques. Aucun objectif, aucune source de souls dédiée n'enregistre le Rift.
- **Ses souls arrivent dans `gold_treasure`, à parts égales entre les 6 joueurs** : 1 260 + 222 × max(1, minute − 12) pour l'équipe (convars `citadel_koth_reward_base` et `reward_time_multiplier`). Le bonus de l'équipe en retard s'y ajoute ; il correspond à la stat personnalisée `Comeback Gold Koth`.
- L'Urne paie dans la même source, mais à **un seul joueur** : 250 + 70 souls par minute, montant fixé à son apparition.

**Vérifié** (2 177 parties du 17/12/2026) :

- les montants de `gold_treasure` les plus fréquents par équipe sont 950 (l'Urne de la 10e minute), 1 482 (un Rift avant 13 min) et 2 432 (les deux) ;
- `Comeback Gold Koth` n'apparaît qu'à partir de l'intervalle 9-12 min, pour les 6 joueurs d'une même équipe, toujours avec des souls de trésor, et l'équipe était en retard dans 87 % des cas ;
- en repérant les parts égales entre les 6 joueurs, on compte 3 à 5 Rifts par match. La minute de capture déduite du montant n'est exacte que dans 65 % des cas, le bonus de l'équipe en retard brouillant le calcul.

**Choix retenu.** Le Rift ne peut être daté qu'à l'instantané près, soit 3 à 5 minutes. Ses souls sont déjà dans le net worth. Il n'entre donc pas dans la table d'états, mais servira au WPA pour séparer, dans les sauts de souls, le farm des objectifs neutres (Urne et Rift).

## Pas encore pris en compte

- **Sauvetages.** Quantum Entanglement (Dynamo, `citadel_ability_void_sphere`) téléporte Dynamo jusqu'à 10 m et, en lancement alternatif, les alliés à moins de 13 m. Les joueurs téléportés reçoivent `modifier_void_sphere`, étiqueté `MODIFIER_STATE_INVULNERABLE` : invulnérables et inciblables pendant 1,4 s. Le wiki ne parle que d'« inciblable ». Un allié soustrait à une mort probable ne produit aucun événement ; [etude-sauvetages.md](etude-sauvetages.md) estime cet apport à partir des démos.
- **Mécaniques de rattrapage.** L'équipe en retard gagne jusqu'à +28,5 % de souls, et la prime de kill monte jusqu'à +92 % sur un joueur riche [[Souls](https://deadlock.wiki/Souls)]. Un retard en souls pèse donc moins qu'il n'y paraît. C'est probablement pour ça que le modèle s'appuie davantage sur l'écart relatif (`net_worth_share`) que sur l'écart brut.
- **Souls non sécurisées.** Elles viennent des Haunts et des caisses et peuvent être perdues à la mort. Le net worth instantané en est surestimé.
- **Patchs.** Les constantes du Mid-Boss, des primes, du rattrapage et du temps de mort ont changé les 26, 29 et 30 novembre 2026. Le jeu d'entraînement (avant le 26 novembre) et le jeu de test (décembre) tombent de part et d'autre de ces patchs.

## Ce qui ne peut venir que des démos

- L'instant, l'ordre et l'auteur de chaque cristal cassé, et donc le sens exact de `team_claimed`.
- Les crédits Rejuvenator détenus et consommés à chaque instant.
- Les assistants de chaque kill, et ce qui leur vaut l'assistance (dégâts, effet ou simple proximité).
- Pour le Rift : l'instant d'apparition, la voie, la progression de la capture, les contestations et les Rift Troopers.
