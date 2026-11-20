from osu_mcp.analysis import cluster_misses, summarize


def test_cluster_misses():
    times = [10.0, 11.5, 14.0, 30.0, 100.0, 101.0, 102.5, 103.0]
    assert cluster_misses(times) == [dict(start_s=10.0, end_s=14.0, count=3),
                                     dict(start_s=30.0, end_s=30.0, count=1),
                                     dict(start_s=100.0, end_s=103.0, count=4)]
    assert cluster_misses(times, top=1) == [dict(start_s=100.0, end_s=103.0, count=4)]
    assert cluster_misses([]) == []


def _stream(start, notes, ur):
    return dict(start_s=start, notes=notes, duration_s=1, bpm_equiv=138, required_interval_ms=108.5,
                tap_interval_ms=110.0, presses=notes, misses=0, mean_error_ms=0,
                mean_error_first_half_ms=0, mean_error_second_half_ms=0, ur=ur, cursor_to_note_px=10,
                bins=[])


def _full():
    return dict(beatmap="M", player="P", rules={}, warnings=[], hit_windows_ms={}, circle_radius_px=1,
                validation={}, max_combo=5, ur=150, ur_converted=None, mean_error_ms=1.0, ur_streams=200,
                ur_non_streams=140, by_quarter=[], key_alternation_pct=99,
                tremor_px=dict(outside_streams=2.0, note="x"),
                streams=[_stream(1, 5, 500), _stream(2, 9, 100), _stream(3, 17, 300), _stream(4, 8, None),
                         _stream(5, 12, 250)],
                misses=[dict(t_s=1, kind="circle", in_stream=False)],
                miss_clusters=[dict(start_s=1, end_s=1, count=1)])


def test_summary_is_compact():
    out = summarize(_full())
    assert "streams" not in out and "misses" not in out
    assert out["streams_summary"]["count"] == 5 and out["streams_summary"]["notes"] == 51
    assert [w["start_s"] for w in out["streams_summary"]["worst"]] == [3, 5, 2]
    assert out["tremor_px_outside_streams"] == 2.0
    assert out["miss_clusters"] == [dict(start_s=1, end_s=1, count=1)]


def test_summary_counts_omitted_misses():
    full = _full()
    full["validation"] = {"simulated": {"miss": 4}}
    assert summarize(full)["miss_clusters_omitted"] == 3
    full["validation"] = {"simulated": {"miss": 1}}
    assert "miss_clusters_omitted" not in summarize(full)
