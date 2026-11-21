# osu-mcp

Server MCP para que Claude revise tu perfil, tus scores y tus replays de osu!standard.

## Herramientas

| Tool | Qué hace | Necesita login |
|---|---|---|
| `osu_get_user` | Estadísticas de un jugador (sin nombre: las tuyas) | Solo para las tuyas sin nombre |
| `osu_get_scores` | Scores `recent`, `best` o `firsts` | No (con nombre) |
| `osu_download_replay` | Baja el `.osr` de un score | Sí |
| `osu_get_beatmap_file` | Baja el `.osu` por id o md5 (por md5 también busca en lazer) | md5 en la API sí |
| `osu_analyze_replay` | Analiza un `.osr` (también exports de lazer) o un id `lazer:` | No, si el mapa está en caché o en lazer |
| `osu_analyze_score` | Baja replay + mapa y analiza | Sí |
| `osu_local_replays` | Lista replays guardados en tu lazer (graveyard/loved incluidos) | No |
| `osu_replay_info` | Datos básicos de un `.osr` o id `lazer:` | No |
| `osu_map_patterns` | Patrones del mapa por tramos; con un replay, misses y 100s por tipo de patrón | No |
| `osu_compare_plays` | Compara 2+ plays del mismo mapa y lista las notas que fallas en la mayoría | Según el replay |
| `osu_map_history` | Todos tus plays en un mapa: API + replays locales de lazer | Para la parte de la API |
| `osu_session_report` | Resumen de tu sesión: plays, mapas nuevos y repetidos, cambio contra tu mejor anterior, patrones débiles | No (usa lazer) |
| `osu_render_map` | Dibuja tramos del mapa con tus misses (SVG, y PNG con Pillow) | Según el replay |
| `osu_find_practice` | Busca mapas rankeados para practicar un patrón, con la velocidad sugerida | Sí |

Los replays se pueden pasar como ruta a un `.osr`, `lazer:<hash>` (de `osu_local_replays`) o `score:<id>`
(se baja de la API).

### Patrones

`osu_map_patterns` clasifica cada nota: `stream`, `zigzag_stream` (giro de más de 120°), `jump_to_stream`
(primeras 3 notas de un stream al que se entra con un salto), `burst` (2 a 4 notas a 1/4), `slider_chain`,
`jump` (150 px o más a un beat o menos), `stack` y `other`. Con un replay devuelve, por patrón, cuántas notas
hay, cuántas fallaste y el UR, ordenado de peor a mejor.

El análisis da: UR total, en streams y por cuartos del mapa, error promedio, intervalo de tap contra el que pide cada stream (en bloques de 3 s, para ver dónde te quedas sin aguante), distancia del cursor a cada nota, temblor del cursor y alternancia de teclas.

### Simulación del juicio

Los replays de lazer traen dentro mods, ajustes de mods y estadísticas reales. El análisis los lee y elige las reglas:

- **Lazer** (por defecto): puedes tocar la siguiente nota apenas pasa el tiempo de la anterior y las anteriores sin juzgar cuentan miss. Un tap hasta 400 ms antes de tiempo cuenta miss.
- **Classic** con "classic note lock": note lock completa como en stable. También detecta cabezas de slider sin precisión, vida clásica y el resto de opciones de Classic, cada una por separado.
- **Stable**: si el replay no es de lazer.

Además aplica stacking, HR, EZ, Mirror, Difficulty Adjust y velocidad personalizada de DT/HT/NC/DC. Los mods que mueven notas o cambian el input (Random, Relax, Magnetised, Barrel Roll, etc.) generan un aviso en `warnings`.

`validation` compara la simulación con el resultado real. Con tres replays de lazer de prueba coincidió exacto en 300/100/50/miss.

### Temblor

`tremor_px` es la amplitud del cursor en la banda de 6 a 12 Hz (temblor fisiológico), medida solo cuando el cursor va lento y fuera de streams. Sirve para comparar cuartos del mapa o partidas entre sí, no como valor absoluto.

### Resumen o detalle

El análisis devuelve un resumen por defecto (UR, validación, cuartos, los 3 peores streams y los misses
agrupados por tramo). Con `detail="full"` (o `osu-mcp analyze ... --full`) devuelve cada stream con sus
bloques de 3 s y la lista de misses.

### Dibujos con tu skin

`osu_render_map` dibuja con los sprites de tu skin (`hitcircle` teñido con el color de combo, `hitcircleoverlay`,
dígitos con su `HitCircleOverlap`, colores de combo y borde del slider de `skin.ini`). Acepta `.osk` y carpetas:

```bash
osu-mcp skin yugen          # guarda la skin por defecto (busca en <lazer>/exports y en OSU_SKINS_DIR)
osu-mcp skin ~/Skins/MiSkin # o una ruta
osu-mcp skin                # muestra la actual
```

También se puede pasar `skin=` en cada llamada o definir `OSU_SKIN`. Sin skin se usa un dibujo básico. Cada nota
muestra su error de timing (azul = temprano, naranja = tarde; en tramos de más de 8 notas solo las que no fueron
300), los misses llevan una X y entre notas aparece el tiempo en ms. Es una aproximación a lo que muestra el
juego: no replica sombras, animaciones ni el tamaño exacto de los números (se usa el 80 % del círculo).
La skin activa de lazer no se puede leer de su base de datos, por eso se elige a mano.

### Dibujos y práctica

`osu_render_map` escribe SVG (se abre en el navegador) en `~/.local/share/osu-mcp/renders/`. Para generar también
PNG instala el extra: `uv tool install 'osu-mcp[render]'` (agrega Pillow).

`osu_find_practice` busca en la API, baja los `.osu` candidatos y mide sus patrones; la primera vez puede tardar,
por eso cada llamada se limita a ~40 s y devuelve resultados parciales (llámala otra vez para seguir; las
mediciones quedan en caché). Con `comfort_bpm` sugiere la velocidad HT/DC para practicar sin pasarte de ese BPM.
Los plays con RX, AP, AT o CN no se usan en las comparaciones de `osu_session_report`.

## Replays locales de lazer

Los replays de mapas graveyard o loved no se suben al servidor, pero lazer los guarda en su almacén
(`~/.local/share/osu/files`, cada archivo nombrado por su SHA-256). osu-mcp lo indexa en
`~/.local/share/osu-mcp/lazer.sqlite` sin modificar nada de lazer:

```bash
osu-mcp index      # la primera vez tarda unos minutos; después solo procesa lo nuevo
```

Luego `osu_local_replays` lista tus replays (por defecto las últimas 24 h) con ids `lazer:<hash>` que
`osu_analyze_replay` acepta. El índice también sirve para encontrar el `.osu` de versiones viejas de un
mapa que la API ya no conoce. Si lazer está en otra carpeta, define `OSU_LAZER_DIR`.

La API limita las peticiones: si responde 429, osu-mcp espera y reintenta (hasta ~1 minuto).

## Instalación

```bash
pipx install ./osu-mcp      # o: uv tool install ./osu-mcp
```

## Credenciales

1. Ve a https://osu.ppy.sh/home/account/edit, sección OAuth, y crea un cliente nuevo.
2. Callback URL: `http://localhost:7270/callback`
3. Corre:

```bash
osu-mcp setup   # pide Client ID y Secret, los guarda en ~/.config/osu-mcp/config.json (permisos 600)
osu-mcp login   # abre el navegador, autorizas, y guarda el token en ~/.config/osu-mcp/tokens.json
```

El token se renueva solo. Si deja de funcionar, corre `osu-mcp login` otra vez.

## Conectarlo

Claude Code:

```bash
claude mcp add osu -- osu-mcp serve
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "osu": { "command": "osu-mcp", "args": ["serve"] }
  }
}
```

Si el cliente no encuentra el comando, usa la ruta completa (`which osu-mcp`).

## Uso desde terminal

```bash
osu-mcp analyze ~/Descargas/solo-replay-osu_3010441_7918862613.osr
osu-mcp analyze replay.osr mapa.osu
osu-mcp analyze lazer:f90a1994e769 --full
```

## Desarrollo

```bash
uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/pytest -q
```

`tests/test_regression.py` usa replays reales de `~/.local/share` y se salta si no existen.

Los replays y mapas bajados quedan en `~/.local/share/osu-mcp/`.
