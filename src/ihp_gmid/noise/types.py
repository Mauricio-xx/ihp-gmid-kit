"""Width-scaled device operating point. No LUT or SPICE imports."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from . import physics


@dataclass(frozen=True)
class DeviceOperatingPoint:
    """Noise-bearing bias point at the design width."""

    name: str
    length: float
    width: float
    width_ref: float
    gm: float
    drain_current: float
    sid: float
    sfl: float
    temperature_k: float
    gmid: Optional[float] = None
    ef: float = physics.DEFAULT_EF

    @property
    def gamma(self) -> float:
        value = physics.gamma(self.sid, self.gm, self.temperature_k, self.drain_current)
        return float(np.asarray(value).reshape(-1)[0])

    @property
    def fco(self) -> float:
        value = physics.flicker_corner(self.sfl, self.sid, ef=self.ef)
        return float(np.asarray(value).reshape(-1)[0])

    @property
    def svg_th(self) -> float:
        value = physics.svg_thermal(self.sid, self.gm)
        return float(np.asarray(value).reshape(-1)[0])

    def svg(self, frequency: float) -> float:
        value = physics.svg_density(self.sid, self.sfl, self.gm, frequency, ef=self.ef)
        return float(np.asarray(value).reshape(-1)[0])

    def as_contributor(self, name: Optional[str] = None) -> "DeviceOperatingPoint":
        if name is None or name == self.name:
            return self
        return DeviceOperatingPoint(
            name=name,
            length=self.length,
            width=self.width,
            width_ref=self.width_ref,
            gm=self.gm,
            drain_current=self.drain_current,
            sid=self.sid,
            sfl=self.sfl,
            temperature_k=self.temperature_k,
            gmid=self.gmid,
            ef=self.ef,
        )
