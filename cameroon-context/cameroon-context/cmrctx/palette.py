"""Colour roles for every figure, in one place.

Follows a design-system-agnostic rule set: sequential encodings are a single
hue light->dark, categorical hues are assigned in a fixed order and never
cycled, and status colours are reserved.

To retarget this to your own brand, substitute the hex values here and change
nothing else.
"""
from __future__ import annotations

from matplotlib.colors import LinearSegmentedColormap

# --- surfaces and ink -----------------------------------------------------
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
INK_MUTED = "#8a8982"
GRID = "#e4e3de"

# --- categorical, fixed order, never cycled -------------------------------
# Charts using the all-pairs case (scatter, choropleth) cap at the first three
# slots, which are the ones that validate against every pair in both modes.
CATEGORICAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
               "#e87ba4", "#008300", "#6250d6", "#e34948"]

# --- sequential: one hue, light -> dark -----------------------------------
BLUE_STEPS = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec",
              "#5598e7", "#3987e5", "#2a78d6", "#256abf", "#1c5cab",
              "#184f95", "#104281", "#0d366b"]
ORANGE_STEPS = ["#fde3d5", "#fbcbb2", "#f8b18d", "#f5966a", "#f17c4b",
               "#eb6834", "#d95926", "#c04d1f", "#a5411a", "#8a3514",
               "#6f2a10"]
GREY_STEPS = ["#f4f3ef", "#e4e3de", "#cbcac3", "#aeada6", "#8a8982",
              "#6b6a64", "#4c4b47", "#2e2d2b"]

SEQ_BLUE = LinearSegmentedColormap.from_list("seq_blue", BLUE_STEPS)
SEQ_ORANGE = LinearSegmentedColormap.from_list("seq_orange", ORANGE_STEPS)
SEQ_GREY = LinearSegmentedColormap.from_list("seq_grey", GREY_STEPS)

# --- water ----------------------------------------------------------------
WATER_LINE = "#3987e5"
WATER_FILL = "#9ec5f4"

# --- markets --------------------------------------------------------------
MARKET = "#e34948"
MARKET_EDGE = SURFACE

# --- IPC acute food insecurity phases -------------------------------------
# These are the OFFICIAL IPC/CH phase colours, not a choice. The IPC scale is a
# published international standard and practitioners read the colour directly;
# substituting a generic ramp would make the map say something different to its
# intended audience. Keep them, and keep the phase number in the label so the
# encoding is never colour-alone.
IPC_PHASE = {
    1: "#cdfacd",   # Minimal
    2: "#fae61e",   # Stressed
    3: "#e67800",   # Crisis
    4: "#c80000",   # Emergency
    5: "#640000",   # Famine
}
IPC_LABEL = {
    1: "1 Minimal", 2: "2 Stressed", 3: "3 Crisis",
    4: "4 Emergency", 5: "5 Famine",
}


def mpl_style() -> dict:
    """Recessive grid and axes, text in ink tokens. Pass to plt.rcParams.update."""
    return {
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK_2,
        "axes.titlecolor": INK,
        "axes.titlesize": 12,
        "axes.titleweight": "normal",
        "axes.labelsize": 9.5,
        "axes.grid": True,
        "axes.axisbelow": True,
        "grid.color": GRID,
        "grid.linewidth": 0.7,
        "xtick.color": INK_MUTED,
        "ytick.color": INK_MUTED,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.frameon": False,
        "legend.fontsize": 8.5,
        "text.color": INK,
        "font.size": 10,
        "figure.dpi": 110,
        "lines.linewidth": 2.0,
        "lines.markersize": 5,
    }
