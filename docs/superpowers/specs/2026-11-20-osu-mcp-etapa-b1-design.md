# osu-mcp — Etapa B1: patrones, comparar plays e historial por mapa

Fecha: 2026-11-20. Estado: aprobado en conversación.

## Objetivo

Responder con una tool lo que hoy se hace con scripts: qué tipo de patrón le cuesta al jugador en un mapa,
qué notas falla siempre entre varios plays, y la cronología completa de sus plays en un mapa (API + lazer).

Motivación concreta: en Happppy song la rampa de velocidad bajó misses pero no el UR de streams
(~300–400 a cualquier velocidad), así que hace falta saber qué patrón falla; en Angels Crying hay 8 notas
que fallaba en todos los plays.

## Componentes

### `analysis.judge(replay_path, beatmap_path) -> Judged`

Extrae de `analyze` la preparación y simulación (parse, reglas, reflect, finalize, stacking, corte por fail,
`simulate`). `Judged` (dataclass): `replay`, `bm`, `rules`, `frames`, `presses`, `hit`, `windows`.
`analyze` pasa a ser `judge` + métricas, sin cambiar su salida.

### `patterns.py`

- `load_map(path)`: parse + finalize + stacking (para analizar un mapa sin replay).
- `note_features(bm)`: por objeto juzgable (no spinners): `top` (índice en `bm.objects`), `t`, `kind`,
  `gap` (ms desde la nota anterior), `beat`, `dist` (px desde el final de la anterior), `turn` (grados entre
  el movimiento anterior y el actual; 0 = recto, 180 = vuelta atrás; `None` si algún tramo mide ≤ 5 px).
- `classify(feats)`: grupos de notas consecutivas con `gap ≤ beat/4 + 5` (≥ 2 notas). Dentro de un grupo:
  slider → `slider_chain`; grupo de 2–4 → `burst`; primeras 3 notas de un grupo ≥ 5 cuya primera nota llega
  con un salto (`dist ≥ 150` y `gap ≥ beat/2 − 5`) → `jump_to_stream`; `turn > 120` → `zigzag_stream`;
  resto → `stream`. Fuera de grupos: `dist < 3` → `stack`; `dist ≥ 150` y `gap ≤ 1,05·beat` → `jump`;
  resto (y la primera nota) → `other`.
- `sections(feats, pats)`: bloques de 15 s: `start_s`, `notes`, `quarter_pct` (notas en grupos),
  `spacing_px` y `speed_px_s` (medianas), `jumps_pct`, `sharp_turns_pct`, `main` (patrón más común).
- `by_pattern(feats, pats, hit)`: por patrón: `notes`, `misses`, `miss_pct`, `non300_pct`, `ur`; ordenado por
  `miss_pct` descendente.
- `pattern_report(bm, hit=None, detail)`: `overview` (notas, % sliders, BPM, duración, conteo por patrón),
  `legend`, `sections`, y con `hit`: `by_pattern`; con `detail="full"`: lista de misses con su patrón.

### `compare.py`

`compare_plays(items)` con `items = [(etiqueta, replay_path, beatmap_path), ...]` (≥ 2):
- `plays`: etiqueta, fecha, mods (con velocidad), `rate`, precisión, misses, `ur`, `ur_real` (= ur / rate),
  `ur_streams`, `ur_non_streams`, `mean_error_ms`, UR por cuartos.
- `recurring_misses`: notas (por tiempo del mapa) falladas en ≥ max(2, ⌈n/2⌉) plays, ordenadas por cuántos
  plays y luego por tiempo, con `missed_in` ("3/3") y `pattern`; máximo 25.
- `same_notes`: si todos los mapas tienen los mismos tiempos de nota; si no, aviso en `warnings`.

### `history.py`

`map_history(query, client, index, limit)`: `query` = beatmap id, md5 o texto del título.
- Texto ambiguo (varias dificultades) → `{"candidates": [...]}` para elegir.
- Une scores de la API (`/beatmaps/{id}/scores/users/{uid}/all`) y replays locales del índice de lazer
  (por md5 del mapa); un replay local cuyo `online_id` coincide con un score de la API se fusiona.
- Filas: `played_at`, `mods` (con velocidad), `accuracy`, `misses`, `rank`, `pp`, `source`
  (`api`/`lazer`/`api+lazer`), `refs` (`score:<id>` si tiene replay, `lazer:<id>`), ordenadas de nueva a vieja.

### Cambios menores

- `osr.mods_label(mods)`: `"DC(0.85)HD"` desde la lista de mods de lazer; `LazerIndex.replays` lo usa y agrega
  `online_id`; `replays(md5s=[...])` filtra por mapas.
- `LazerIndex.find_maps(text=None, beatmap_id=None, md5=None)`.
- Referencias de replay en el servidor: ruta, `lazer:<id>` o `score:<id>` (baja el replay de la API).

## Tools nuevas

- `osu_map_patterns(beatmap=None, replay=None, detail="summary")`.
- `osu_compare_plays(replays: list[str])`.
- `osu_map_history(beatmap: str, limit=30)`.

## Tests

- Mapa sintético con patrones conocidos → clasificación exacta, secciones y `by_pattern`.
- `compare_plays` con los 3 plays reales de Angels Crying (exports del 10-nov y 20-nov 15:02, replay del
  almacén `f90a1994…`): `recurring_misses` en 3/3 = {87,12; 96,78; 153,32; 195,65; 195,75; 206,5; 213,01;
  219,52} s (se salta si faltan archivos).
- `map_history` con cliente y almacén falsos: fusión por `online_id`.
- `score:` en el servidor con cliente falso.
