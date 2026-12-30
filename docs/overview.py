# /// script
# dependencies = ["matplotlib==3.10.3"]
# ///
"""Draws overview.png, the picture in the README: uv run docs/overview.py"""
import pathlib

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

INK, SOFT, PAPER = "#1f2933", "#52606d", "#ffffff"
RADIO, OURS, OTHER = "#e8f1fb", "#cfe3f8", "#f1f3f5"
MAVLINK = "#c2255c"
WIDTH, HEIGHT = 14.6, 4.75

plt.rcParams["font.family"] = "DejaVu Sans"
fig, ax = plt.subplots(figsize=(WIDTH, HEIGHT), dpi=150, facecolor=PAPER)
ax.set(xlim=(0, WIDTH), ylim=(0, HEIGHT), position=(0, 0, 1, 1))
ax.axis("off")


def box(x, y, w, h, fill, edge=SOFT, style="-", z=2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.15", fc=fill, ec=edge, lw=1.5, ls=style, zorder=z))


def part(x, w, name, *lines, fill=OTHER, y=2.1, h=1.5):
    box(x, y, w, h, fill)
    ax.text(x + w / 2, y + h - 0.42, name, ha="center", va="center", size=14, weight="bold", color=INK, zorder=3)
    for i, line in enumerate(lines):
        ax.text(x + w / 2, y + h - 0.82 - i * 0.32, line, ha="center", va="center", size=11, color=SOFT, zorder=3)


def link(x1, x2, *label, y=2.85, at=None, color=INK, size=10.5, weight="normal", lw=1.8):
    ax.annotate("", (x2, y), (x1, y), arrowprops=dict(arrowstyle="<->", color=color, lw=lw, shrinkA=2, shrinkB=2), zorder=3)
    for i, line in enumerate(reversed(label)):
        ax.text(at or (x1 + x2) / 2, y + 0.2 + i * 0.27, line, ha="center", va="center", size=size, weight=weight, color=color, zorder=3)


box(3.0, 1.75, 7.75, 2.75, RADIO, "#3b7dc4", "--", z=1)
ax.text(6.875, 4.15, "stands in for the telemetry radio", ha="center", va="center", size=13, color="#1d4f86", zorder=3)

part(0.15, 1.9, "DJI Mini 4 Pro", "aircraft")
part(3.25, 1.5, "DJI RC-N2", "remote", "controller")
part(5.45, 1.85, "Phone", "app in android/", "(DJI MSDK V5)", fill=OURS)
part(8.2, 2.3, "Computer", "this bridge,", "in src/", fill=OURS)
part(12.35, 2.0, "Ground station", "QGroundControl or", "your own program")
link(2.05, 3.25, "DJI's", "radio", at=2.5)
link(4.75, 5.45, "USB")
link(7.3, 8.2, "Wi-Fi")
link(10.5, 12.35, "MAVLink 2", at=11.55, color=MAVLINK, size=15, weight="bold", lw=3)
ax.text(11.55, 2.6, "over UDP", ha="center", va="center", size=10.5, color=MAVLINK, zorder=3)

part(2.55, 2.9, "Safety pilot", "watches, can take over any time", fill="#fdf0d5", y=0.25, h=1.05)
ax.annotate("", (4.0, 2.1), (4.0, 1.3), arrowprops=dict(arrowstyle="->", color="#a35c00", lw=2.2, shrinkA=2, shrinkB=2), zorder=3)
ax.text(4.12, 1.53, "holds", ha="left", va="center", size=11, color="#a35c00", zorder=3)

fig.savefig(pathlib.Path(__file__).with_name("overview.png"), facecolor=PAPER)
