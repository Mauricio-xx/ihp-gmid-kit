"""Device-level noise lookup. Topology-agnostic."""

from __future__ import annotations

from typing import Optional

import numpy as np

from mosplot.plot import Expression, Mosfet

from . import physics
from .types import DeviceOperatingPoint


def _require_noise_keys(mos: Mosfet) -> None:
    names = set(mos.parameters)
    missing = {"sid", "sfl"} - names
    if missing:
        raise KeyError(
            "Lookup table has no {miss}. Regenerate with lookup_generator.py "
            "(sid/sfl are PSP operating-point parameters).".format(miss=sorted(missing))
        )


def attach_noise_expressions(mos: Mosfet, temperature_k: Optional[float] = None) -> Mosfet:
    """Add γ and f_co expressions on a Mosfet for charting."""
    _require_noise_keys(mos)
    if temperature_k is None:
        temperature_k = physics.kelvin_from_lut(mos.lookup_table)
    mos.sid_expression = Expression(variables=["sid"], label="$S_{id,\\mathrm{th}}\\ (\\mathrm{A}^2/\\mathrm{Hz})$")
    mos.sfl_expression = Expression(variables=["sfl"], label="$S_{fl}(1\\,\\mathrm{Hz})\\ (\\mathrm{A}^2/\\mathrm{Hz})$")
    mos.gamma_expression = Expression(
        variables=["sid", "gm", "id"],
        function=lambda sid, gm, ident: physics.gamma(sid, gm, temperature_k, ident),
        label=r"$\gamma$",
    )
    mos.fco_expression = Expression(
        variables=["sfl", "sid"],
        function=lambda sfl, sid: physics.flicker_corner(sfl, sid),
        label=r"$f_{\mathrm{co}}\ (\mathrm{Hz})$",
    )
    mos.svg_th_expression = Expression(
        variables=["sid", "gm"],
        function=physics.svg_thermal,
        label=r"$S_{vg,\mathrm{th}}\ (\mathrm{V}^2/\mathrm{Hz})$",
    )
    mos.temperature_k = float(temperature_k)
    return mos


class DeviceNoise:
    """Read STH/SFL from a Mosfet slice and scale to a design width."""

    def __init__(self, mos: Mosfet, temperature_k: Optional[float] = None, name: str = "M"):
        _require_noise_keys(mos)
        self.mos = attach_noise_expressions(mos, temperature_k)
        self.name = name
        self.width_ref = float(mos.width)
        self.temperature_k = float(mos.temperature_k)

    def from_raw(
        self,
        *,
        gm_ref: float,
        drain_current_ref: float,
        sid_ref: float,
        sfl_ref: float,
        width: float,
        length: float,
        name: Optional[str] = None,
    ) -> DeviceOperatingPoint:
        """Scale a table (or SPICE) point at width_ref to the design width."""
        gm = float(physics.scale_gm(gm_ref, width, self.width_ref))
        ident = float(physics.scale_current_psd(drain_current_ref, width, self.width_ref))
        sid = float(physics.scale_current_psd(sid_ref, width, self.width_ref))
        sfl = float(physics.scale_current_psd(sfl_ref, width, self.width_ref))
        gmid = gm / ident if ident > physics.MIN_ID_A else float("nan")
        return DeviceOperatingPoint(
            name=name or self.name,
            length=float(length),
            width=float(width),
            width_ref=self.width_ref,
            gm=gm,
            drain_current=ident,
            sid=sid,
            sfl=sfl,
            temperature_k=self.temperature_k,
            gmid=gmid,
        )

    def at_gmid(self, *, gmid: float, length: float, width: float, name: Optional[str] = None) -> DeviceOperatingPoint:
        """Interpolate sid/sfl/gm/id at (gm/ID, L) on the current VDS/VBS slice."""
        z = self.mos.interpolate(
            x_expression=self.mos.gmid_expression,
            x_value=float(gmid),
            y_expression=self.mos.length_expression,
            y_value=float(length),
            z_expression=[
                Expression(variables=["sid"]),
                Expression(variables=["sfl"]),
                Expression(variables=["gm"]),
                Expression(variables=["id"]),
            ],
        )
        sid_ref, sfl_ref, gm_ref, id_ref = (float(np.asarray(v).reshape(-1)[0]) for v in z)
        if not np.isfinite(gm_ref) or gm_ref <= 0:
            raise ValueError(
                f"No finite gm at gm/ID={gmid} L={length}. Check the VDS/VBS slice and inversion range."
            )
        return self.from_raw(
            gm_ref=gm_ref,
            drain_current_ref=abs(id_ref),
            sid_ref=sid_ref,
            sfl_ref=sfl_ref,
            width=width,
            length=length,
            name=name,
        )
