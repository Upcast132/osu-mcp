from factories import make_osu

from osu_mcp.patterns import by_pattern, classify, load_map, note_features, pattern_report, sections

OBJS = [(100, 100, 0), (400, 300, 500), (420, 300, 625), (440, 300, 750), (460, 300, 875), (480, 300, 1000),
        (480, 300, 2000), (100, 300, 2250),
        (150, 250, 3000), (210, 280, 3125), (150, 310, 3250), (210, 340, 3375), (150, 370, 3500),
        (300, 100, 4500), (320, 100, 4625), (340, 100, 4750),
        (100, 100, 5500, "s"), (160, 100, 5625, "s"), (220, 100, 5750, "s")]
EXPECTED = (["other"] + ["jump_to_stream"] * 3 + ["stream"] * 2 + ["stack", "jump", "zigzag_stream", "stream"]
            + ["zigzag_stream"] * 3 + ["burst"] * 3 + ["slider_chain"] * 3)


def _bm(tmp_path):
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu(OBJS))
    return load_map(p)


def test_classify(tmp_path):
    assert classify(note_features(_bm(tmp_path))) == EXPECTED


def test_sections(tmp_path):
    f = note_features(_bm(tmp_path))
    s = sections(f, classify(f))
    assert len(s) == 1 and s[0]["notes"] == 19 and s[0]["quarter_pct"] == 84 and s[0]["main"] == "zigzag_stream"


def test_by_pattern(tmp_path):
    f = note_features(_bm(tmp_path))
    p = classify(f)
    hit = [dict(top=x["top"], t=x["t"], res="miss" if k == "zigzag_stream" else "300",
                err=None if k == "zigzag_stream" else 0.0) for x, k in zip(f, p)]
    out = by_pattern(f, p, hit)
    assert list(out)[0] == "zigzag_stream"
    assert out["zigzag_stream"] == dict(notes=4, misses=4, miss_pct=100.0, non300_pct=0.0, ur=None)
    assert out["stream"]["misses"] == 0


def test_report_full_lists_misses(tmp_path):
    b = _bm(tmp_path)
    f = note_features(b)
    p = classify(f)
    hit = [dict(top=x["top"], t=x["t"], res="miss" if k == "jump" else "300", err=None) for x, k in zip(f, p)]
    r = pattern_report(b, hit, "full")
    assert r["misses"] == [dict(t_s=2.25, pattern="jump")]
    assert r["overview"]["notes"] == 19 and r["overview"]["bpm"] == 120 and "jump" in r["legend"]


def test_combo_indexes(tmp_path):
    p = tmp_path / "c.osu"
    # nuevo combo en 0 (el primero cuenta como combo 0), 2 y 4 con salto de 1 color
    p.write_bytes(make_osu([(10, 10, 0), (20, 10, 125), (30, 10, 250, "s"), (40, 10, 375), (50, 10, 500)],
                           new_combo=[0, 2, 4], skip={4: 1}))
    bm = load_map(p)
    assert [o.combo for o in bm.objects] == [0, 0, 1, 1, 3]
    assert [o.new_combo for o in bm.objects] == [True, False, True, False, True]
    assert bm.objects[4].combo_skip == 1
