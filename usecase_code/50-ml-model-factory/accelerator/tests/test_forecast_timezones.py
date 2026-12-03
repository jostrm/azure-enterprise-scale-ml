"""AutoML forecast evaluation aligns tz-aware Delta timestamps with naive model output."""

import numpy as np
import pandas as pd
import pytest

from ml_model_factory.serving import forecast_predictions

SCENARIO = {"name": "tz", "task": "forecasting", "features": ["value"], "target": "sales",
            "forecast": {"time_column": "date", "series_columns": ["store"], "horizon": 1}}


class NaiveForecaster:
    """Mimics AutoML: trained on naive UTC timestamps, returns naive alignment keys."""

    def forecast(self, X_pred=None, y_pred=None, forecast_destination=None, ignore_data_errors=False):
        times = X_pred["date"]
        if getattr(times.dt, "tz", None) is not None:
            raise TypeError("Cannot compare tz-naive and tz-aware datetime-like objects")
        aligned = X_pred.loc[:, ["store", "date"]].set_index(["store", "date"])
        return np.arange(len(X_pred), dtype=float) + 10, aligned


@pytest.mark.parametrize("zone", ["UTC", "Europe/Stockholm"])
def test_tz_aware_history_and_future_match_naive_utc_model_output(zone):
    history = pd.DataFrame({"date": pd.to_datetime(["2025-01-01T00:00", "2025-01-01T00:00"]).tz_localize("UTC"),
                            "store": ["a", "b"], "value": [1, 2], "sales": [10.0, 20.0]})
    future = pd.DataFrame({"date": pd.to_datetime(["2025-01-02T00:00", "2025-01-02T00:00"]).tz_localize("UTC"),
                           "store": ["b", "a"], "value": [3, 4], "sales": [888.0, 999.0]})
    history["date"], future["date"] = history["date"].dt.tz_convert(zone), future["date"].dt.tz_convert(zone)
    values = forecast_predictions(None, future, history, SCENARIO, model=NaiveForecaster())
    np.testing.assert_array_equal(values, [12.0, 13.0])


def test_naive_inputs_are_unchanged():
    history = pd.DataFrame({"date": ["2025-01-01"], "store": ["a"], "value": [1], "sales": [10.0]})
    future = pd.DataFrame({"date": ["2025-01-02"], "store": ["a"], "value": [2], "sales": [0.0]})
    np.testing.assert_array_equal(forecast_predictions(None, future, history, SCENARIO, model=NaiveForecaster()), [11.0])
