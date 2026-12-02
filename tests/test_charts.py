"""Chart details that are easy to break."""

import numpy as np
import pandas as pd

from value_lens.ui import charts


def pe_history(values):
    idx = pd.to_datetime([f"{2019 + i}-12-31" for i in range(len(values))])
    return pd.DataFrame({"pe": values, "price": 1.0, "eps": 1.0}, index=idx)


def labels(fig):
    return {a.text.split(":")[0].split(" ")[0]: a.yanchor for a in fig.layout.annotations}


def test_close_reference_lines_keep_their_labels_apart():
    fig = charts.pe_chart(pe_history([12, 18, 14.8, 15.2, 16, 13]), 15.5, pd.Timestamp("2025-11-01"))
    assert labels(fig) == {"Graham's": "bottom", "Median": "top"}  # one above its line, one below


def test_distant_reference_lines_both_label_above():
    fig = charts.pe_chart(pe_history([22, 25, 24, 26, 21, 23]), 24.0, pd.Timestamp("2025-11-01"))
    assert labels(fig) == {"Graham's": "bottom", "Median": "bottom"}


def test_end_labels_are_spread_apart_and_keep_their_order():
    from value_lens.ui.charts import spread_labels

    out = spread_labels([5.0, 5.01, 3.0, 3.02], bottom=0.0, top=6.0, gap=0.2)
    assert out[1] > out[0] and out[3] > out[2]  # order kept: the higher value stays on top
    assert out[1] == 5.01 and out[3] == 3.02  # the top one of each pair doesn't move
    assert out[1] - out[0] >= 0.2 - 1e-9 and out[3] - out[2] >= 0.2 - 1e-9
    assert spread_labels([1.0, 3.0], 0.0, 6.0, 0.2) == [1.0, 3.0]  # far apart: untouched
    low = spread_labels([0.05, 0.0, 0.02], bottom=0.0, top=6.0, gap=0.2)
    assert min(low) >= 0.0 and sorted(low) == [low[1], low[2], low[0]]  # pushed back up from the bottom


def test_growth_chart_labels_never_overlap_when_lines_end_close():
    import math

    from value_lens.ui.charts import GROWTH_PLOT_PX, LABEL_GAP_PX, growth_chart

    idx = pd.date_range("1990-03-01", periods=400, freq="MS")
    paths = [("property", "Your property", pd.Series(np.geomspace(1e5, 25e5, 400), index=idx)),
             ("india", "Indian shares", pd.Series(np.geomspace(1e5, 60e5, 400), index=idx)),
             ("world", "World shares", pd.Series(np.geomspace(1e5, 61e5, 400), index=idx)),
             ("gold", "Gold", pd.Series(np.geomspace(1e5, 25.5e5, 400), index=idx))]
    fig = growth_chart(paths)
    ys = sorted(a.y for a in fig.layout.annotations)
    bottom, top = fig.layout.yaxis.range
    min_gap = LABEL_GAP_PX / GROWTH_PLOT_PX * (top - bottom)
    assert all(b - a >= min_gap - 1e-9 for a, b in zip(ys, ys[1:]))
    texts = " ".join(a.text for a in fig.layout.annotations)
    assert "World shares ₹61 lakh" in texts and "Gold ₹25.5 lakh" in texts
    assert math.isclose(max(ys), math.log10(61e5))  # the highest label stays at its line
