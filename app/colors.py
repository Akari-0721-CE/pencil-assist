"""Color math + Prismacolor 150 data access."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA_PATH = Path(__file__).resolve().parent / "data" / "prismacolor_150.json"

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def parse_hex(text: str) -> tuple[int, int, int] | None:
    m = _HEX_RE.match(text.strip())
    if not m:
        return None
    v = m.group(1)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def rgb_to_hex(rgb) -> str:
    r, g, b = (max(0, min(255, int(round(float(c))))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _srgb_to_linear(values: np.ndarray) -> np.ndarray:
    v = values / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


_M_RGB_TO_XYZ = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ]
)
_D65 = np.array([0.95047, 1.0, 1.08883])


def srgb_to_lab(rgb) -> np.ndarray:
    """Convert sRGB (0..255) array of shape (..., 3) to CIELAB (D65)."""
    arr = np.asarray(rgb, dtype=np.float64)
    lin = _srgb_to_linear(arr)
    xyz = lin @ _M_RGB_TO_XYZ.T / _D65
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0
    f = np.where(xyz > eps, np.cbrt(np.maximum(xyz, 0.0)), (kappa * xyz + 16.0) / 116.0)
    L = 116.0 * f[..., 1] - 16.0
    a = 500.0 * (f[..., 0] - f[..., 1])
    b = 200.0 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def delta_e_2000(lab1, lab2) -> np.ndarray:
    """Vectorized CIEDE2000 color difference. Inputs broadcast as (..., 3)."""
    p1 = np.asarray(lab1, dtype=np.float64)
    p2 = np.asarray(lab2, dtype=np.float64)
    L1, a1, b1 = p1[..., 0], p1[..., 1], p1[..., 2]
    L2, a2, b2 = p2[..., 0], p2[..., 1], p2[..., 2]

    C1 = np.hypot(a1, b1)
    C2 = np.hypot(a2, b2)
    Cbar = (C1 + C2) / 2.0
    G = 0.5 * (1.0 - np.sqrt(Cbar**7 / (Cbar**7 + 25.0**7)))
    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = np.hypot(a1p, b1)
    C2p = np.hypot(a2p, b2)

    h1p = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2p = np.degrees(np.arctan2(b2, a2p)) % 360.0
    h1p = np.where((a1p == 0) & (b1 == 0), 0.0, h1p)
    h2p = np.where((a2p == 0) & (b2 == 0), 0.0, h2p)

    dLp = L2 - L1
    dCp = C2p - C1p

    dh = h2p - h1p
    dhp = np.where(dh > 180.0, dh - 360.0, np.where(dh < -180.0, dh + 360.0, dh))
    dhp = np.where(C1p * C2p == 0, 0.0, dhp)
    dHp = 2.0 * np.sqrt(C1p * C2p) * np.sin(np.radians(dhp / 2.0))

    Lbarp = (L1 + L2) / 2.0
    Cbarp = (C1p + C2p) / 2.0
    hsum = h1p + h2p
    hdiff = np.abs(h1p - h2p)
    hbarp = np.where(
        C1p * C2p == 0,
        hsum,
        np.where(
            hdiff <= 180.0,
            hsum / 2.0,
            np.where(hsum < 360.0, (hsum + 360.0) / 2.0, (hsum - 360.0) / 2.0),
        ),
    )

    T = (
        1.0
        - 0.17 * np.cos(np.radians(hbarp - 30.0))
        + 0.24 * np.cos(np.radians(2.0 * hbarp))
        + 0.32 * np.cos(np.radians(3.0 * hbarp + 6.0))
        - 0.20 * np.cos(np.radians(4.0 * hbarp - 63.0))
    )
    dtheta = 30.0 * np.exp(-(((hbarp - 275.0) / 25.0) ** 2))
    RC = 2.0 * np.sqrt(Cbarp**7 / (Cbarp**7 + 25.0**7))
    Lm = Lbarp - 50.0
    SL = 1.0 + 0.015 * Lm**2 / np.sqrt(20.0 + Lm**2)
    SC = 1.0 + 0.045 * Cbarp
    SH = 1.0 + 0.015 * Cbarp * T
    RT = -np.sin(np.radians(2.0 * dtheta)) * RC

    tL = dLp / SL
    tC = dCp / SC
    tH = dHp / SH
    return np.sqrt(tL**2 + tC**2 + tH**2 + RT * tC * tH)


@dataclass(frozen=True)
class PencilColor:
    code: str
    num: int
    name: str
    hex: str
    rgb: tuple[int, int, int]

    @property
    def lab(self) -> np.ndarray:
        return srgb_to_lab(np.array(self.rgb, dtype=np.float64))


@lru_cache(maxsize=1)
def load_cards() -> tuple[PencilColor, ...]:
    raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    cards = []
    for item in raw:
        rgb = parse_hex(item["hex"])
        if rgb is None:
            raise ValueError(f"bad hex in data: {item}")
        cards.append(PencilColor(item["code"], int(item["num"]), item["name"], item["hex"].upper(), rgb))
    return tuple(cards)


@lru_cache(maxsize=4)
def _cards_lab() -> np.ndarray:
    return srgb_to_lab(np.array([c.rgb for c in load_cards()], dtype=np.float64))


def find_nearest(rgb, count: int = 8) -> list[tuple[PencilColor, float]]:
    cards = load_cards()
    target_lab = srgb_to_lab(np.asarray(rgb, dtype=np.float64))
    dists = delta_e_2000(_cards_lab(), target_lab)
    order = np.argsort(dists)[:count]
    return [(cards[int(i)], float(dists[int(i)])) for i in order]


def match_nearest(rgb) -> tuple[PencilColor, float]:
    return find_nearest(rgb, count=1)[0]
