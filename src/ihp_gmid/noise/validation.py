"""Compare PSP OP sid/sfl to a .noise partition at one bias.

Hard checks (must pass before LUT regen):
    sfl vs onoise_*_flicker at 1 Hz
    sid vs onoise_*_idid + onoise_*_igig at 1 Hz

idid is the thermal-channel partition. PSP sid includes induced-gate
white noise, so the sum is the auditable thermal identity.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from typing import Dict, Optional

import numpy as np

from . import physics
from .spice import DeviceBias, device_current_noise_netlist

GATE_RE = re.compile(r"^GATE_(SID|SFL|GM|ID)\s+([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*$")

FLICKER_RTOL = 0.02
SID_SUM_RTOL = 0.05


def _parse_gate(stdout: str) -> Dict[str, float]:
    values = {}
    for line in stdout.splitlines():
        match = GATE_RE.match(line.strip())
        if match:
            values[match.group(1).lower()] = float(match.group(2))
    missing = {"sid", "sfl", "gm", "id"} - set(values)
    if missing:
        raise RuntimeError(f"ngspice did not print {sorted(missing)}.\n{stdout[-2000:]}")
    return values


def _load_spectrum(path: str) -> Dict[str, np.ndarray]:
    with open(path) as handle:
        header = handle.readline().split()
    data = np.loadtxt(path, skiprows=1)
    if data.ndim == 1:
        data = data.reshape(1, -1)
    # wrdata duplicates the scale column when wr_singlescale is set.
    columns = {}
    used = set()
    for idx, name in enumerate(header):
        if idx in used:
            continue
        if name == "frequency" and "frequency" not in columns:
            columns["frequency"] = data[:, idx]
            used.add(idx)
            continue
        key = name
        if name.endswith("_idid"):
            key = "idid"
        elif name.endswith("_flicker"):
            key = "flicker"
        elif name.endswith("_igig"):
            key = "igig"
        elif name == "onoise_spectrum":
            key = "spectrum"
        if key not in columns:
            columns[key] = data[:, idx]
            used.add(idx)
    return columns


def run_device_gate(bias: DeviceBias, pdk_root: Optional[str] = None) -> dict:
    netlist = device_current_noise_netlist(bias, pdk_root=pdk_root)
    with tempfile.TemporaryDirectory(prefix="ihp_gmid_noise_") as tmp:
        spec_path = os.path.join(tmp, "spec.txt")
        cir_path = os.path.join(tmp, "gate.cir")
        with open(cir_path, "w") as handle:
            handle.write(netlist.replace("{SPECFILE}", spec_path))
        proc = subprocess.run(
            ["ngspice", "-b", cir_path],
            check=False,
            capture_output=True,
            text=True,
        )
        stdout = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if proc.returncode != 0 and "GATE_DONE" not in stdout:
            raise RuntimeError(f"ngspice failed ({proc.returncode}):\n{stdout[-3000:]}")
        op = _parse_gate(stdout)
        if not os.path.isfile(spec_path):
            raise RuntimeError(f"ngspice did not write the spectrum.\n{stdout[-2000:]}")
        spec = _load_spectrum(spec_path)

    freq = spec["frequency"]
    i1 = int(np.argmin(np.abs(freq - 1.0)))
    flicker_1hz = float(spec["flicker"][i1])
    idid_1hz = float(spec["idid"][i1])
    igig_1hz = float(spec["igig"][i1])
    sid_parts = idid_1hz + igig_1hz
    temperature_k = physics.celsius_to_kelvin(bias.temperature_c)
    gamma = float(physics.gamma(op["sid"], op["gm"], temperature_k, op["id"]))
    fco = float(physics.flicker_corner(op["sfl"], op["sid"]))

    flicker_err = abs(flicker_1hz - op["sfl"]) / max(op["sfl"], 1e-40)
    sid_err = abs(sid_parts - op["sid"]) / max(op["sid"], 1e-40)
    passed = (flicker_err <= FLICKER_RTOL) and (sid_err <= SID_SUM_RTOL)

    return {
        "bias": {
            "model": bias.model,
            "W": bias.width,
            "L": bias.length,
            "vgs": bias.vgs,
            "vds": bias.vds,
            "vbs": bias.vbs,
            "temperature_c": bias.temperature_c,
        },
        "op": op,
        "gamma": gamma,
        "fco": fco,
        "gmid": op["gm"] / op["id"] if op["id"] else float("nan"),
        "noise_1hz": {
            "flicker": flicker_1hz,
            "idid": idid_1hz,
            "igig": igig_1hz,
            "idid_plus_igig": sid_parts,
        },
        "errors": {"sfl_vs_flicker": flicker_err, "sid_vs_idid_igig": sid_err},
        "passed": passed,
    }


def _print_report(report: dict) -> None:
    op = report["op"]
    print(f"model {report['bias']['model']}  L={report['bias']['L']*1e6:.3f} um  "
          f"W={report['bias']['W']*1e6:.2f} um")
    print(f"  VGS={report['bias']['vgs']} V  VDS={report['bias']['vds']} V")
    print(f"  gm={op['gm']:.4e} S  ID={op['id']:.4e} A  gm/ID={report['gmid']:.2f}")
    print(f"  sid={op['sid']:.6e}  sfl={op['sfl']:.6e}")
    print(f"  gamma={report['gamma']:.3f}  f_co={report['fco']:.3e} Hz")
    print(f"  flicker@1Hz={report['noise_1hz']['flicker']:.6e}  "
          f"err={report['errors']['sfl_vs_flicker']*100:.2f}%")
    print(f"  idid+igig={report['noise_1hz']['idid_plus_igig']:.6e}  "
          f"err={report['errors']['sid_vs_idid_igig']*100:.2f}%")
    print("PASS" if report["passed"] else "FAIL")


def main() -> int:
    parser = argparse.ArgumentParser(description="IHP PSP sid/sfl vs .noise gate")
    parser.add_argument("--model", default="sg13_lv_nmos", choices=sorted(["sg13_lv_nmos", "sg13_lv_pmos"]))
    parser.add_argument("--w", type=float, default=10e-6)
    parser.add_argument("--l", type=float, default=0.13e-6)
    parser.add_argument("--vgs", type=float, default=None)
    parser.add_argument("--vds", type=float, default=None)
    args = parser.parse_args()
    pmos = args.model.endswith("pmos")
    vgs = args.vgs if args.vgs is not None else (-0.6 if pmos else 0.6)
    vds = args.vds if args.vds is not None else (-0.6 if pmos else 0.6)
    report = run_device_gate(
        DeviceBias(model=args.model, width=args.w, length=args.l, vgs=vgs, vds=vds)
    )
    _print_report(report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
