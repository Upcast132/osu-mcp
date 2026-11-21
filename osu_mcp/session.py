"""Reporte de una sesión de juego: qué se jugó, cómo cambió cada mapa repetido y qué patrones fallan más."""
from __future__ import annotations

import re
import statistics

ASSISTED = {"RX", "AP", "AT", "CN"}  # Relax, Autopilot, Auto, Cinema: no son comparables con jugar a mano
VERDICT_TOLERANCE = 2  # misses de diferencia que aún cuentan como "igual"
MAX_MAPS = 10


def _assisted(row: dict) -> bool:
    return bool(ASSISTED & set(re.findall(r"[A-Z]{2}", re.sub(r"\([^)]*\)", "", row.get("mods") or ""))))


def _is_pass(row: dict) -> bool:
    return row.get("rank") != "F"


def _brief(row: dict | None) -> dict | None:
    if row is None:
        return None
    return dict(ref=row["id"], played_at=row["played_at"], mods=row["mods"], rank=row["rank"],
                accuracy=row["accuracy"], misses=row["misses"], max_combo=row["max_combo"])


def _best(rows: list[dict]) -> dict | None:
    return max(rows, key=lambda r: (r["accuracy"] or 0, -r["misses"]), default=None)


def _median(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


def session_report(index, analyze_play, since: str, player: str | None = None, max_plays: int = 25) -> dict:
    """since: fecha ISO UTC (ya resuelta). analyze_play(row) → {ur_real, mean_error_ms, by_pattern}."""
    everything = index.replays(since=since, player=player, limit=1000)
    today = [r for r in everything if not _assisted(r)]
    groups: dict = {}
    for r in today:
        groups.setdefault(r["beatmap_id"] if r["beatmap_id"] is not None else r["beatmap_md5"], []).append(r)

    plan = []  # (grupo, plays de hoy, mejor de hoy, mejor anterior, nombre)
    for key, rows in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        md5s = {r["beatmap_md5"] for r in rows}
        if rows[0]["beatmap_id"] is not None:
            md5s |= {m["md5"] for m in index.find_maps(beatmap_id=rows[0]["beatmap_id"])}
        prior = [r for r in index.replays(md5s=sorted(md5s), player=player, limit=500)
                 if r["played_at"] < since and _is_pass(r) and not _assisted(r)]
        passes = [r for r in rows if _is_pass(r)]
        plan.append((key, rows, _best(passes), _best(prior), next((r["map"] for r in rows if r["map"]), str(key))))

    analysis, errors, used, skipped = {}, [], 0, 0
    for _, rows, best_today, prev_best, _name in plan:
        for row in (best_today, prev_best):
            if row is None:
                continue
            if used >= max_plays:
                skipped += 1
                continue
            used += 1
            try:
                analysis[row["id"]] = analyze_play(row)
            except Exception as e:  # noqa: BLE001
                errors.append(dict(ref=row["id"], error=str(e)))

    maps, new_maps = [], 0
    for _, rows, best_today, prev_best, name in plan:
        if prev_best is None:
            new_maps += 1
            continue
        item = dict(map=name, plays_today=len(rows), best_today=_brief(best_today), previous_best=_brief(prev_best))
        if best_today is not None:
            d = dict(accuracy=round((best_today["accuracy"] or 0) - (prev_best["accuracy"] or 0), 2),
                     misses=best_today["misses"] - prev_best["misses"])
            a, b = analysis.get(best_today["id"]), analysis.get(prev_best["id"])
            if a and b and a.get("ur_real") is not None and b.get("ur_real") is not None:
                d["ur_real"] = round(a["ur_real"] - b["ur_real"], 1)
            if a and b and a.get("mean_error_ms") is not None and b.get("mean_error_ms") is not None:
                d["mean_error_ms"] = round(a["mean_error_ms"] - b["mean_error_ms"], 2)
            item["delta"] = d
            item["verdict"] = ("mejor" if d["misses"] < -VERDICT_TOLERANCE else
                               "peor" if d["misses"] > VERDICT_TOLERANCE else "igual")
        else:
            item["verdict"] = "sin pases hoy"
        maps.append(item)

    today_ids = {best["id"] for _, _, best, _, _ in plan if best is not None}
    prior_ids = {prev["id"] for _, _, _, prev, _ in plan if prev is not None}
    agg: dict = {}
    for rid in today_ids:
        for pat, v in (analysis.get(rid) or {}).get("by_pattern", {}).items():
            a = agg.setdefault(pat, [0, 0])
            a[0] += v["notes"]
            a[1] += v["misses"]
    weak = sorted((dict(pattern=p, notes=n, misses=m, miss_pct=round(100 * m / n, 1))
                   for p, (n, m) in agg.items() if n >= 20), key=lambda x: -x["miss_pct"])[:3]
    passes_n = sum(_is_pass(r) for r in today)
    times = sorted(r["played_at"] for r in today)
    return dict(
        totals=dict(plays=len(today), passes=passes_n, fails=len(today) - passes_n, assisted=len(everything) - len(today),
                    maps=len(groups),
                    new_maps=new_maps, repeated_maps=len(groups) - new_maps,
                    first=times[0] if times else None, last=times[-1] if times else None),
        maps=maps[:MAX_MAPS],
        timing=dict(today_median_error_ms=_median([analysis[i].get("mean_error_ms") for i in today_ids if i in analysis]),
                    previous_median_error_ms=_median([analysis[i].get("mean_error_ms") for i in prior_ids if i in analysis])),
        weak_patterns=weak, analyzed=len(analysis), skipped=skipped, errors=errors)
