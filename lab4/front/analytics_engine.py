from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

FLOAT_ARRAY = NDArray[np.float64]
TUKEY_FENCE_COEFFICIENT = 1.5
QUARTILE_PROBABILITIES = (0.25, 0.5, 0.75)


@dataclass(frozen=True)
class TukeyStatistics:
    first_quartile: float
    median: float
    third_quartile: float
    interquartile_range: float
    lower_fence: float
    upper_fence: float
    outlier_mask: NDArray[np.bool_]

    @property
    def outlier_count(self) -> int:
        return int(np.count_nonzero(self.outlier_mask))


def _sliding_windows(samples: FLOAT_ARRAY, window_size: int) -> FLOAT_ARRAY:
    return np.lib.stride_tricks.sliding_window_view(samples, window_size)


def rolling_median(samples: FLOAT_ARRAY, window_size: int) -> FLOAT_ARRAY:
    window_count = len(samples) - window_size + 1
    if window_count <= 0:
        return np.full(len(samples), np.nan)
    medians_per_window = np.median(_sliding_windows(samples, window_size), axis=1)
    return np.concatenate([np.full(window_size - 1, np.nan), medians_per_window])


def rolling_tukey_fences(samples: FLOAT_ARRAY, window_size: int) -> tuple[FLOAT_ARRAY, FLOAT_ARRAY]:
    window_count = len(samples) - window_size + 1
    if window_count <= 0:
        nan_row = np.full(len(samples), np.nan)
        return nan_row, nan_row.copy()
    quartiles_per_window = np.quantile(
        _sliding_windows(samples, window_size), QUARTILE_PROBABILITIES, axis=1
    )
    first_quartiles = quartiles_per_window[0]
    third_quartiles = quartiles_per_window[2]
    half_range = TUKEY_FENCE_COEFFICIENT * (third_quartiles - first_quartiles)
    lower_fences = np.concatenate([np.full(window_size - 1, np.nan), first_quartiles - half_range])
    upper_fences = np.concatenate([np.full(window_size - 1, np.nan), third_quartiles + half_range])
    return lower_fences, upper_fences


def compute_tukey_statistics(window_samples: FLOAT_ARRAY) -> TukeyStatistics:
    first_quartile, median, third_quartile = np.quantile(window_samples, QUARTILE_PROBABILITIES)
    interquartile_range = third_quartile - first_quartile
    lower_fence = first_quartile - TUKEY_FENCE_COEFFICIENT * interquartile_range
    upper_fence = third_quartile + TUKEY_FENCE_COEFFICIENT * interquartile_range
    outlier_mask = (window_samples < lower_fence) | (window_samples > upper_fence)
    return TukeyStatistics(
        first_quartile=float(first_quartile),
        median=float(median),
        third_quartile=float(third_quartile),
        interquartile_range=float(interquartile_range),
        lower_fence=float(lower_fence),
        upper_fence=float(upper_fence),
        outlier_mask=outlier_mask,
    )
