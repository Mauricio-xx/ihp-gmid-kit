"""Shared IHP LV MOSFET decks for noise validation (not LUT extraction)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


MODELS = {
    "sg13_lv_nmos": {
        "subckt": "sg13_lv_nmos",
        "internal": "n.x1.nsg13_lv_nmos",
        "lib": "cornerMOSlv.lib",
        "section": "mos_tt",
    },
    "sg13_lv_pmos": {
        "subckt": "sg13_lv_pmos",
        "internal": "n.x1.nsg13_lv_pmos",
        "lib": "cornerMOSlv.lib",
        "section": "mos_tt",
    },
}


def corner_lib(pdk_root: Optional[str] = None, lib_name: str = "cornerMOSlv.lib") -> str:
    root = pdk_root or os.environ.get("PDK_ROOT")
    if not root:
        raise EnvironmentError("PDK_ROOT is not set")
    path = os.path.join(root, "ihp-sg13g2/libs.tech/ngspice/models", lib_name)
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    return path


@dataclass(frozen=True)
class DeviceBias:
    model: str
    width: float
    length: float
    vgs: float
    vds: float
    vbs: float = 0.0
    temperature_c: float = 27.0


def device_current_noise_netlist(
    bias: DeviceBias,
    pdk_root: Optional[str] = None,
    *,
    write_spectrum: bool = True,
) -> str:
    """DUT + CCVS on i(VDS). Output v(n) is drain-current noise in A^2/Hz if sqrnoise is set.

    Measuring v(drain) while VDS pins the node yields zero. See IHP-Open-PDK#207.
    """
    spec = MODELS[bias.model]
    lib = corner_lib(pdk_root, spec["lib"])
    wrdata = ""
    if write_spectrum:
        wrdata = (
            f"wrdata {{SPECFILE}} frequency onoise_spectrum "
            f"onoise_{spec['internal']}_idid "
            f"onoise_{spec['internal']}_flicker "
            f"onoise_{spec['internal']}_igig"
        )
    return f"""* IHP device drain-current noise
* model={bias.model} W={bias.width} L={bias.length}
.options TEMP={bias.temperature_c}
.options TNOM={bias.temperature_c}
.lib '{lib}' {spec['section']}

VGS NG 0 DC={bias.vgs} AC=1
VBS NB 0 DC={bias.vbs}
VDS ND 0 DC={bias.vds}
X1 ND NG 0 NB {spec['subckt']} L={bias.length} W={bias.width} ng=1 m=1
Hn N 0 VDS 1

.control
set sqrnoise
set wr_singlescale
set wr_vecnames
op
let sid_op = @{spec['internal']}[sid]
let sfl_op = @{spec['internal']}[sfl]
let gm_op  = @{spec['internal']}[gm]
let id_op  = @{spec['internal']}[ids]
echo GATE_SID $&sid_op
echo GATE_SFL $&sfl_op
echo GATE_GM $&gm_op
echo GATE_ID $&id_op
noise v(n) vgs dec 10 1 1e9 1
setplot noise1
{wrdata}
echo GATE_DONE
.endc
.end
"""
