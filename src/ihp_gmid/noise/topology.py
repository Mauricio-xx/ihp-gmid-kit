"""Topology noise from a list of device contributors.

Any analog block (CS, 5T, folded cascode, ...) is a named list of
DeviceOperatingPoint objects plus which one is the input transconductor.

Input-referred densities use the table PSDs, not a reconstructed 4kT:
    Svg(f) = sum_k (sid_k + sfl_k / f^EF) / gm_input^2

NEF is the hand-analysis form of the same thermal sum:
    NEF = sum_k (gamma_k gm_k) / (gamma_in gm_in)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence

import numpy as np

from . import physics
from .types import DeviceOperatingPoint


@dataclass
class TopologyNoise:
    contributors: List[DeviceOperatingPoint]
    input_name: str
    temperature_k: float
    ef: float = physics.DEFAULT_EF
    name: str = "topology"
    notes: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        names = [c.name for c in self.contributors]
        if self.input_name not in names:
            raise ValueError(f"input_name={self.input_name!r} not in {names}")
        if len(names) != len(set(names)):
            raise ValueError(f"duplicate contributor names: {names}")

    @property
    def input(self) -> DeviceOperatingPoint:
        for contrib in self.contributors:
            if contrib.name == self.input_name:
                return contrib
        raise KeyError(self.input_name)

    @property
    def nef(self) -> float:
        """Thermal noise excess relative to the input device alone."""
        inp = self.input
        denom = inp.gamma * inp.gm
        if not np.isfinite(denom) or denom <= 0:
            return float("nan")
        numer = sum(c.gamma * c.gm for c in self.contributors)
        return float(numer / denom)

    def sid_total(self, frequency: float) -> float:
        return float(
            sum(
                physics.sid_density(c.sid, c.sfl, frequency, ef=self.ef)
                for c in self.contributors
            )
        )

    def svg(self, frequency: float) -> float:
        gm = self.input.gm
        if gm <= physics.MIN_GM_S:
            return float("nan")
        return self.sid_total(frequency) / (gm * gm)

    @property
    def svg_th(self) -> float:
        gm = self.input.gm
        if gm <= physics.MIN_GM_S:
            return float("nan")
        return float(sum(c.sid for c in self.contributors) / (gm * gm))

    def vn_rms(self, f_lo: float, f_hi: float) -> float:
        """RMS input-referred noise over [f_lo, f_hi]."""
        gm = self.input.gm
        sid = sum(c.sid for c in self.contributors)
        sfl = sum(c.sfl for c in self.contributors)
        variance = physics.integrate_svg(sid, sfl, gm, f_lo, f_hi, ef=self.ef)
        return float(np.sqrt(variance))

    def vn_rms_thermal_first_order(self, f3db: float) -> float:
        return float(np.sqrt(self.svg_th * physics.first_order_noise_bw(f3db)))

    def gm_for_thermal_density(self, svg_spec: float) -> float:
        """Required input gm for a white Svg spec, current NEF and gamma."""
        return physics.gm_for_thermal_density(
            svg_spec, self.input.gamma, self.temperature_k, nef=self.nef
        )

    def gm_for_thermal_rms(self, vn_rms: float, f3db: float) -> float:
        return physics.gm_for_thermal_rms(
            vn_rms,
            self.input.gamma,
            self.temperature_k,
            physics.first_order_noise_bw(f3db),
            nef=self.nef,
        )

    def report(self, frequencies: Sequence[float] = (1.0, 1e3, 1e6)) -> dict:
        """Structured dump for logs and tutorials. Keep this the audit surface."""
        return {
            "name": self.name,
            "input": self.input_name,
            "temperature_k": self.temperature_k,
            "ef": self.ef,
            "nef": self.nef,
            "gm_input": self.input.gm,
            "gamma_input": self.input.gamma,
            "fco_input": self.input.fco,
            "svg_th": self.svg_th,
            "svg": {f: self.svg(f) for f in frequencies},
            "contributors": [
                {
                    "name": c.name,
                    "L": c.length,
                    "W": c.width,
                    "gm": c.gm,
                    "gmid": c.gmid,
                    "gamma": c.gamma,
                    "sid": c.sid,
                    "sfl": c.sfl,
                    "fco": c.fco,
                }
                for c in self.contributors
            ],
            "notes": list(self.notes),
        }


def assemble(
    contributors: Iterable[DeviceOperatingPoint],
    input_name: str,
    *,
    name: str = "topology",
    notes: Optional[List[str]] = None,
) -> TopologyNoise:
    contribs = list(contributors)
    if not contribs:
        raise ValueError("need at least one contributor")
    temps = {round(c.temperature_k, 6) for c in contribs}
    if len(temps) != 1:
        raise ValueError(f"mixed temperatures: {temps}")
    efs = {c.ef for c in contribs}
    if len(efs) != 1:
        raise ValueError(f"mixed EF: {efs}")
    return TopologyNoise(
        contributors=contribs,
        input_name=input_name,
        temperature_k=contribs[0].temperature_k,
        ef=contribs[0].ef,
        name=name,
        notes=notes or [],
    )
