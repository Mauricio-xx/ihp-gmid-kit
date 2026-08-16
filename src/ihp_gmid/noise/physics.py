"""Named gm/ID noise identities.

PSP / ngspice store white and flicker drain-current PSDs at the
characterization width. Everything else is derived here so a later
topology cannot invent its own 4kT or 1/(WL) Kf.

Convention (Jespers/Murmann, pygmid):
    STH = sid   (A^2/Hz, white)
    SFL = sfl   (A^2/Hz at 1 Hz)
    Sid(f) = STH + SFL / f^EF
    gamma  = STH / (4 kT gm)
    f_co   = SFL / STH          (requires EF = 1)
    Svg(f) = Sid(f) / gm^2
"""

from __future__ import annotations

import numpy as np

K_B = 1.380649e-23
DEFAULT_TEMPERATURE_C = 27.0
DEFAULT_EF = 1.0
MIN_GM_S = 1e-15
MIN_ID_A = 1e-15


def celsius_to_kelvin(temperature_c: float) -> float:
    return float(temperature_c) + 273.15


def kelvin_from_lut(lookup: dict, default_c: float = DEFAULT_TEMPERATURE_C) -> float:
    """Read T from a mosplot npz dict. Old tables have no key; assume 27 C."""
    if "temperature_k" in lookup:
        return float(lookup["temperature_k"])
    if "temperature_c" in lookup:
        return celsius_to_kelvin(lookup["temperature_c"])
    for key in lookup:
        block = lookup[key]
        if isinstance(block, dict) and "temperature_k" in block:
            return float(block["temperature_k"])
        if isinstance(block, dict) and "temperature_c" in block:
            return celsius_to_kelvin(block["temperature_c"])
    return celsius_to_kelvin(default_c)


def _as_array(*values):
    arrays = [np.asarray(v, dtype=float) for v in values]
    return arrays if len(arrays) > 1 else arrays[0]


def _mask_small(gm, drain_current=None):
    gm = np.asarray(gm, dtype=float)
    ok = np.isfinite(gm) & (gm > MIN_GM_S)
    if drain_current is not None:
        ident = np.asarray(drain_current, dtype=float)
        ok &= np.isfinite(ident) & (np.abs(ident) > MIN_ID_A)
    return ok


def gamma(sid, gm, temperature_k, drain_current=None):
    """Thermal excess factor: sid / (4 kT gm). Dimensionless."""
    sid, gm = _as_array(sid, gm)
    with np.errstate(divide="ignore", invalid="ignore"):
        value = sid / (4.0 * K_B * float(temperature_k) * gm)
    value = np.asarray(value, dtype=float)
    value[~_mask_small(gm, drain_current)] = np.nan
    value[~np.isfinite(value)] = np.nan
    return value


def flicker_corner(sfl, sid, ef: float = DEFAULT_EF):
    """f_co such that STH = SFL / f_co^EF. For EF=1 this is SFL/STH."""
    sfl, sid = _as_array(sfl, sid)
    with np.errstate(divide="ignore", invalid="ignore"):
        if abs(float(ef) - 1.0) < 1e-12:
            value = sfl / sid
        else:
            value = (sfl / sid) ** (1.0 / float(ef))
    value = np.asarray(value, dtype=float)
    bad = ~(np.isfinite(sid) & (sid > 0) & np.isfinite(sfl) & (sfl >= 0))
    value[bad] = np.nan
    return value


def sid_density(sid, sfl, frequency, ef: float = DEFAULT_EF):
    """Sid(f) = sid + sfl / f^EF  (A^2/Hz)."""
    sid, sfl = _as_array(sid, sfl)
    freq = np.asarray(frequency, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        value = sid + sfl / np.power(freq, float(ef))
    value = np.asarray(value, dtype=float)
    value[~np.isfinite(value)] = np.nan
    return value


def svg_density(sid, sfl, gm, frequency, ef: float = DEFAULT_EF):
    """Input-referred voltage PSD of a single transconductor (V^2/Hz)."""
    sid_f = sid_density(sid, sfl, frequency, ef=ef)
    gm = np.asarray(gm, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        value = sid_f / (gm * gm)
    value = np.asarray(value, dtype=float)
    value[~_mask_small(gm)] = np.nan
    return value


def svg_thermal(sid, gm):
    """White input-referred density (V^2/Hz)."""
    sid, gm = _as_array(sid, gm)
    with np.errstate(divide="ignore", invalid="ignore"):
        value = sid / (gm * gm)
    value = np.asarray(value, dtype=float)
    value[~_mask_small(gm)] = np.nan
    return value


def scale_current_psd(psd, width, width_ref):
    """STH and SFL scale with W at fixed L and inversion (fat device)."""
    width = float(width)
    width_ref = float(width_ref)
    if width_ref <= 0:
        raise ValueError("width_ref must be positive")
    return np.asarray(psd, dtype=float) * (width / width_ref)


def scale_gm(gm, width, width_ref):
    return scale_current_psd(gm, width, width_ref)


def first_order_noise_bw(f3db: float) -> float:
    """Bn = (pi/2) f_{-3dB} for a single real pole."""
    return 0.5 * np.pi * float(f3db)


def integrate_svg(sid, sfl, gm, f_lo, f_hi, ef: float = DEFAULT_EF) -> float:
    """Closed-form integral of Svg(f) from f_lo to f_hi (V^2).

    White: sid/gm^2 * (f_hi - f_lo)
    Flicker, EF=1: (sfl/gm^2) * ln(f_hi/f_lo)
    """
    gm = float(np.asarray(gm).reshape(-1)[0])
    sid = float(np.asarray(sid).reshape(-1)[0])
    sfl = float(np.asarray(sfl).reshape(-1)[0])
    if gm <= MIN_GM_S or f_hi <= f_lo or f_lo <= 0:
        return float("nan")
    white = (sid / (gm * gm)) * (f_hi - f_lo)
    if abs(float(ef) - 1.0) < 1e-12:
        flicker = (sfl / (gm * gm)) * np.log(f_hi / f_lo)
    else:
        expo = 1.0 - float(ef)
        flicker = (sfl / (gm * gm)) * (f_hi**expo - f_lo**expo) / expo
    return float(white + flicker)


def gm_for_thermal_density(svg_spec, gamma_value, temperature_k, nef: float = 1.0) -> float:
    """gm such that 4 kT gamma NEF / gm = Svg_spec."""
    svg_spec = float(svg_spec)
    if svg_spec <= 0:
        raise ValueError("svg_spec must be positive (V^2/Hz)")
    return (4.0 * K_B * float(temperature_k) * float(gamma_value) * float(nef)) / svg_spec


def gm_for_thermal_rms(vn_rms, gamma_value, temperature_k, noise_bw, nef: float = 1.0) -> float:
    """gm such that Svg_th * Bn = vn_rms^2."""
    vn_rms = float(vn_rms)
    noise_bw = float(noise_bw)
    if vn_rms <= 0 or noise_bw <= 0:
        raise ValueError("vn_rms and noise_bw must be positive")
    svg_spec = (vn_rms * vn_rms) / noise_bw
    return gm_for_thermal_density(svg_spec, gamma_value, temperature_k, nef=nef)
