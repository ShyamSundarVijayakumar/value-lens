"""Chart details that are easy to break."""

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
