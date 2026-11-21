from pathlib import Path

import pytest
from test_regression import EXPORTS, NEW_MAP, OLD_MAP, STORE_REPLAY

from osu_mcp.compare import compare_plays

ALWAYS = [87.12, 96.78, 153.32, 195.65, 195.75, 206.5, 213.01, 219.52]


def test_needs_two_plays():
    with pytest.raises(ValueError):
        compare_plays([("a", Path("x"), Path("y"))])


def test_angels_crying_recurring_misses():
    exp = [sorted(EXPORTS.glob(f"*Angels Crying*({s}).osr")) for s in ("2026-11-10_18-05", "2026-11-20_15-02")]
    if not all(exp) or not all(p.exists() for p in (OLD_MAP, NEW_MAP, STORE_REPLAY)):
        pytest.skip("faltan archivos locales")
    out = compare_plays([("10-nov", exp[0][0], OLD_MAP), ("20-nov", exp[1][0], OLD_MAP),
                         ("store", STORE_REPLAY, NEW_MAP)])
    assert sorted(m["t_s"] for m in out["recurring_misses"] if m["missed_in"] == "3/3") == ALWAYS
    assert out["same_notes"] is True and len(out["plays"]) == 3 and out["plays"][2]["misses"] == 54
