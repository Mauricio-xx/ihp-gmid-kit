#!/usr/bin/env python3
"""Same device, two topologies. The API is the list of contributors."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "vendor")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from mosplot.plot import Mosfet, load_lookup_table

from ihp_gmid.noise import DeviceNoise, cs_active_load, cs_ideal_load


def main():
    data_dir = os.path.join(os.path.dirname(__file__), "..", "data")
    nmos_path = os.path.join(data_dir, "sg13_lv_nmos.npz")
    pmos_path = os.path.join(data_dir, "sg13_lv_pmos.npz")
    if not os.path.isfile(nmos_path):
        raise SystemExit(f"missing {nmos_path}")

    nmos = Mosfet(lookup_table=load_lookup_table(nmos_path), mos="sg13_lv_nmos", vbs=0.0, vds=0.6, vgs=(0.3, 1.2))
    if "sid" not in nmos.parameters:
        raise SystemExit("LUT has no sid/sfl. Run lookup_generator.py and retry.")

    n_dev = DeviceNoise(nmos, name="Min")
    inp = n_dev.at_gmid(gmid=12.0, length=0.26e-6, width=20e-6, name="Min")
    ideal = cs_ideal_load(inp)
    print("cs_ideal_load")
    print(f"  NEF={ideal.nef:.3f}  Svg_th={ideal.svg_th**0.5*1e9:.2f} nV/sqrtHz  f_co={inp.fco/1e6:.2f} MHz")

    if os.path.isfile(pmos_path):
        pmos = Mosfet(lookup_table=load_lookup_table(pmos_path), mos="sg13_lv_pmos", vbs=0.0, vds=-0.6, vgs=(-1.2, -0.3))
        if "sid" in pmos.parameters:
            p_dev = DeviceNoise(pmos, name="Mload")
            load = p_dev.at_gmid(gmid=12.0, length=0.26e-6, width=20e-6, name="Mload")
            active = cs_active_load(inp, load)
            print("cs_active_load")
            print(f"  NEF={active.nef:.3f}  Svg_th={active.svg_th**0.5*1e9:.2f} nV/sqrtHz")
            print(f"  extra vs ideal: {active.svg_th / ideal.svg_th:.2f}x")


if __name__ == "__main__":
    main()
