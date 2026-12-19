# Sélection des colonnes de `match_player`

*Établie le 18 décembre 2026 sur le data lake deadlock-api (manifest version 2381).*

## Résumé

*Mise à jour du 19 décembre 2026 : le rang individuel avant le match (`player_rank_initial_display_rank`) est passé de « phase 2 » à « garder » pour enrichir le modèle.*

La table `match_player` compte 164 colonnes. **44 sont retenues pour le MVP. Elles ne représentent que 15,5 % du volume.** Avec les 8 colonnes de contrôle, une lecture limitée à ces colonnes passe d'environ 209 Go à environ 33 Go pour la fenêtre Ranked Beta Season 2, qui court depuis le 5 novembre 2026.

| Décision | Colonnes | Part du volume | Signification |
|---|---:|---:|---|
| `garder` | 44 | 15,5 % | Entre dans le pipeline du MVP |
| `controle` | 8 | 0,3 % | Fuite de données : jamais utilisée comme variable, mais lue pour vérifier la cohérence |
| `phase2` | 46 | 68,4 % | Légitime, à tester plus tard (dont une seule colonne qui pèse 33 %) |
| `exclure` | 66 | 15,9 % | Vide, constante, opaque, redondante, fuite inutile ou sans rapport avec la partie |

- Décision et justification colonne par colonne : [`config/column_selection.csv`](../config/column_selection.csv)
- Poids mesuré de chaque colonne : [`docs/column_sizes.csv`](column_sizes.csv), qu'on peut régénérer avec [`scripts/column_sizes.py`](../scripts/column_sizes.py)

## Critères

Chaque colonne passe par ces questions, dans l'ordre. Elle est écartée dès que la réponse est non.

1. **L'information était-elle connue à l'instant t ?** Sinon, c'est une fuite de données. Ces colonnes sont souvent les plus prédictives, justement parce qu'elles contiennent la réponse : kills finaux, durée du match, MVP. Elles sont interdites comme variables.
2. **A-t-elle un rôle dans le pipeline ?** Les rôles possibles sont : clé, label, filtre, état à t, événement horodaté, attribution à un joueur, contrôle.
3. **Peut-elle plausiblement changer l'issue du match ?** Un cosmétique, non. La puissance d'arme, oui.
4. **N'est-elle pas redondante ?**
5. **Est-elle fiable ?** Taux de valeurs vides, constance, sens compréhensible.
6. **Que coûte-t-elle ?** Le format Parquet est stocké par colonne : chaque colonne lue se paie.

Parmi les colonnes qui passent les deux premiers critères, l'expérience tranche ensuite. On retire une variable, et on regarde si le log loss se dégrade sur un jeu de test postérieur. C'est le sens de la catégorie `phase2`.

## Méthode

- **Poids.** Lecture des métadonnées de 8 fichiers `base` répartis entre le 5 novembre et le 17 décembre 2026, soit 1,9 million de lignes joueur et 2,94 Go compressés, tous modes de jeu confondus. Les données elles-mêmes ne sont pas téléchargées.
- **Contenu.** 2 177 parties Ranked, soit 26 114 lignes, tirées du fichier le plus récent (parties jouées jusqu'au 17 décembre 2026).
- **Limite.** Les constats « toujours vide » ou « constante » ne valent que pour cet échantillon. Il faut les revérifier sur plusieurs fichiers avant l'ingestion complète. Ces vérifications ont été faites par requêtes ponctuelles et ne sont pas encore scriptées.

## Ce que les données ont révélé

1. **`custom_user_stats_deltas` pèse 33 % du volume à elle seule.** C'est une série temporelle légitime : environ 55 clés par joueur, avec une valeur par instantané. Elle contient surtout de la précision et des distances de tir. Quelques clés méritent un test : `Comeback Gold`, `Unspent Gold Minutes`, `PowerUp Gold`. Une colonne de type Map se lit en entier, donc ce test se fera sur un échantillon.
2. **Pour les morts, la source fiable est `death_details`.** `stats.deaths` dépasse le total final dans 28 % des lignes, et `stats.kills` dans 32 %, alors que `death_details` concorde à 100 % avec le total final. La cause est inconnue. De plus, la somme des kills d'une équipe n'égale les morts de l'équipe adverse que dans 89 % des matchs.
3. **Le lake ne contient aucun assistant par kill**, seulement le tueur (`killer_player_slot`, qui vaut 0 pour un tueur non-joueur dans 0,3 % des cas). Les assists n'existent qu'en cumul par instantané.
4. **Les sources de souls ne s'additionnent pas exactement au net worth.** La meilleure combinaison, la somme des sources moins `gold_death_loss`, laisse un écart médian d'environ 3 %. Séparer kills, objectifs et farm par soustraction reste donc une approximation.
5. **`average_badge_team0/1` valent toujours 0 en Ranked.** La bonne colonne est `average_badge`, identique pour les 12 joueurs du match.
6. **`party` est toujours vide.** On ne sait donc pas quels joueurs jouent en groupe, ce qui est une limite pour le modèle.
7. **Les colonnes de niveau match** (objectifs, Mid-Boss, rang moyen, bans, durée) sont strictement identiques sur les 12 lignes d'un même match. C'est vérifié sur les 2 177 matchs. On peut donc les lire une fois par match.
8. **Objectifs.** Le match compte de 19 à 21 structures. `destroyed_time_s = 0` signifie que la structure n'a jamais été détruite. `objectives.team` désigne l'équipe **propriétaire**, pas l'équipe qui a détruit. `first_damage_time_s` est un horodatage, donc une variable légitime.
9. **Objets.** La liste semble contenir aussi les améliorations de capacités : un même `item_id` revient avec des `upgrade_id` différents. C'est à confirmer avec l'API d'assets.

## Décisions par famille

| Famille | Décision | Pourquoi |
|---|---|---|
| Clés, label, filtres (`match_id`, `team`, `winning_team`, `match_mode`…) | garder | Structure du jeu de données |
| `death_details` : moment, tueur, durée | garder | Timeline des morts, source de vérité |
| `death_details` : positions, durée du combat | phase 2 | Utiles pour l'attribution, mais 7 % du volume |
| `objectives` : moment, type, équipe ; `mid_boss.*` | garder | Événements d'objectifs |
| `objectives` : dégâts cumulés | exclure | Totaux de fin de match |
| `items` : moment d'achat, objet, revente | garder | Savoir ce que possède chaque joueur à t |
| `stats` : économie, niveau, assists, souls des kills et des objectifs, dégâts aux objectifs | garder | État de la partie, et séparation kills / objectifs / farm |
| `stats` : farm détaillé, combat, soins, puissance | phase 2 | À tester par ablation |
| `stats` : précision de tir, types de kills, sources de souls marginales | exclure | Style du joueur ou redondant |
| Totaux finaux (`kills`, `deaths`, `net_worth`, `duration_s`…) | contrôle | Fuite, mais utiles pour vérifier les séries |
| Rang, XP, récompenses, cosmétiques, votes | exclure | Méta-progression ou fuite (par exemple `hero_xp_rewards.reason` vaut Win ou Loss) |

## Points ouverts

- La cause de l'écart entre `stats.deaths` / `stats.kills` et `death_details`.
- Le sens de `items.flags`, `items.upgrade_info` et `items.upgrade_id`.
- La composition exacte du net worth (l'écart de 3 %).
- Les clés de `custom_user_stats_deltas` qui apportent vraiment quelque chose.
- La revérification des colonnes « constantes » ou « vides » sur plusieurs fichiers.

## Reproduire

```bash
python scripts/column_sizes.py --since 2026-11-05 --n-files 8 --out docs/column_sizes.csv
```

Le data lake est mis à jour toutes les heures. Les tailles et le schéma évoluent : relancez le script avant de vous fier aux chiffres.
