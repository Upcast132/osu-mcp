# osu-mcp — Etapa 1: robustez y salida compacta

Fecha: 2026-11-20. Estado: aprobado en conversación, pendiente de revisión escrita.

## Objetivo

Que el MCP analice cualquier replay de osu!standard que el usuario tenga, no solo los que da la API:
exports de lazer, replays guardados en el almacén de lazer (mapas graveyard/loved cuyo replay no se sube)
y replays de versiones viejas de un mapa. Además, que el análisis no devuelva JSON enorme por defecto y
que las descargas aguanten el límite de la API (HTTP 429).

Fuera de alcance (etapas siguientes): patrones del mapa, comparar plays, historial por mapa (B1);
reporte de sesión, dibujo SVG, buscador de práctica (B2). Mirrors de mapas: no se agregan.

## Contexto verificado

- Los `.osr` exportados por lazer o guardados en su almacén tienen tiempos con decimales en los frames
  (`898.42`) y en la barra de vida. `osrparse` los rechaza (`int()`); los replays bajados de la API no,
  porque el servidor los redondea.
- Lazer guarda metadatos en `client.realm` (Realm) y los archivos en `files/<h0>/<h0h1>/<sha256>`,
  nombrados por el SHA-256 de su contenido (inmutables). En la máquina del usuario: 141 170 archivos,
  45 GB. Listar nombres tarda < 1 s; abrir cada archivo para clasificarlo es lento la primera vez.
- Una versión vieja de un mapa (md5 que la API ya no conoce, `lookup` → 404) sigue estando en `files/`.

## Módulos

### `osu_mcp/osr.py` — parser propio (reemplaza a `osrparse`)

`read_replay(path) -> ReplayFile` (dataclass):

- `mode`, `version`, `beatmap_md5`, `player`, `replay_md5`, `n300`, `n100`, `n50`, `ngeki`, `nkatu`,
  `nmiss`, `score`, `max_combo`, `perfect`, `mods` (int legacy), `life_bar` (lista de `(t: float, hp)`),
  `timestamp` (datetime UTC desde ticks .NET), `online_id`, `lazer` (dict o `None`),
  `frames` (ndarray `N×4` float: tiempo acumulado, x, y, teclas).
- Tiempos de frame y de barra de vida se leen como `float`.
- Se descartan: los frames `256|-500` entre los dos primeros y el frame de semilla `-12345` final.
- Frames ordenados por tiempo (sort estable), como hoy `analysis._frames`.
- `read_lazer_info` queda como función interna reutilizada.
- Errores: archivo truncado o modo distinto de 0 → `ValueError` con mensaje en español.

`analysis.py`, `server.py` y `__main__.py` dejan de importar `osrparse`; se quita de `pyproject.toml`.

### `osu_mcp/lazer.py` — índice del almacén de lazer (nuevo)

- Carpeta de lazer: `OSU_LAZER_DIR` o `~/.local/share/osu`. Solo lectura: nunca escribe ahí ni abre
  `client.realm`.
- Índice SQLite en `DATA_DIR/lazer.sqlite` con tablas:
  - `files(sha TEXT PK, size INT, kind TEXT)` — `kind` ∈ `osu`, `osr`, `other`.
  - `maps(md5 TEXT PK, sha TEXT, artist, title, version, creator, beatmap_id INT)`.
  - `replays(sha TEXT PK, player, beatmap_md5, played_at TEXT ISO, mode INT, mods INT,
    n300, n100, n50, nmiss, max_combo, client TEXT)`.
- `update(progress=None) -> dict` (contadores): lista `files/`, procesa solo hashes que no están en
  `files`, borra del índice los hashes que ya no existen. Clasificación por cabecera:
  - `.osu`: empieza (tras BOM opcional) con `osu file format`.
  - `.osr`: byte de modo 0–3, `int32` versión entre 20 000 000 y 40 000 000, luego `0x0b`, longitud 32
    y 32 caracteres hex.
  - Archivos > 20 MB → `other` sin abrir.
- Consultas: `map_path(md5) -> Path | None`, `replays(since, beatmap_text, player, limit) -> list`,
  `replay_path(id) -> Path` donde `id` es `lazer:<prefijo sha ≥ 12>`; prefijo ambiguo → error.
- `ensure_index()` → error claro si el índice no existe ("corre `osu-mcp index`").

### `osu_mcp/api.py` — reintentos ante 429

- En `get()` y en las descargas: si la respuesta es 429, espera `Retry-After` si viene; si no,
  5 s, 10 s, 20 s (máximo ~60 s acumulados) y reintenta. Si sigue en 429 → `OsuError` claro.
- Funciones de espera inyectables para que los tests no duerman.

### Resolución del `.osu` — `server.beatmap_for(replay)`

Orden: caché `DATA_DIR/maps/<md5>.osu` → `lazer.map_path(md5)` (si hay índice) → API (`lookup` por md5,
descarga por id, verifica md5). Lo encontrado fuera de la caché se copia a la caché por md5.
Si nada coincide: error con el md5 y la sugerencia de correr `osu-mcp index`.
Se mantiene el atajo por nombre de archivo `solo-replay-osu_<id>_<score>.osr`.

## Tools y salida

- `osu_analyze_replay(replay, beatmap_path=None, detail="summary")`: `replay` es ruta o `lazer:<id>`.
- `osu_analyze_score(score_id, detail="summary")`.
- `detail="summary"` devuelve: `beatmap`, `player`, `rules`, `warnings`, `validation`, `max_combo`,
  `ur`, `ur_converted`, `mean_error_ms`, `ur_streams`, `ur_non_streams`, `by_quarter`,
  `key_alternation_pct`, `tremor_px.outside_streams`, `streams_summary` (`count`, `notes`,
  `worst`: hasta 3 streams de ≥ 8 notas con mayor UR, cada uno con `start_s`, `notes`,
  `required_interval_ms`, `tap_interval_ms`, `ur`, `misses`) y `miss_clusters` (misses consecutivos
  separados ≤ 3 s forman un grupo: `start_s`, `end_s`, `count`; los 8 grupos con más misses,
  ordenados por tiempo). `detail="full"` devuelve lo de hoy.
- `osu_local_replays(since="24h", beatmap=None, player=None, limit=20)`: actualiza el índice
  (incremental) y lista replays: `id`, `played_at`, `map` (si el `.osu` está indexado), `mods`
  (nombres legacy), conteos, `accuracy`, `max_combo`. `since` acepta `"<n>h"`, `"<n>d"` o fecha ISO.
  `player=None` → usuario de la sesión de la API si está disponible; si no, sin filtro.
- `osu_replay_info` usa el parser nuevo (lee exports).
- Instrucciones del servidor: explican ids `lazer:`, `detail`, y que `osu_local_replays` sirve para
  replays no subidos (graveyard/loved) y versiones viejas de mapas.
- CLI: `osu-mcp index` (con progreso); `osu-mcp analyze <ruta|lazer:id> [mapa] [--full]`.

## Errores

Toda tool devuelve `{"error": "..."}` en vez de lanzar. Casos con mensaje propio: índice inexistente,
id `lazer:` desconocido o ambiguo, `.osu` no encontrado (con md5), 429 persistente, `.osr` corrupto o de
otro modo.

## Tests (`pytest`, dependencia de desarrollo)

- `tests/test_osr.py`: `.osr` sintéticos generados en el test (tiempos enteros y decimales, barra de vida
  decimal, frames basura, semilla, bloque lazer LZMA) → frames, conteos, md5, datos lazer correctos.
- `tests/test_lazer.py`: almacén falso en `tmp_path` con un `.osu`, un `.osr` y un binario →
  clasificación, `map_path`, `replays`, ids por prefijo, actualización incremental y borrado.
- `tests/test_api.py`: `httpx.MockTransport` con 429 → 200 y 429 persistente, sin dormir.
- `tests/test_analysis.py`: `detail` summary vs full; agrupación de misses.
- `tests/test_regression.py` (se salta si faltan los archivos; no se copian al repo):
  - `~/.local/share/osu-mcp/replays/7918862613.osr` → validación real = simulada = 848/95/8/10, UR 214,3.
  - Exports de Angels Crying (`~/.local/share/osu/exports`, mapa md5 `06001943…` desde lazer):
    10-nov → 790/138/10/53, UR 195,3; 20-nov 15:02 → 787/144/11/49, UR 196,5.
  - Replay del almacén `f90a1994…` (mapa md5 `a36e66da…`) → 800/120/17/54, UR 197,0.

## Entrega

Commits pequeños en `main` de este repo; luego `uv tool install --reinstall .`, `osu-mcp index` y
reinicio de Claude Code.
