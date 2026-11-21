"""Compara varios plays del mismo mapa: métricas lado a lado y notas que se fallan una y otra vez."""
from __future__ import annotations

import math
from collections import Counter

from . import beatmap as bmod
from .analysis import analyze_judged, judge
from .osr import lazer_accuracy, mods_label
from .patterns import classify, load_map, note_features


def _accuracy(rep) -> float | None:
    if rep.lazer:
        a = lazer_accuracy(rep.lazer)
        if a is not None:
            return round(a, 2)
    tot = rep.n300 + rep.n100 + rep.n50 + rep.nmiss
    return round(100 * (300 * rep.n300 + 100 * rep.n100 + 50 * rep.n50) / (300 * tot), 2) if tot else None


def compare_plays(items, top: int = 25) -> dict:
    """items: [(etiqueta, ruta del replay, ruta del .osu), ...] con al menos 2 plays."""
    if len(items) < 2:
        raise ValueError("Pasa al menos 2 replays para comparar.")
    plays, counts, note_sets, pat_at = [], Counter(), set(), None
    for label, rp, mp in items:
        j = judge(rp, mp)
        s = analyze_judged(j, detail="summary")
        rate, rep = j.rules["rate"], j.replay
        plays.append(dict(
            play=label, played_at=rep.timestamp.isoformat(timespec="seconds"),
            mods=mods_label((rep.lazer or {}).get("mods")) or j.rules["mods"], rate=rate,
            accuracy=_accuracy(rep), misses=rep.nmiss, ur=s["ur"],
            ur_real=round(s["ur"] / rate, 1) if s["ur"] else None, ur_streams=s["ur_streams"],
            ur_non_streams=s["ur_non_streams"], mean_error_ms=s["mean_error_ms"],
            ur_by_quarter=[q["ur"] for q in s["by_quarter"]]))
        counts.update({int(round(h["t"])) for h in j.hit if h["res"] == "miss"})
        note_sets.add(tuple(int(o.t) for o in bmod.parse(mp).objects))
        if pat_at is None:
            feats = note_features(load_map(mp))
            pat_at = {int(round(f["t"])): p for f, p in zip(feats, classify(feats))}
    n = len(items)
    need = max(2, math.ceil(n / 2))
    rec = sorted(((t, c) for t, c in counts.items() if c >= need), key=lambda x: (-x[1], x[0]))[:top]
    warnings = [] if len(note_sets) == 1 else [
        "Los replays no son del mismo mapa (notas distintas): los misses repetidos se comparan por tiempo."]
    return dict(plays=plays, same_notes=len(note_sets) == 1,
                recurring_misses=[dict(t_s=round(t / 1000, 2), missed_in=f"{c}/{n}", pattern=pat_at.get(t, "other"))
                                  for t, c in rec],
                warnings=warnings)
