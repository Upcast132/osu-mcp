"""Análisis de replays de osu!standard (.osr) contra su mapa (.osu).

El juicio de notas imita a osu!lazer (StartTimeOrderedHitPolicy, ventana de miss
de 400 ms, ventanas floor()-0.5, stacking) o a la note lock clásica cuando el
replay usa Classic con "classic note lock" o viene de osu!stable.
"""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import beatmap as bmod
from .osr import ReplayFile, read_replay

MISS_WINDOW = 400.0

# Bits de mods legacy
LEGACY_MODS = [(1, "NF"), (2, "EZ"), (8, "HD"), (16, "HR"), (32, "SD"), (64, "DT"), (128, "RX"),
               (256, "HT"), (512, "NC"), (1024, "FL"), (2048, "AT"), (4096, "SO"), (8192, "AP"),
               (16384, "PF"), (1 << 20, "FI"), (1 << 30, "MR")]

# Mods que no cambian dónde ni cuándo se juzgan las notas
SAFE = {"NF", "EZ", "HD", "HR", "SD", "PF", "DT", "NC", "HT", "DC", "FL", "BL", "TC", "MU", "CL",
        "DA", "MR", "SO", "ST", "AC", "FI", "SI", "AD", "FR", "SY", "NS", "BM", "CO", "TD"}
CLASSIC_DEFAULTS = dict(no_slider_head_accuracy=True, classic_note_lock=True, always_play_tail_sample=True,
                        fade_hit_circle_early=True, classic_health=True)


def md5_file(path: str | Path) -> str:
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def mods_str(m: int) -> str:
    names = [n for b, n in LEGACY_MODS if m & b]
    if "NC" in names and "DT" in names:
        names.remove("DT")
    if "PF" in names and "SD" in names:
        names.remove("SD")
    return "".join(names) or "NM"


def _window(od: float, lo: float, mid: float, hi: float) -> float:
    return math.floor(bmod.difficulty_range(od, lo, mid, hi)) - 0.5


# ---------------- reglas a partir de los mods ----------------

def resolve_rules(replay: ReplayFile, lazer: dict | None, diff: dict) -> dict:
    if lazer:
        mods = {m["acronym"]: (m.get("settings") or {}) for m in lazer.get("mods", [])}
    else:
        mods = {n: {} for b, n in LEGACY_MODS if int(replay.mods) & b}
    cs, ar = diff.get("CircleSize", 5), diff.get("ApproachRate", 5)
    od, hp = diff.get("OverallDifficulty", 5), diff.get("HPDrainRate", 5)
    warnings = []

    da = mods.get("DA")
    if da is not None:
        cs = da.get("circle_size", cs)
        ar = da.get("approach_rate", ar)
        od = da.get("overall_difficulty", od)
        hp = da.get("drain_rate", hp)
    if "HR" in mods:
        cs, ar, od = min(cs * 1.3, 10), min(ar * 1.4, 10), min(od * 1.4, 10)
    if "EZ" in mods:
        cs, ar, od = cs * 0.5, ar * 0.5, od * 0.5

    rate = 1.0
    for k, default in (("DT", 1.5), ("NC", 1.5), ("HT", 0.75), ("DC", 0.75)):
        if k in mods:
            rate = float(mods[k].get("speed_change", default))
    for k in ("WU", "WD", "AS"):
        if k in mods:
            warnings.append(f"{k} cambia la velocidad durante el mapa: los tiempos en ms reales son aproximados.")

    flip_x = flip_y = False
    if "HR" in mods:
        flip_y = True
    if "MR" in mods:
        r = mods["MR"].get("reflection", 0)
        r = {"Horizontal": 0, "Vertical": 1, "Both": 2}.get(r, r)
        flip_x = r in (0, 2)
        flip_y = flip_y ^ (r in (1, 2))

    classic = None
    if "CL" in mods:
        classic = {**CLASSIC_DEFAULTS, **mods["CL"]}

    is_lazer = lazer is not None
    if not is_lazer:
        notelock, health, heads = "stable", "stable", "stable"
    else:
        notelock = "classic" if classic and classic["classic_note_lock"] else "lazer"
        health = "classic" if classic and classic["classic_health"] else "lazer"
        heads = "sin precisión (classic)" if classic and classic["no_slider_head_accuracy"] else "con precisión"

    unsupported = [m for m in mods if m not in SAFE]
    if unsupported:
        warnings.append("Mods que la simulación no modela y pueden cambiar el juicio: " + ", ".join(unsupported))
    if heads != "con precisión":
        warnings.append("Con sliders clásicos el juego puntúa cada slider por sus ticks. "
                        "Los conteos 300/100/50 simulados de sliders no son comparables, el de misses sí aproxima.")

    def mod_label(k, s):
        return k + (f"({', '.join(f'{a}={b}' for a, b in s.items())})" if s else "")

    return dict(
        client=(lazer or {}).get("client_version", "osu!stable"),
        mods=" ".join(mod_label(k, s) for k, s in mods.items()) or "NM",
        rate=rate, cs=round(cs, 2), ar=round(ar, 2), od=round(od, 2), hp=round(hp, 2),
        flip_x=flip_x, flip_y=flip_y,
        notelock=notelock, health=health, slider_heads=heads, classic=classic,
        no_fail="NF" in mods, warnings=warnings, pauses=(lazer or {}).get("pauses", []),
    )


def describe_rules(r: dict) -> dict:
    nl = {
        "lazer": "lazer: puedes tocar la siguiente nota apenas pasa el tiempo de la anterior; "
                 "las anteriores sin juzgar se cuentan miss",
        "classic": "classic: no puedes tocar una nota hasta resolver las anteriores (como stable)",
        "stable": "stable (note lock clásica)",
    }[r["notelock"]]
    hp = {"lazer": "vida de lazer", "classic": "vida clásica (Classic)", "stable": "vida de stable"}[r["health"]]
    out = dict(client=r["client"], mods=r["mods"], notelock=nl, health=hp, slider_heads=r["slider_heads"],
               effective=dict(cs=r["cs"], ar=r["ar"], od=r["od"], hp=r["hp"], rate=r["rate"]))
    if r["classic"]:
        out["classic_settings"] = r["classic"]
    if r["no_fail"]:
        out["health"] += " (con NoFail no importa)"
    if r["pauses"]:
        out["pauses_ms"] = r["pauses"]
    return out


# ---------------- simulación ----------------

def simulate(bm: bmod.Beatmap, frames: np.ndarray, presses: np.ndarray, rules: dict,
             t_end: float | None = None) -> list:
    """Devuelve la lista de objetos juzgables (círculos y cabezas de slider) con su resultado."""
    od, cs, ar = rules["od"], rules["cs"], rules["ar"]
    w300, w100, w50 = _window(od, 80, 50, 20), _window(od, 140, 100, 60), _window(od, 200, 150, 100)
    scale = (1 - 0.7 * (cs - 5) / 5) / 2 * 1.00041
    radius = 64 * scale
    pre = bmod.preempt(ar)
    legacy = rules["notelock"] in ("classic", "stable")
    classic_heads = rules["slider_heads"] != "con precisión"

    top = [o for o in bm.objects]
    hit = []
    for idx, o in enumerate(top):
        if o.kind == "spinner":
            continue
        off = o.stack * scale * -6.4
        hit.append(dict(t=o.t, x=o.x + off, y=o.y + off, kind="circle" if o.kind == "circle" else "head",
                        end=o.end_t, top=idx, stack=o.stack, judged=False, res=None, err=None))

    def top_all_judged(i: int, now: float) -> bool:
        o = top[i]
        if o.kind == "spinner":
            return now > o.end_t
        h = head_of[i]
        if not h["judged"]:
            return False
        return o.kind == "circle" or now > o.end_t

    head_of = {h["top"]: h for h in hit}

    def judge(h, res, err):
        h["judged"], h["res"], h["err"] = True, res, err

    def auto_miss(now):
        for h in hit:
            if h["t"] + w50 >= now:
                break
            if not h["judged"]:
                judge(h, "miss", None)

    def result_for(off):
        a = abs(off)
        if a <= w300:
            return "300"
        if a <= w100:
            return "100"
        if a <= w50:
            return "50"
        if a <= MISS_WINDOW:
            return "miss"
        return None

    for T, px, py, _ in presses:
        auto_miss(T)
        # receptores: el objeto más antiguo va encima y recibe primero el input
        target = None
        for h in hit:
            if h["t"] - pre > T:
                break
            receptive = not h["judged"]
            if classic_heads and legacy and h["kind"] == "head" and not top_all_judged(h["top"], T):
                receptive = True  # la cabeza clásica bloquea lo de abajo hasta que termina el slider
            if receptive and math.hypot(px - h["x"], py - h["y"]) <= radius:
                target = h
                break
        if target is None or target["judged"]:
            continue
        off = T - target["t"]
        res = result_for(off)
        if res is None:
            continue
        if not legacy:
            prev = [h for h in hit if h["t"] < target["t"]]
            if prev and not prev[-1]["judged"] and T < prev[-1]["t"]:
                continue  # shake
            judge(target, res, off if res != "miss" else None)
            for h in prev:
                if not h["judged"]:
                    judge(h, "miss", None)
        else:
            ti = target["top"]
            alive = [i for i in range(ti) if top[i].t - pre <= T and not top_all_judged(i, T)]
            if alive and top[alive[-1]].stack > 0:
                continue  # ignore: el objeto anterior está apilado y sin resolver
            if any(top[i].end_t + 3 < target["t"] for i in alive):
                continue  # shake
            if abs(off) < MISS_WINDOW:
                judge(target, res, off if res != "miss" else None)
    for h in hit:
        # si el replay se corta (fail), las notas con la ventana aún abierta nunca se juzgaron
        if not h["judged"] and (t_end is None or h["t"] + w50 <= t_end + 1):
            judge(h, "miss", None)
    return hit, dict(w300=w300, w100=w100, w50=w50, radius=round(radius, 2))


# ---------------- métricas ----------------

def _ur(errs) -> float | None:
    e = np.asarray([x for x in errs if x is not None], dtype=float)
    return round(float(np.std(e) * 10), 1) if len(e) > 2 else None


class Tremor:
    """Temblor del cursor: componente de 6-12 Hz medido solo cuando la mano va lenta.

    Se aísla la banda de temblor fisiológico y se mide solo en los momentos en que
    el cursor va lento (< 300 px/s), así saltos, streams y patrones de ida y vuelta
    no se cuentan como temblor.
    """

    FS = 100.0

    def __init__(self, frames: np.ndarray, rate: float, slow_px_s: float = 300.0):
        t = frames[:, 0]
        keep = np.concatenate([[True], np.diff(t) > 0])
        t, x, y = t[keep], frames[keep, 1], frames[keep, 2]
        self.t_map = np.arange(t[0], t[-1], 1000.0 / self.FS * rate)
        n = len(self.t_map)
        freqs = np.fft.rfftfreq(n, 1 / self.FS)
        band, slow = [], []
        for sig in (np.interp(self.t_map, t, x), np.interp(self.t_map, t, y)):
            spec = np.fft.rfft(sig - sig.mean())
            smooth = np.fft.irfft(np.where(freqs < 15, spec, 0), n)
            band.append(np.fft.irfft(np.where((freqs >= 6) & (freqs <= 12), spec, 0), n))
            slow.append(np.gradient(smooth) * self.FS)
        self.amp2 = band[0] ** 2 + band[1] ** 2
        self.still = np.hypot(slow[0], slow[1]) < slow_px_s

    def rms(self, t0: float, t1: float, exclude: list | None = None) -> float | None:
        m = (self.t_map >= t0) & (self.t_map <= t1) & self.still
        for a, b in exclude or []:
            m &= ~((self.t_map >= a) & (self.t_map <= b))
        if m.sum() < self.FS:  # al menos 1 s de datos
            return None
        return round(float(np.sqrt(self.amp2[m].mean() / 2)), 2)


def cluster_misses(times, gap: float = 3.0, top: int = 8) -> list[dict]:
    """Agrupa misses separados por ≤ gap segundos; devuelve los `top` grupos más grandes, por tiempo."""
    groups = []
    for t in sorted(times):
        if groups and t - groups[-1][-1] <= gap:
            groups[-1].append(t)
        else:
            groups.append([t])
    best = sorted(groups, key=len, reverse=True)[:top]
    return [dict(start_s=round(g[0], 2), end_s=round(g[-1], 2), count=len(g)) for g in sorted(best, key=lambda g: g[0])]


SUMMARY_KEYS = ("beatmap", "player", "rules", "warnings", "validation", "max_combo", "ur", "ur_converted",
                "mean_error_ms", "ur_streams", "ur_non_streams", "by_quarter", "key_alternation_pct")
STREAM_KEYS = ("start_s", "notes", "required_interval_ms", "tap_interval_ms", "ur", "misses")


def summarize(full: dict) -> dict:
    out = {k: full[k] for k in SUMMARY_KEYS}
    out["tremor_px_outside_streams"] = full["tremor_px"]["outside_streams"]
    streams = full["streams"]
    long = [s for s in streams if s["notes"] >= 8]
    worst = sorted(long, key=lambda s: s["ur"] if s["ur"] is not None else -1, reverse=True)[:3]
    out["streams_summary"] = dict(count=len(streams), notes=sum(s["notes"] for s in streams),
                                  worst=[{k: s[k] for k in STREAM_KEYS} for s in worst])
    out["miss_clusters"] = full["miss_clusters"]
    total = (full["validation"].get("simulated") or {}).get("miss")
    shown = sum(c["count"] for c in full["miss_clusters"])
    if total is not None and total > shown:
        out["miss_clusters_omitted"] = total - shown
    out["detail"] = "resumen; usa detail='full' para ver cada stream, bins y la lista de misses"
    return out


def _presses(fr: np.ndarray) -> np.ndarray:
    out, prev = [], 0
    for t, x, y, k in fr:
        k = int(k)
        for bit in (1, 2):
            if k & bit and not prev & bit:
                out.append((t, x, y, bit))
        prev = k
    return np.array(out, dtype=float).reshape(-1, 4)


@dataclass
class Judged:
    replay: ReplayFile
    bm: bmod.Beatmap
    rules: dict
    frames: np.ndarray
    presses: np.ndarray
    hit: list
    windows: dict


def judge(replay_path: str | Path, beatmap_path: str | Path) -> Judged:
    """Lee el replay, prepara el mapa con las reglas de sus mods y simula el juicio nota a nota."""
    replay = read_replay(replay_path)
    if replay.mode != 0:
        raise ValueError("Solo se analiza osu!standard")
    if replay.beatmap_md5 != md5_file(beatmap_path):
        raise ValueError("El .osu no corresponde a este replay (hash distinto)")
    if len(replay.frames) == 0:
        raise ValueError("El replay no tiene frames")
    bm = bmod.parse(beatmap_path)
    rules = resolve_rules(replay, replay.lazer, bm.diff)
    bmod.reflect(bm, rules["flip_x"], rules["flip_y"])
    bmod.finalize(bm)
    bmod.apply_stacking(bm, rules["ar"])
    fr = replay.frames
    t_end = float(fr[-1, 0])
    dead = [t for t, hp in replay.life_bar if hp <= 0]
    if dead and dead[0] < t_end:  # fail: lazer sigue grabando durante la animación; cortar donde la vida llega a 0
        t_end = dead[0]
        fr = fr[fr[:, 0] <= t_end]
    cut = [o for o in bm.objects if o.t > t_end]
    if cut:  # fail o salida: lo que viene después del último frame nunca se juzgó
        bm.objects = [o for o in bm.objects if o.t <= t_end]
        rules["warnings"].append(f"El replay termina en {t_end / 1000:.1f} s (fail o salida): se analizan las "
                                 f"{len(bm.objects)} notas hasta ahí; {len(cut)} quedan sin juzgar.")
    pr = _presses(fr)
    hit, windows = simulate(bm, fr, pr, rules, t_end=t_end if cut else None)
    if cut:
        hit = [h for h in hit if h["judged"]]
    for i, h in enumerate(hit):  # notas a 1/4 o menos de la anterior o la siguiente
        thr = bm.beat_at(h["t"]) / 4 + 5
        gp = h["t"] - hit[i - 1]["t"] if i else 1e9
        gn = hit[i + 1]["t"] - h["t"] if i + 1 < len(hit) else 1e9
        h["stream"] = min(gp, gn) <= thr
    return Judged(replay, bm, rules, fr, pr, hit, windows)


def analyze(replay_path: str | Path, beatmap_path: str | Path, bin_seconds: float = 3.0,
            detail: str = "full") -> dict:
    if detail not in ("summary", "full"):
        raise ValueError("detail debe ser 'summary' o 'full'")
    return analyze_judged(judge(replay_path, beatmap_path), bin_seconds, detail)


def analyze_judged(j: Judged, bin_seconds: float = 3.0, detail: str = "full") -> dict:
    if detail not in ("summary", "full"):
        raise ValueError("detail debe ser 'summary' o 'full'")
    replay, bm, rules, fr, pr, hit, windows = j.replay, j.bm, j.rules, j.frames, j.presses, j.hit, j.windows
    lazer = replay.lazer
    rate = rules["rate"]

    runs, cur = [], []
    for i, h in enumerate(hit):
        if i and h["t"] - hit[i - 1]["t"] <= bm.beat_at(h["t"]) / 4 + 5:
            cur.append(h)
        else:
            if len(cur) >= 5:
                runs.append(cur)
            cur = [h]
    if len(cur) >= 5:
        runs.append(cur)

    errs = [h["err"] for h in hit if h["err"] is not None]
    ts = np.array([h["t"] for h in hit])
    t_first, t_last = float(ts.min()), float(ts.max())

    streams = []
    stream_spans = []
    for run in runs:
        t0, t1 = run[0]["t"], run[-1]["t"]
        stream_spans.append((t0, t1))
        need = float(np.median(np.diff([h["t"] for h in run]))) / rate
        pm = (pr[:, 0] >= t0 - windows["w50"]) & (pr[:, 0] <= t1 + windows["w50"])
        iv = np.diff(pr[pm, 0]) / rate
        iv = iv[iv < need * 3]
        e = [h["err"] for h in run if h["err"] is not None]
        nx = np.array([[h["x"], h["y"], h["t"]] for h in run])
        idx = np.searchsorted(fr[:, 0], nx[:, 2]).clip(0, len(fr) - 1)
        cdist = np.hypot(fr[idx, 1] - nx[:, 0], fr[idx, 2] - nx[:, 1])
        bins = []
        if (t1 - t0) / rate >= 2 * bin_seconds * 1000:
            step = bin_seconds * 1000 * rate
            for a in np.arange(t0, t1, step):
                b = a + step
                nm = (nx[:, 2] >= a) & (nx[:, 2] < b)
                pmask = (pr[:, 0] >= a) & (pr[:, 0] < b)
                biv = np.diff(pr[pmask, 0]) / rate
                biv = biv[biv < need * 3]
                bins.append(dict(start_s=round(float(a) / 1000, 1), notes=int(nm.sum()), presses=int(pmask.sum()),
                                 tap_interval_ms=round(float(np.median(biv)), 1) if len(biv) else None,
                                 cursor_to_note_px=round(float(np.median(cdist[nm])), 1) if nm.any() else None))
        fh, sh = e[: len(e) // 2], e[len(e) // 2:]
        streams.append(dict(
            start_s=round(t0 / 1000, 1), notes=len(run), duration_s=round((t1 - t0) / rate / 1000, 1),
            bpm_equiv=round(15000 / need), required_interval_ms=round(need, 1),
            tap_interval_ms=round(float(np.median(iv)), 1) if len(iv) else None,
            presses=int(pm.sum()), misses=sum(1 for h in run if h["res"] == "miss"),
            mean_error_ms=round(float(np.mean(e)), 1) if e else None,
            mean_error_first_half_ms=round(float(np.mean(fh)), 1) if fh else None,
            mean_error_second_half_ms=round(float(np.mean(sh)), 1) if sh else None,
            ur=_ur(e), cursor_to_note_px=round(float(np.median(cdist)), 1),
            bins=bins,
        ))

    trem = Tremor(fr, rate)

    def tremor_outside(a, b):
        return trem.rms(a, b, stream_spans)

    quarters = []
    for q in range(4):
        a = t_first + (t_last - t_first) * q / 4
        b = t_first + (t_last - t_first) * (q + 1) / 4 + (1 if q == 3 else 0)
        s = [h["err"] for h in hit if a <= h["t"] < b and h["err"] is not None]
        quarters.append(dict(quarter=q + 1, ur=_ur(s), mean_error_ms=round(float(np.mean(s)), 1) if s else None,
                             tremor_px_outside_streams=tremor_outside(a, b)))

    alt = round(float((pr[1:, 3] != pr[:-1, 3]).mean()) * 100, 1) if len(pr) > 1 else None

    # validación contra el resultado real
    sim = Counter(h["res"] for h in hit)
    n_spin = sum(1 for o in bm.objects if o.kind == "spinner")
    if lazer:
        st = lazer.get("statistics", {})
        real = dict(great=st.get("great", 0), ok=st.get("ok", 0), meh=st.get("meh", 0), miss=st.get("miss", 0))
    else:
        real = dict(great=replay.n300, ok=replay.n100, meh=replay.n50, miss=replay.nmiss)
    simulated = dict(great=sim.get("300", 0) + n_spin, ok=sim.get("100", 0), meh=sim.get("50", 0),
                     miss=sim.get("miss", 0))

    ur_all = _ur(errs)
    out = dict(
        beatmap=f"{bm.title} [{bm.version}]",
        player=replay.player,
        rules=describe_rules(rules),
        warnings=rules["warnings"],
        hit_windows_ms=dict(w300=windows["w300"], w100=windows["w100"], w50=windows["w50"], miss=MISS_WINDOW),
        circle_radius_px=windows["radius"],
        validation=dict(real=real, simulated=simulated,
                        miss_diff=simulated["miss"] - real["miss"],
                        note="spinners contados como 300 en la simulación"),
        max_combo=replay.max_combo,
        ur=ur_all,
        ur_converted=round(ur_all / rate, 1) if ur_all and rate != 1 else None,
        mean_error_ms=round(float(np.mean(errs)), 2) if errs else None,
        ur_streams=_ur([h["err"] for h in hit if h["stream"]]),
        ur_non_streams=_ur([h["err"] for h in hit if not h["stream"]]),
        by_quarter=quarters,
        key_alternation_pct=alt,
        tremor_px=dict(outside_streams=tremor_outside(t_first, t_last),
                       note="amplitud RMS (px) del cursor en 6-12 Hz, medida solo con la mano lenta y fuera de streams. "
                            "Compárala entre cuartos y entre partidas, no contra un valor absoluto."),
        streams=streams,
        misses=[dict(t_s=round(h["t"] / 1000, 2), kind=h["kind"], in_stream=bool(h["stream"]))
                for h in hit if h["res"] == "miss"][:80],
        miss_clusters=cluster_misses([h["t"] / 1000 for h in hit if h["res"] == "miss"]),
    )
    return summarize(out) if detail == "summary" else out
