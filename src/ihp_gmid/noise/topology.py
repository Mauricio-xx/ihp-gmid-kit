"""Topology noise from a list of contributors.

Any analog block (CS, 5T, folded cascode, ...) is a named list of
contributors plus which one is the input transconductor. Each
contributor carries H_k = I_out / i_n,k (default 1).

Input-referred densities use the table PSDs, not a reconstructed 4kT:
    Svg(f) = sum_k H_k^2 (sid_k + sfl_k / f^EF) / gm_input^2

NEF is the hand-analysis form of the same thermal sum:
    NEF = sum_k (H_k^2 gamma_k gm_k) / (gamma_in gm_in)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Union

import numpy as np

from . import physics
from .types import Contributor, DeviceOperatingPoint


@dataclass
class TopologyNoise:
    contributors: List[Contributor]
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
    def input_contributor(self) -> Contributor:
        for contrib in self.contributors:
            if contrib.name == self.input_name:
                return contrib
        raise KeyError(self.input_name)

    @property
    def input(self) -> DeviceOperatingPoint:
        return self.input_contributor.device

    def transfer(self, name: str) -> float:
        for contrib in self.contributors:
            if contrib.name == name:
                return contrib.h
        raise KeyError(name)

    @property
    def nef(self) -> float:
        """Thermal excess relative to the input device at H=1."""
        inp = self.input
        denom = inp.gamma * inp.gm
        if not np.isfinite(denom) or denom <= 0:
            return float("nan")
        numer = sum(c.h2 * c.device.gamma * c.device.gm for c in self.contributors)
        return float(numer / denom)

    def sid_total(self, frequency: float) -> float:
        return float(
            sum(
                c.h2 * physics.sid_density(c.device.sid, c.device.sfl, frequency, ef=self.ef)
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
        return float(sum(c.h2 * c.device.sid for c in self.contributors) / (gm * gm))

    def vn_rms(self, f_lo: float, f_hi: float) -> float:
        """RMS input-referred noise over [f_lo, f_hi]."""
        gm = self.input.gm
        sid = sum(c.h2 * c.device.sid for c in self.contributors)
        sfl = sum(c.h2 * c.device.sfl for c in self.contributors)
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
                    "h": c.h,
                    "L": c.device.length,
                    "W": c.device.width,
                    "gm": c.device.gm,
                    "gmid": c.device.gmid,
                    "gamma": c.device.gamma,
                    "sid": c.device.sid,
                    "sfl": c.device.sfl,
                    "fco": c.device.fco,
                }
                for c in self.contributors
            ],
            "notes": list(self.notes),
        }


def _as_contributor(item: Union[DeviceOperatingPoint, Contributor]) -> Contributor:
    if isinstance(item, Contributor):
        return item
    if isinstance(item, DeviceOperatingPoint):
        return Contributor(item, 1.0)
    raise TypeError(
        f"contributor must be DeviceOperatingPoint or Contributor, got {type(item)!r}"
    )


def assemble(
    contributors: Iterable[Union[DeviceOperatingPoint, Contributor]],
    input_name: str,
    *,
    transfer: Optional[Mapping[str, float]] = None,
    name: str = "topology",
    notes: Optional[List[str]] = None,
) -> TopologyNoise:
    raw = [_as_contributor(item) for item in contributors]
    if not raw:
        raise ValueError("need at least one contributor")
    overrides: Dict[str, float] = dict(transfer or {})
    resolved: List[Contributor] = []
    for item in raw:
        h = overrides.pop(item.name) if item.name in overrides else item.h
        resolved.append(Contributor(item.device, h))
    if overrides:
        raise ValueError(f"transfer names not in contributors: {sorted(overrides)}")
    temps = {round(c.device.temperature_k, 6) for c in resolved}
    if len(temps) != 1:
        raise ValueError(f"mixed temperatures: {temps}")
    efs = {c.device.ef for c in resolved}
    if len(efs) != 1:
        raise ValueError(f"mixed EF: {efs}")
    return TopologyNoise(
        contributors=resolved,
        input_name=input_name,
        temperature_k=resolved[0].device.temperature_k,
        ef=resolved[0].device.ef,
        name=name,
        notes=notes or [],
    )
