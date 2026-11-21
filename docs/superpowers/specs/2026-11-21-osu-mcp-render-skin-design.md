# osu-mcp — Dibujos con la skin del jugador y más legibles

Fecha: 2026-11-21. Diseño aprobado en conversación; skin por defecto: Yugen+owoTuna Chispa.
Spec y plan de tareas en un solo documento (TDD, un commit por tarea).

## Task 1 — Combos en `beatmap.py`
`HitObject` gana `new_combo: bool`, `combo_skip: int` y `combo: int` (índice de combo). Regla de lazer: el primer
objeto es combo 0; cada objeto posterior con la marca de nuevo combo (bit 2 del tipo) suma `1 + skip`
(skip = bits 4–6 del tipo). Se aplica también a los spinners. `tests/factories.make_osu(..., new_combo=[índices])`.

## Task 2 — `skin.py`
`load_skin(spec, search_dirs)` carga un `.osk` (zip) o una carpeta; `spec` puede ser una ruta o un nombre que se
busca (subcadena, sin mayúsculas) en `search_dirs`. Sin Pillow: las dimensiones se leen del encabezado PNG.
- `Skin`: `name`, `combos` (colores `Combo1..8`; por defecto 255,192,0 / 0,202,0 / 18,124,255 / 242,24,57),
  `slider_border`, `slider_track`, `hit_prefix`, `overlap`, `sprites`.
- Sprites: `hitcircle`, `hitcircleoverlay`, `approachcircle` y dígitos `0`–`9` (`<HitCirclePrefix>-N`); se prefiere
  `@2x` (`scale_adjust=2`), si no la versión normal (`1`); nombres sin distinguir mayúsculas.
- Config: `OSU_SKIN` o `~/.config/osu-mcp/settings.json` (`{"skin": ...}`); carpetas de búsqueda: `OSU_SKINS_DIR`,
  `<lazer>/exports`. `osu-mcp skin [nombre|ruta]` muestra o guarda la skin por defecto (valida que cargue).
- Errores claros (`SkinError`): no encontrada, ambigua (varias coincidencias), sin `hitcircle`.

## Task 3 — Legibilidad (sin skin)
- Paneles más grandes (escala 1,0 en SVG, 2 por fila por defecto).
- Título con resumen: `195.65 s · 8 notas · 2 miss · 4×100 · slider_chain×6`.
- Bajo cada nota su error de timing (`+34` / `-12` ms; azul si temprano, naranja si tarde); misses con una ✕ roja
  grande; el tiempo entre notas (ms) sobre la línea que las une cuando el tramo tiene ≤ 12 notas; leyenda.
- Los números siguen siendo el orden dentro del tramo (no el combo del juego).

## Task 4 — Dibujo con skin (SVG y PNG)
- Tamaño de cada sprite en espacio osu: `ancho_png / scale_adjust × (radio / 64)` (así lo escala lazer); los dígitos
  a 0,8 de esa escala con `HitCircleOverlap` entre ellos; sin dígitos en la skin → texto.
- Círculo = `hitcircle` teñido (multiplicado) con el color del combo de la skin + `hitcircleoverlay` sin teñir +
  dígitos; el borde rojo/ámbar del resultado y la ✕ se dibujan encima. Sliders: cuerpo procedural con
  `SliderBorder` y `SliderTrackOverride` (o el color del combo oscurecido).
- SVG: sprites una vez en `<defs>` (`data:` URI) y el tinte con `feColorMatrix` por color; PNG: Pillow
  (`ImageChops.multiply`). Sin skin: el dibujo actual (degradado por orden).

## Task 5 — Servidor, CLI y README
`osu_render_map(..., skin=None, columns=2)`; resultado con `skin` usada o `note` si no se encontró (cae al dibujo
básico). `osu-mcp skin <nombre>`. README. Prueba real con Yugen en los tramos de Angels Crying.

Limitación: aproximación fiel a la skin, no copia pixel a pixel del juego (tamaño de números, sombras, animaciones).
