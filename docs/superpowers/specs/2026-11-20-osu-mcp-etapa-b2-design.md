# osu-mcp — Etapa B2: reporte de sesión, dibujo de tramos y buscador de práctica

Fecha: 2026-11-20. Diseño aprobado en conversación (imagen: SVG siempre + PNG opcional con Pillow).
Este documento incluye el spec y el plan de tareas (TDD, un commit por tarea, desde la raíz del repo).

## Tools

- `osu_session_report(since="24h", max_plays=25)`
- `osu_render_map(replay=None, beatmap=None, at=None, window_s=1.5, cursor=False)`
- `osu_find_practice(pattern="stream", stars_min=4.0, stars_max=5.5, bpm_min=None, bpm_max=None, comfort_bpm=None, limit=8)`

## Task 1 — `render.py` (dibujo de tramos)

- `build_panels(bm, hit, centers_s, window_s, radius, frames=None, cursor=False) -> list[Panel]`.
  `hit` (de `judge`) aporta posición con stacking y resultado; sin `hit` se usa el mapa solo.
  Panel = título + primitivas (`path`, `circle`, `line`, `text`), independientes del formato.
  Cada panel muestra las notas con `|t − centro| ≤ window_s/2`: círculos numerados por orden (gradiente),
  sliders con su camino, línea punteada entre notas; borde rojo = miss, ámbar = 100/50; con `cursor=True`
  la trayectoria del cursor en ese intervalo (necesita replay). Campo 512×384 con margen de 30 px.
- `to_svg(panels, columns=4) -> str` (sin dependencias) y `to_png(panels, path, columns=4) -> bool`
  (Pillow; devuelve False si no está instalado).
- `panel_summary(panel_data)`: `center_s`, `notes`, `results` (conteo 300/100/50/miss), `gaps_ms`, `patterns`
  (de `patterns.classify` sobre todo el mapa).
- Tool: sin `at` y con replay, centra en el inicio de los 6 mayores `miss_clusters`; sin replay `at` es
  obligatorio. Máximo 12 paneles. Guarda `DATA_DIR/renders/<hash>.svg` (y `.png`) y devuelve rutas + resúmenes.
- Pillow como extra opcional: `pip install 'osu-mcp[render]'`.

## Task 2 — `session.py` (reporte de sesión)

`session_report(index, analyze_play, since, player=None, max_plays=25)`:
- Fuente: replays locales del índice desde `since` (fails incluidos).
- `totals`: `plays`, `passes` (rank ≠ F), `fails`, `maps`, `new_maps` (sin replays anteriores), `repeated_maps`,
  `first`, `last`.
- `maps`: por mapa repetido (máx. 10, más plays primero): `map`, `plays_today`, `best_today`, `previous_best`
  (mejor precisión de un pase anterior, de cualquier versión del mapa con el mismo beatmap id), `delta`
  (`accuracy`, `misses`, `ur_real` y `mean_error_ms` si ambos se analizaron) y `verdict`
  (`mejor` / `igual` / `peor` según misses, tolerancia ±2).
- `timing`: mediana de `mean_error_ms` de los plays analizados hoy y de los anteriores.
- `weak_patterns`: misses y notas por patrón sumados sobre los mejores plays de hoy analizados; top 3 con ≥ 20
  notas por % de misses.
- `analyzed`, `skipped` (tope `max_plays`), `errors`.
- `analyze_play(row) -> {ur_real, mean_error_ms, by_pattern}` se inyecta (tests sin replays reales); el real
  usa `judge` + `analyze_judged` + `patterns.by_pattern`.

## Task 3 — `practice.py` (buscador de práctica)

`find_practice(client, pattern, stars, bpm, comfort_bpm, limit, exclude_checksums, exclude_ids, cache, sleep)`:
- Busca en `/beatmapsets/search` (rankeados, por popularidad; consultas por patrón: stream → "stream",
  "streams"; zigzag_stream → "zigzag"; jump_to_stream → "jump stream"; jump → "jump"; slider_chain →
  "slider"; burst → "burst"), hasta 3 páginas por consulta; filtra localmente por modo osu, estrellas y BPM,
  y quita lo ya jugado.
- Mide cada candidato (hasta 80) bajando su `.osu` y usando `patterns`: `share_pct` del patrón objetivo,
  `notes`, `longest_run` (más largas consecutivas del patrón) y `bpm`. Caché SQLite `DATA_DIR/practice.sqlite`
  (clave: beatmap id + checksum de la API; si cambia el checksum se vuelve a medir).
- Orden: `share_pct` desc (desempate por `longest_run`). Cada resultado: `beatmap_id`, `map`, `stars`, `bpm`,
  `length_s`, `share_pct`, `notes`, `longest_run`, `url`, y con `comfort_bpm` un `suggested_rate`
  (= comfort_bpm / bpm, en pasos de 0,05, entre 0,5 y 1,0, o null si ya está dentro).
- Pausa entre descargas; los 429 los maneja `api.py`.

## Task 4 — Servidor, README y pruebas reales

- Las 3 tools en `server.py` (exclusiones del buscador: checksums de tus replays locales + ids de tus mejores
  scores de la API), tabla del README, extra `render` y `Pillow` en dev.
- Pruebas reales: reporte de hoy, dibujo de Angels Crying en los 8 tramos conocidos, buscador de
  `zigzag_stream` y `slider_chain`.
