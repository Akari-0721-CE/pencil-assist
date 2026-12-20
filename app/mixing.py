"""Wax colored-pencil layering model + stack search.

Pencil = absorption spectrum (Beer-Lambert in linear light) + wax body:

    K_i   = -ln(masstone_linear)                    per-channel absorption
    alpha = pressure (light / medium / heavy)
    filt  = under * exp(-alpha * tint_i * K_i)      staining / glaze layer
    out   = filt * (1 - alpha*body_i) + layer_i*(alpha*body_i)   wax body

- White has ~zero absorption and high body: it lightens while lowering chroma.
- Dark / saturated pencils tint strongly with little body, so a brown or darker
  same-hue underlayer shows through and darkens later glazes.
- Pencils are laid on white paper; metallic pencils are excluded from paths.

Parameters are priors derived from each color's Lab values (plus a few explicit
overrides for white / black / greys / metallics). They are empirical, not
pigment spectra - real results depend on paper, pressure and stroke.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .colors import PencilColor, delta_e_2000, load_cards, srgb_to_lab

PAPER_LIN = np.ones(3, dtype=np.float64)
PRESSURES: tuple[tuple[str, float], ...] = (("轻", 0.35), ("中", 0.60), ("重", 0.85))
LAYER_PENALTY = 0.25
EPS = 0.003


def srgb_to_linear(values) -> np.ndarray:
    v = np.asarray(values, dtype=np.float64) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(lin) -> np.ndarray:
    lin = np.clip(np.asarray(lin, dtype=np.float64), 0.0, 1.0)
    v = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * (lin ** (1.0 / 2.4)) - 0.055)
    return v * 255.0


@dataclass(frozen=True)
class PencilModel:
    card: PencilColor
    lin: np.ndarray
    absorption: np.ndarray
    tint: float
    body: float
    metallic: bool = False


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def build_models() -> list[PencilModel]:
    models = []
    for card in load_cards():
        lab = card.lab
        L, a, b = float(lab[0]), float(lab[1]), float(lab[2])
        Ln = _clamp(L / 100.0, 0.0, 1.0)
        C = float(np.hypot(a, b))
        lin = srgb_to_linear(np.array(card.rgb, dtype=np.float64))
        K = -np.log(np.clip(lin, EPS, 1.0))

        d = 1.0 - Ln
        tint = _clamp(0.25 + 0.55 * d + 0.45 * (C / 100.0) * (0.4 + 0.6 * d), 0.25, 1.0)
        body = _clamp(0.04 + 0.72 * (Ln ** 2.4) * (1.0 - 0.55 * min(1.0, C / 80.0)), 0.04, 0.72)
        metallic = False
        name = card.name
        if name == "White":
            body = 0.70
            tint = 0.10
        elif name == "Black":
            body = 0.45
            tint = 0.95
        elif "Grey" in name:
            body = _clamp(0.25 + 0.45 * Ln, 0.2, 0.72)
            tint = _clamp(0.30 + 0.70 * d, 0.25, 1.0)
        elif name in ("Metallic Gold", "Silver"):
            metallic = True
            tint = 0.0
            body = 0.5
        models.append(PencilModel(card, lin, K, tint, body, metallic))
    return models


def _layer(under_lin: np.ndarray, model: PencilModel, alpha: float) -> np.ndarray:
    filt = under_lin * np.exp(-alpha * model.tint * model.absorption)
    b = alpha * model.body
    return filt * (1.0 - b) + model.lin * b


def simulate_steps(step_models: list[tuple[PencilModel, float]]) -> tuple[np.ndarray, list[np.ndarray]]:
    cur = PAPER_LIN.copy()
    trail = []
    for model, alpha in step_models:
        cur = _layer(cur, model, alpha)
        trail.append(linear_to_srgb(cur))
    return linear_to_srgb(cur), trail


def _to_hex(srgb) -> str:
    r, g, b = (max(0, min(255, int(round(float(c))))) for c in srgb)
    return f"#{r:02X}{g:02X}{b:02X}"


@dataclass(frozen=True)
class StackStep:
    card: PencilColor
    pressure_name: str
    pressure_value: float


@dataclass(frozen=True)
class StackSuggestion:
    steps: tuple[StackStep, ...]
    result_rgb: tuple[int, int, int]
    result_hex: str
    delta_e: float
    score: float
    intermediate_hex: tuple[str, ...]


def search_stacks(
    target_rgb,
    max_layers: int = 3,
    min_layers: int = 2,
    beam: int = 96,
    top_n: int = 5,
) -> list[StackSuggestion]:
    models = [m for m in build_models() if not m.metallic]
    C = len(models)
    P = len(PRESSURES)
    lin_bank = np.stack([m.lin for m in models])
    K_bank = np.stack([m.absorption for m in models])
    tint = np.array([m.tint for m in models])
    body = np.array([m.body for m in models])
    p_vals = np.array([p[1] for p in PRESSURES])

    absorb = np.exp(-(tint[:, None, None] * p_vals[None, :, None]) * K_bank[:, None, :])  # (C,P,3)
    blend_b = body[:, None] * p_vals[None, :]  # (C,P)
    target_lab = srgb_to_lab(np.asarray(target_rgb, dtype=np.float64))

    states_rgb = PAPER_LIN[None, :].copy()
    states_seq: list[tuple[tuple[int, int], ...]] = [()]
    collected: list[tuple[float, tuple[tuple[int, int], ...], np.ndarray]] = []

    for depth in range(1, max_layers + 1):
        Kp = states_rgb.shape[0]
        filt = states_rgb[:, None, None, :] * absorb[None, :, :, :]
        out = filt * (1.0 - blend_b[None, :, :, None]) + lin_bank[None, :, None, :] * blend_b[None, :, :, None]
        srgb = linear_to_srgb(out.reshape(-1, 3))
        labs = srgb_to_lab(srgb)
        errs = delta_e_2000(labs, target_lab).reshape(Kp, C, P)

        # consecutive repeat of the same pencil adds nothing over pressure tiers
        for i, seq in enumerate(states_seq):
            if seq:
                errs[i, seq[-1][0], :] = np.inf

        flat_errs = errs.reshape(-1)
        order = np.argsort(flat_errs)
        order = order[np.isfinite(flat_errs[order])][:beam]
        if order.size == 0:
            break
        pk, pc, pp = np.unravel_index(order, errs.shape)
        new_rgb = out[pk, pc, pp]
        new_seq = []
        for idx, (pi, ci, qi) in enumerate(zip(pk.tolist(), pc.tolist(), pp.tolist())):
            seq = states_seq[pi] + ((ci, qi),)
            new_seq.append(seq)
            err = float(errs[pi, ci, qi])
            if depth >= min_layers and np.isfinite(err):
                collected.append((err, seq, new_rgb[idx]))
        states_rgb = new_rgb
        states_seq = new_seq

    collected.sort(key=lambda it: it[0] + LAYER_PENALTY * max(0, len(it[1]) - 2))
    results: list[StackSuggestion] = []
    accepted_seq: list[tuple[tuple[int, int], ...]] = []
    accepted_labs: list[np.ndarray] = []
    seen_seq: set[tuple[tuple[int, int], ...]] = set()
    per_first: dict[int, int] = {}
    for err, seq, _rgb in collected:
        if seq in seen_seq:
            continue
        seen_seq.add(seq)
        if any(len(a) < len(seq) and seq[: len(a)] == a for a in accepted_seq):
            continue
        first = seq[0][0]
        if per_first.get(first, 0) >= 2:
            continue
        steps = tuple(StackStep(models[ci].card, PRESSURES[qi][0], PRESSURES[qi][1]) for ci, qi in seq)
        model_steps = [(models[ci], PRESSURES[qi][1]) for ci, qi in seq]
        final_srgb, trail = simulate_steps(model_steps)
        final_int = tuple(int(max(0, min(255, round(float(c))))) for c in final_srgb)
        final_lab = srgb_to_lab(np.asarray(final_int, dtype=np.float64))
        if any(float(delta_e_2000(final_lab, other)) < 0.8 for other in accepted_labs):
            continue
        accepted_seq.append(seq)
        accepted_labs.append(final_lab)
        per_first[first] = per_first.get(first, 0) + 1
        depth = len(seq)
        results.append(
            StackSuggestion(
                steps=steps,
                result_rgb=final_int,
                result_hex=_to_hex(final_srgb),
                delta_e=err,
                score=err + LAYER_PENALTY * max(0, depth - 2),
                intermediate_hex=tuple(_to_hex(t) for t in trail),
            )
        )
        if len(results) >= top_n:
            break
    return results
