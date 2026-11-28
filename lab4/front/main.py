import sys
import time
import traceback
from collections.abc import Callable

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6 import QtCore, QtWidgets

import config
from analytics_engine import TukeyStatistics, compute_tukey_statistics, rolling_median, rolling_tukey_fences
from consumer_worker import KafkaStreamWorker, StreamSnapshot

SnapshotProvider = Callable[[], StreamSnapshot]

DATA_STALE_AFTER_SECONDS = 3.0
RATE_MEASUREMENT_WINDOW_SECONDS = 5.0

FIGURE_BACKGROUND = "#1c1e24"
AXES_BACKGROUND = "#23262f"
MUTED_TEXT_COLOR = "#9aa0ae"
PLOT_TEXT_COLOR = "#e8eaf0"
GRID_COLOR = "#3a3f4c"
RAW_SIGNAL_COLOR = "#7aa7ff"
MEDIAN_CURVE_COLOR = "#ffc857"
CORRIDOR_COLOR = "#56c271"
OUTLIER_COLOR = "#ef5466"

STATUS_COLOR_CONNECTED = "#2e9e5b"
STATUS_COLOR_WAITING = "#c8a23a"
STATUS_COLOR_ERROR = "#c0392b"

METRIC_CARDS: list[tuple[str, str]] = [
    ("current_value", "Текущее значение"),
    ("median", "Медиана Q2 (сглаженное)"),
    ("q1", "Квартиль Q1 (25%)"),
    ("q3", "Квартиль Q3 (75%)"),
    ("iqr", "IQR (Q3 - Q1)"),
    ("lower_fence", "Нижняя граница Тьюки"),
    ("upper_fence", "Верхняя граница Тьюки"),
    ("outlier_count", "Выбросов в окне"),
    ("buffer_size", "Точек в буфере"),
]

WINDOW_STYLESHEET = """
QMainWindow { background-color: #1c1e24; }

QLabel { color: #e8eaf0; }
QLabel#AlertBadge[state="normal"] { background-color: #2e9e5b; }
QLabel#AlertBadge[state="anomaly"] { background-color: #c0392b; }
QLabel#AlertBadge[state="collecting"] { background-color: #3a3f4c; }
QLabel#AlertBadge[state="error"] { background-color: #b3541e; }

QFrame#HeaderPanel, QFrame#MetricCard { background-color: #262932; }
"""


class MetricsDashboardWindow(QtWidgets.QMainWindow):
    def __init__(self, snapshot_provider: SnapshotProvider) -> None:
        super().__init__()
        self._snapshot_provider = snapshot_provider
        self._metric_value_labels: dict[str, QtWidgets.QLabel] = {}
        self._connection_status_label: QtWidgets.QLabel | None = None
        self._alert_badge: QtWidgets.QLabel | None = None
        self._header_value_labels: dict[str, QtWidgets.QLabel] = {}
        self.setWindowTitle("Лабораторная 4 · Вариант 6 · Робастный анализ по Тьюки (IQR)")
        self.resize(1280, 760)
        self.setMinimumSize(1020, 620)
        self._setup_user_interface()
        self._refresh_timer = QtCore.QTimer(self)
        self._refresh_timer.setInterval(config.UI_REFRESH_INTERVAL_MS)
        self._refresh_timer.timeout.connect(self.refresh_now)
        self._refresh_timer.start()

    def refresh_now(self) -> None:
        try:
            self._apply_snapshot(self._snapshot_provider())
        except Exception:
            traceback.print_exc()

    def _setup_user_interface(self) -> None:
        self.setStyleSheet(WINDOW_STYLESHEET)
        root_layout = QtWidgets.QVBoxLayout()
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)
        root_layout.addWidget(self._build_header_panel())
        content_row = QtWidgets.QHBoxLayout()
        content_row.setSpacing(12)
        self._build_plot_canvas()
        content_row.addWidget(self._canvas, stretch=1)
        content_row.addWidget(self._build_metrics_panel())
        root_layout.addLayout(content_row, stretch=1)
        root_widget = QtWidgets.QWidget()
        root_widget.setLayout(root_layout)
        self.setCentralWidget(root_widget)

    def _build_header_panel(self) -> QtWidgets.QFrame:
        header_grid = QtWidgets.QGridLayout()
        header_grid.setHorizontalSpacing(28)
        header_grid.setVerticalSpacing(2)
        header_cells = [
            ("status", "Статус"),
            ("broker", "Брокер"),
            ("topic", "Топик"),
            ("group", "Группа"),
            ("window", "Окно W"),
            ("latency", "Задержка"),
            ("rate", "Частота потока"),
        ]
        for cell_index, (cell_key, caption) in enumerate(header_cells):
            row, column = divmod(cell_index, 4)
            caption_label = QtWidgets.QLabel(caption)
            caption_label.setObjectName("HeaderCaption")
            if cell_key == "status":
                value_label = QtWidgets.QLabel("ПОДКЛЮЧЕНИЕ…")
            else:
                value_label = QtWidgets.QLabel()
            value_label.setObjectName("HeaderValue")
            self._header_value_labels[cell_key] = value_label
            header_grid.addWidget(caption_label, row * 2, column)
            header_grid.addWidget(value_label, row * 2 + 1, column)
        self._header_value_labels["broker"].setText(", ".join(config.BOOTSTRAP_SERVERS))
        self._header_value_labels["topic"].setText(config.TOPIC_NAME)
        self._header_value_labels["group"].setText(config.CONSUMER_GROUP_ID)
        self._header_value_labels["window"].setText(f"W = {config.SLIDING_WINDOW_SIZE}")
        self._connection_status_label = self._header_value_labels["status"]
        header_panel = QtWidgets.QFrame()
        header_panel.setObjectName("HeaderPanel")
        header_layout = QtWidgets.QVBoxLayout(header_panel)
        header_layout.setContentsMargins(16, 10, 16, 10)
        header_layout.addLayout(header_grid)
        return header_panel

    def _build_plot_canvas(self) -> None:
        with plt.style.context("dark_background"):
            figure = Figure(figsize=(9, 6), dpi=100, constrained_layout=True)
            gridspec = figure.add_gridspec(1, 2, width_ratios=[5, 1.2])
            self._series_axes = figure.add_subplot(gridspec[0, 0])
            self._boxplot_axes = figure.add_subplot(gridspec[0, 1], sharey=self._series_axes)
        figure.patch.set_facecolor(FIGURE_BACKGROUND)
        for axes in (self._series_axes, self._boxplot_axes):
            axes.set_facecolor(AXES_BACKGROUND)
            axes.grid(color=GRID_COLOR, alpha=0.55, linewidth=0.6)
            axes.tick_params(colors=MUTED_TEXT_COLOR, labelsize=9)
            for spine in axes.spines.values():
                spine.set_color(GRID_COLOR)
        self._figure = figure
        self._canvas = FigureCanvasQTAgg(figure)

    def _build_metrics_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        panel.setFixedWidth(320)
        panel_layout = QtWidgets.QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(8)
        self._alert_badge = QtWidgets.QLabel("НАКОПЛЕНИЕ ДАННЫХ")
        self._alert_badge.setObjectName("AlertBadge")
        self._alert_badge.setProperty("state", "collecting")
        self._alert_badge.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        panel_layout.addWidget(self._alert_badge)
        for card_key, card_title in METRIC_CARDS:
            panel_layout.addWidget(self._build_metric_card(card_key, card_title))
        panel_layout.addStretch(1)
        return panel

    def _build_metric_card(self, card_key: str, card_title: str) -> QtWidgets.QFrame:
        title_label = QtWidgets.QLabel(card_title)
        title_label.setObjectName("CardTitle")
        value_label = QtWidgets.QLabel("—")
        value_label.setObjectName("CardValue")
        self._metric_value_labels[card_key] = value_label
        card = QtWidgets.QFrame()
        card.setObjectName("MetricCard")
        card_layout = QtWidgets.QVBoxLayout(card)
        card_layout.setContentsMargins(12, 8, 12, 8)
        card_layout.setSpacing(2)
        card_layout.addWidget(title_label)
        card_layout.addWidget(value_label)
        return card

    def _apply_snapshot(self, snapshot: StreamSnapshot) -> None:
        points = snapshot.points[-config.PLOT_HISTORY_SIZE:]
        timestamps = np.array([point.source_timestamp for point in points])
        values = np.array([point.value for point in points])
        window_size = config.SLIDING_WINDOW_SIZE
        statistics = (
            compute_tukey_statistics(values[-window_size:])
            if values.size >= window_size
            else None
        )
        self._update_connection_status(snapshot, values)
        self._update_header_metrics(snapshot, timestamps)
        self._update_metric_cards(snapshot, values, statistics)
        self._update_alert_badge(snapshot, values, statistics)
        if values.size == 0:
            self._redraw_waiting_placeholder()
        else:
            relative_seconds = timestamps - timestamps[-1]
            median_curve = rolling_median(values, window_size)
            lower_fences, upper_fences = rolling_tukey_fences(values, window_size)
            outlier_mask = (values < lower_fences) | (values > upper_fences)
            self._redraw_timeline(relative_seconds, values, median_curve, lower_fences, upper_fences, outlier_mask)
            self._redraw_boxplot(values[-window_size:] if statistics is not None else None)
        self._canvas.draw_idle()

    def _update_connection_status(self, snapshot: StreamSnapshot, values: np.ndarray) -> None:
        if snapshot.connection_error is not None:
            status_color = STATUS_COLOR_ERROR
            status_text = f"ОТКЛЮЧЕНО ({snapshot.connection_error[:48]})"
        elif snapshot.seconds_since_last_message is None:
            status_color = STATUS_COLOR_WAITING
            status_text = "ПОДКЛЮЧЕНИЕ…"
        elif snapshot.seconds_since_last_message <= DATA_STALE_AFTER_SECONDS:
            status_color = STATUS_COLOR_CONNECTED
            status_text = "ПОДКЛЮЧЕНО"
        else:
            status_color = STATUS_COLOR_WAITING
            status_text = "ОЖИДАНИЕ ДАННЫХ"
        self._connection_status_label.setText(f'<span style="color:{status_color}">●</span> {status_text}')

    def _update_header_metrics(self, snapshot: StreamSnapshot, timestamps: np.ndarray) -> None:
        if snapshot.latency_samples_ms:
            median_latency_ms = float(np.median(snapshot.latency_samples_ms))
            self._header_value_labels["latency"].setText(f"{median_latency_ms:.0f} мс")
        else:
            self._header_value_labels["latency"].setText("—")
        current_time = time.time()
        recent_count = int(np.count_nonzero(current_time - timestamps <= RATE_MEASUREMENT_WINDOW_SECONDS))
        messages_per_second = recent_count / RATE_MEASUREMENT_WINDOW_SECONDS
        self._header_value_labels["rate"].setText(f"{messages_per_second:.1f} сообщ/с")

    def _update_metric_cards(
        self, snapshot: StreamSnapshot, values: np.ndarray, statistics: TukeyStatistics | None
    ) -> None:
        labels = self._metric_value_labels
        labels["current_value"].setText(f"{values[-1]:.2f}" if values.size else "—")
        labels["buffer_size"].setText(str(len(snapshot.points)))
        if statistics is None:
            empty_metrics = ("median", "q1", "q3", "iqr", "lower_fence", "upper_fence", "outlier_count")
            for metric_key in empty_metrics:
                labels[metric_key].setText("—")
            return
        labels["median"].setText(f"{statistics.median:.2f}")
        labels["q1"].setText(f"{statistics.first_quartile:.2f}")
        labels["q3"].setText(f"{statistics.third_quartile:.2f}")
        labels["iqr"].setText(f"{statistics.interquartile_range:.2f}")
        labels["lower_fence"].setText(f"{statistics.lower_fence:.2f}")
        labels["upper_fence"].setText(f"{statistics.upper_fence:.2f}")
        labels["outlier_count"].setText(str(statistics.outlier_count))

    def _update_alert_badge(
        self, snapshot: StreamSnapshot, values: np.ndarray, statistics: TukeyStatistics | None
    ) -> None:
        if snapshot.connection_error is not None:
            badge_state, badge_text = "error", "ОШИБКА СОЕДИНЕНИЯ"
        elif statistics is None:
            badge_state = "collecting"
            badge_text = f"НАКОПЛЕНИЕ ДАННЫХ · {values.size}/{config.SLIDING_WINDOW_SIZE}"
        elif bool(statistics.outlier_mask[-1]):
            badge_state, badge_text = "anomaly", "АНОМАЛИЯ · ВЫХОД ЗА ГРАНИЦЫ ТЬЮКИ"
        else:
            badge_state, badge_text = "normal", "НОРМА"
        self._alert_badge.setText(badge_text)
        self._alert_badge.setProperty("state", badge_state)
        self._alert_badge.style().unpolish(self._alert_badge)
        self._alert_badge.style().polish(self._alert_badge)

    def _redraw_waiting_placeholder(self) -> None:
        self._series_axes.clear()
        self._boxplot_axes.clear()
        self._series_axes.set_xticks([])
        self._series_axes.set_yticks([])
        self._series_axes.text(
            0.5, 0.5, "Ожидание данных из Kafka…", ha="center", va="center",
            transform=self._series_axes.transAxes, fontsize=13, color=MUTED_TEXT_COLOR,
        )
        self._boxplot_axes.set_xticks([])
        self._boxplot_axes.set_title(f"Окно W={config.SLIDING_WINDOW_SIZE}", fontsize=10, color=MUTED_TEXT_COLOR)

    def _redraw_timeline(
        self,
        relative_seconds: np.ndarray,
        values: np.ndarray,
        median_curve: np.ndarray,
        lower_fences: np.ndarray,
        upper_fences: np.ndarray,
        outlier_mask: np.ndarray,
    ) -> None:
        axes = self._series_axes
        axes.clear()
        axes.fill_between(
            relative_seconds, lower_fences, upper_fences,
            color=CORRIDOR_COLOR, alpha=0.16, linewidth=0, label="Коридор Тьюки (1.5·IQR)",
        )
        axes.plot(relative_seconds, values, color=RAW_SIGNAL_COLOR, linewidth=0.9, label="Сырой сигнал")
        axes.plot(
            relative_seconds, median_curve, color=MEDIAN_CURVE_COLOR, linewidth=2.0,
            label=f"Скользящая медиана (W={config.SLIDING_WINDOW_SIZE})",
        )
        if np.any(outlier_mask):
            axes.scatter(
                relative_seconds[outlier_mask], values[outlier_mask], s=42, color=OUTLIER_COLOR,
                edgecolors="white", linewidths=0.5, zorder=5, label="Выбросы",
            )
        axes.set_xlabel("Время, с (от последнего отсчёта)", color=PLOT_TEXT_COLOR)
        axes.set_ylabel("Значение", color=PLOT_TEXT_COLOR)
        legend_handles, legend_labels = axes.get_legend_handles_labels()
        self._figure.legends.clear()
        self._figure.legend(
            legend_handles, legend_labels, loc="outside upper center", ncols=4,
            frameon=False, fontsize=9, labelcolor=PLOT_TEXT_COLOR,
        )

    def _redraw_boxplot(self, window_samples: np.ndarray | None) -> None:
        axes = self._boxplot_axes
        axes.clear()
        axes.set_title(f"Окно W={config.SLIDING_WINDOW_SIZE}", fontsize=10, color=MUTED_TEXT_COLOR)
        axes.tick_params(labelleft=False, labelbottom=False)
        if window_samples is None:
            axes.set_xticks([])
            return
        axes.boxplot(
            window_samples,
            whis=1.5,
            patch_artist=True,
            widths=0.55,
            boxprops=dict(facecolor=CORRIDOR_COLOR, alpha=0.35, edgecolor=PLOT_TEXT_COLOR),
            medianprops=dict(color=MEDIAN_CURVE_COLOR, linewidth=2.0),
            whiskerprops=dict(color=PLOT_TEXT_COLOR, linewidth=1.0),
            capprops=dict(color=PLOT_TEXT_COLOR, linewidth=1.0),
            flierprops=dict(
                marker="o", markersize=5, markerfacecolor=OUTLIER_COLOR,
                markeredgecolor="white", markeredgewidth=0.5,
            ),
        )


def main() -> int:
    application = QtWidgets.QApplication(sys.argv)
    worker = KafkaStreamWorker(
        bootstrap_servers=config.BOOTSTRAP_SERVERS,
        topic=config.TOPIC_NAME,
        group_id=config.CONSUMER_GROUP_ID,
        value_field=config.VALUE_FIELD,
        buffer_size=config.CONSUMER_BUFFER_SIZE,
        latency_history_size=config.LATENCY_HISTORY_SIZE,
    )
    window = MetricsDashboardWindow(snapshot_provider=worker.get_snapshot)
    application.aboutToQuit.connect(worker.stop)
    worker.start()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
