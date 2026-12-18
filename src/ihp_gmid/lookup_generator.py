#!/usr/bin/env python3
"""
IHP LV MOSFET lookup table generator.

Generates gm/ID characterization tables for the LV MOSFETs of the IHP
open PDKs (ihp-sg13g2 by default, or ihp-sg13cmos5l) with the mosplot
NgspiceSimulator backend.

Usage:
    python lookup_generator.py [--pdk PDK] [--corner CORNER] [--temperature C]
                               [--w W --ng NG --m M --rfmode {0,1}]
                               [--lengths L [L ...]] [--vgs ...] [--vds ...] [--vbs ...]
                               [--devices {nmos,pmos,both}] [--output-dir DIR | --output FILE]
                               [--n-process N] [--dump-op-vars FILE]

    Run with --help for every option. With no option the run reproduces the
    full default tables (see sweep_config.py) for ihp-sg13g2, mos_tt, 27 C and
    a 1 um single-finger reference device.

Requirements:
    - PDK_ROOT set to an IHP-Open-PDK checkout (or --pdk-root)
    - ngspice in PATH

Output:
    <output-dir>/sg13_lv_nmos.npz and/or sg13_lv_pmos.npz. Each holds the
    tables plus a "metadata" entry with PDK, corner, temperature, device
    parameters, sweep and versions.
"""

import argparse
import os
import sys
from typing import List, Optional, Sequence

# Prioritize vendorized mosplot over system installation
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'vendor')))

from mosplot.lookup_table_generator import LookupTableGenerator, TransistorSweep  # noqa: E402
from mosplot.lookup_table_generator.simulators import NgspiceSimulator  # noqa: E402
from mosplot.lookup_table_generator.simulators.spice_simulators.spice_mosfet_netlist_generator import (  # noqa: E402
    SpiceMosfetNetlistGenerator,
)
from mosplot.lookup_table_generator.simulators.spice_simulators.utils import list_to_string  # noqa: E402

# Handle both module import and direct script execution
try:
    from . import lut_setup
    from .lut_setup import (
        DEFAULT_CORNER, DEFAULT_PDK, DEFAULT_TEMPERATURE_C, DEVICE_KINDS, SUPPORTED_PDKS,
        DeviceKind, ReferenceDevice, ResolvedParameters, SimulationSetup,
    )
except ImportError:
    import lut_setup
    from lut_setup import (
        DEFAULT_CORNER, DEFAULT_PDK, DEFAULT_TEMPERATURE_C, DEVICE_KINDS, SUPPORTED_PDKS,
        DeviceKind, ReferenceDevice, ResolvedParameters, SimulationSetup,
    )


def get_pdk_root(pdk_root: Optional[str] = None) -> str:
    """PDK_ROOT from the argument or the environment; raises if neither is set."""
    return lut_setup.resolve_pdk_root(pdk_root)


# --------------------------------------------------------------------------- simulator

def _spice_number(value: float):
    """An integral float as int, so the netlist reads TEMP = 27, not 27.0."""
    value = float(value)
    return int(value) if value.is_integer() else value


def _build_simulator(
    kind: DeviceKind,
    setup: SimulationSetup,
    pdk_root: str,
    parameters: ResolvedParameters,
) -> NgspiceSimulator:
    return NgspiceSimulator(
        simulator_path="ngspice",
        temperature=_spice_number(setup.temperature),
        lib_mappings=[(lut_setup.corner_lib_path(pdk_root, setup.pdk), setup.corner)],
        osdi_paths=lut_setup.osdi_files(pdk_root, setup.pdk, setup.osdi_dir) or None,
        # ("subcircuit instance", "internal PSP instance path")
        mos_spice_symbols=(kind.instance, kind.internal),
        device_parameters=setup.device.netlist_parameters(),
        parameters_to_save=list(parameters.keys),
        device_variables=parameters.device_variables,
        parameter_dtypes=parameters.dtypes,
    )


def resolve_device_parameters(
    kind: DeviceKind,
    setup: SimulationSetup,
    sweep: Optional[TransistorSweep] = None,
    pdk_root: Optional[str] = None,
):
    """Probe the device once and map the LUT keys to the names it exposes.

    Returns (ResolvedParameters, probe bias, {variable: value}).
    """
    pdk_root = get_pdk_root(pdk_root or setup.pdk_root)
    sweep = sweep or kind.default_sweep
    probe = _build_simulator(kind, setup, pdk_root, ResolvedParameters((), {}, ()))
    bias, _, variables = probe_operating_point(probe, kind, sweep)
    return lut_setup.resolve_parameters(variables, instance=kind.internal), bias, variables


def create_simulator(
    kind: DeviceKind,
    setup: SimulationSetup,
    parameters: Optional[ResolvedParameters] = None,
    pdk_root: Optional[str] = None,
) -> NgspiceSimulator:
    """NgspiceSimulator for one device kind of one PDK.

    parameters is the output of resolve_device_parameters(); without it the
    device is probed here (one ngspice .op).
    """
    pdk_root = get_pdk_root(pdk_root or setup.pdk_root)
    if parameters is None:
        parameters, _, _ = resolve_device_parameters(kind, setup, pdk_root=pdk_root)
    return _build_simulator(kind, setup, pdk_root, parameters)


def create_nmos_simulator(pdk_root: str) -> NgspiceSimulator:
    """Default ihp-sg13g2 NMOS simulator (kept for existing callers).

    Runs one ngspice .op to probe the device's operating-point names.
    """
    return create_simulator(DEVICE_KINDS["nmos"], SimulationSetup(), pdk_root=pdk_root)


def create_pmos_simulator(pdk_root: str) -> NgspiceSimulator:
    """Default ihp-sg13g2 PMOS simulator (kept for existing callers).

    Runs one ngspice .op to probe the device's operating-point names.
    """
    return create_simulator(DEVICE_KINDS["pmos"], SimulationSetup(), pdk_root=pdk_root)


# --------------------------------------------------------------------------- probe

def _sweep_midpoint(values: Sequence[float]) -> float:
    start, stop = float(values[0]), float(values[1])
    return 0.5 * (start + stop)


def probe_operating_point(simulator: NgspiceSimulator, kind: DeviceKind, sweep: TransistorSweep):
    """One ngspice .op of the reference device and its 'show' listing.

    The bias is the first length and VBS of the sweep, with VGS and VDS at the
    middle of their ranges (an on device, so noise terms are not zero).
    Returns (bias dict, raw show text, {variable: value}).
    """
    bias = {
        "length": float(sweep.length[0]),
        "vbs": float(sweep.vbs[0]),
        "vgs": _sweep_midpoint(sweep.vgs),
        "vds": _sweep_midpoint(sweep.vds),
    }
    netlist_gen = SpiceMosfetNetlistGenerator(
        {kind.model: sweep}, simulator.device_parameters, simulator.mos_spice_symbols,
        simulator.include_paths, simulator.lib_mappings, simulator.raw_spice,
    )
    netlist = netlist_gen.generate_netlist(kind.model, bias["length"], bias["vbs"])
    osdi = "\n".join(f"pre_osdi {p}" for p in simulator.osdi_paths) if simulator.osdi_paths else None
    netlist += [
        f".options TEMP = {simulator.temperature}",
        f".options TNOM = {simulator.temperature}",
        ".control",
        osdi,
        f"alter VGS dc = {bias['vgs']}",
        f"alter VDS dc = {bias['vds']}",
        "op",
        f"show {kind.internal}",
        ".endc",
        ".end",
    ]
    sim = simulator.clone()
    sim.make_temp_files()
    try:
        sim.run_simulation(netlist, verbose=False)
        with open(sim.log_file_path) as handle:
            text = handle.read()
    finally:
        sim.remove_temp_files()
    variables = lut_setup.parse_show_output(text, kind.internal)
    if not variables:
        raise RuntimeError(
            f"ngspice did not list instance {kind.internal}. The internal device path "
            f"does not match the {kind.model} subcircuit of this PDK, or the model "
            f"failed to load (check the OSDI files). ngspice output:\n{text[-3000:]}"
        )
    return bias, text, variables


def format_op_dump(kind: DeviceKind, setup: SimulationSetup, bias: dict, variables: dict) -> str:
    lines = [
        f"# Operating-point variables of {kind.internal} ({kind.model})",
        f"# pdk={setup.pdk} corner={setup.corner} temperature_c={setup.temperature}",
        f"# device={setup.device.netlist_parameters()}",
        "# bias: " + " ".join(f"{k}={v:g}" for k, v in bias.items()),
    ]
    width = max(len(name) for name in variables)
    lines += [f"{name:<{width}}  {value}" for name, value in variables.items()]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- build

def generate_lookup_table(
    device: str = "nmos",
    setup: Optional[SimulationSetup] = None,
    *,
    lengths: Optional[Sequence[float]] = None,
    vgs: Optional[Sequence[float]] = None,
    vds: Optional[Sequence[float]] = None,
    vbs: Optional[Sequence[float]] = None,
    output: Optional[str] = None,
    output_dir: str = "../../data",
    n_process: int = 1,
    dump_op_vars: Optional[str] = None,
) -> str:
    """Generate one device's table. Returns the path of the .npz written.

    Sweep axes left as None take their default from sweep_config. output is
    the file path (".npz" optional); without it the file is
    <output_dir>/<model>.npz.
    """
    if device not in DEVICE_KINDS:
        raise ValueError(f"device must be one of {', '.join(DEVICE_KINDS)}, got '{device}'")
    setup = setup or SimulationSetup()
    kind = DEVICE_KINDS[device]
    sweep = lut_setup.make_sweep(kind, lengths=lengths, vgs=vgs, vds=vds, vbs=vbs)
    pdk_root = get_pdk_root(setup.pdk_root)
    corner_lib = lut_setup.corner_lib_path(pdk_root, setup.pdk)

    if output is None:
        output = os.path.join(output_dir, kind.model)
    elif output.endswith(".npz"):
        output = output[: -len(".npz")]

    # Probe the device once to learn which operating-point names it exposes.
    parameters, bias, variables = resolve_device_parameters(kind, setup, sweep, pdk_root)
    if dump_op_vars:
        directory = os.path.dirname(dump_op_vars)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(dump_op_vars, "w") as handle:
            handle.write(format_op_dump(kind, setup, bias, variables))
        print(f"    Operating-point variables: {dump_op_vars}")
    if parameters.absent_optional:
        print(f"    Not exposed by the model, not saved: {', '.join(parameters.absent_optional)}")

    simulator = create_simulator(kind, setup, parameters, pdk_root=pdk_root)
    metadata = lut_setup.build_metadata(
        setup, kind, sweep,
        pdk_root=pdk_root,
        corner_lib=corner_lib,
        osdi=simulator.osdi_paths or [],
        parameters=parameters,
        pdk_commit=lut_setup.git_commit(pdk_root),
        kit_commit=lut_setup.git_commit(lut_setup.kit_root()),
        simulator_version=lut_setup.ngspice_version(simulator.simulator_path),
    )
    generator = LookupTableGenerator(
        description=setup.description(kind),
        simulator=simulator,
        model_sweeps={kind.model: sweep},
        n_process=n_process,
    )
    print(f"    Output: {output}.npz")
    table = generator.build(output, metadata=metadata)

    # The cleaner drops all-zero columns. A required one gone means a wrong
    # variable name or device path, not a real zero: fail loudly.
    dropped = [k for k in lut_setup.REQUIRED_PARAMETERS if k not in table[kind.model]]
    if dropped:
        raise RuntimeError(
            f"{kind.model}: required parameters are zero everywhere and were dropped: "
            f"{', '.join(dropped)}. The table at {output}.npz is incomplete."
        )
    return f"{output}.npz"


def generate_lookup_tables(
    output_dir: str = "../../data",
    n_process: int = 4,
    devices: str = "both",
    setup: Optional[SimulationSetup] = None,
    **sweep_and_options,
) -> List[str]:
    """Generate NMOS and/or PMOS tables into output_dir. Returns the paths written.

    Extra keyword arguments (lengths, vgs, vds, vbs, dump_op_vars) go to
    generate_lookup_table().
    """
    if devices not in ("nmos", "pmos", "both"):
        raise ValueError("devices must be 'nmos', 'pmos', or 'both'")
    setup = setup or SimulationSetup()
    names = ["nmos", "pmos"] if devices == "both" else [devices]

    print(f"Using PDK_ROOT: {get_pdk_root(setup.pdk_root)}")
    print("=" * 60)
    print(f"IHP {setup.label} Lookup Table Generator")
    print(f"corner={setup.corner} temperature={setup.temperature} C "
          f"device={setup.device.netlist_parameters()}")
    print("=" * 60)

    dump = sweep_and_options.pop("dump_op_vars", None)
    outputs = []
    for name in names:
        print(f"\nGenerating {name.upper()} lookup table...")
        if dump and len(names) > 1:
            root, ext = os.path.splitext(dump)
            sweep_and_options["dump_op_vars"] = f"{root}_{name}{ext}"
        else:
            sweep_and_options["dump_op_vars"] = dump
        outputs.append(generate_lookup_table(
            name, setup, output_dir=output_dir, n_process=n_process, **sweep_and_options,
        ))
        print(f"    {name.upper()} lookup table generated successfully!")

    print("\n" + "=" * 60)
    print("Generation complete!")
    print("Output files:")
    for path in outputs:
        print(f"  - {path}")
    print("=" * 60)
    return outputs


# --------------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate IHP LV MOSFET lookup tables for the gm/ID methodology",
    )
    out = parser.add_argument_group("output")
    out.add_argument("--output-dir", default="../../data",
                     help="Directory for <model>.npz files (default: ../../data)")
    out.add_argument("--output", default=None,
                     help="Output file path for a single device (--devices nmos or pmos)")
    out.add_argument("--devices", default="both", choices=["nmos", "pmos", "both"],
                     help="Which device tables to generate (default: both)")
    out.add_argument("--n-process", type=int, default=4,
                     help="Number of parallel ngspice processes (default: 4)")
    out.add_argument("--dump-op-vars", default=None, metavar="FILE",
                     help="Write the operating-point variables the device exposes to FILE")

    tech = parser.add_argument_group("technology")
    tech.add_argument("--pdk", default=DEFAULT_PDK, choices=SUPPORTED_PDKS,
                      help=f"PDK under PDK_ROOT (default: {DEFAULT_PDK})")
    tech.add_argument("--pdk-root", default=None,
                      help="IHP-Open-PDK checkout (default: $PDK_ROOT)")
    tech.add_argument("--corner", default=DEFAULT_CORNER,
                      help=f"Section of cornerMOSlv.lib (default: {DEFAULT_CORNER})")
    tech.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE_C,
                      help=f"Temperature in C (default: {DEFAULT_TEMPERATURE_C})")
    tech.add_argument("--osdi-dir", default=None,
                      help="Folder of compiled OSDI models (default: the PDK's own, "
                           "else ihp-sg13g2's)")

    dev = parser.add_argument_group("reference device (one instance; densities are per w * m)")
    dev.add_argument("--w", type=float, default=1e-6,
                     help="Total gate width of the instance over all fingers, m (default: 1e-6)")
    dev.add_argument("--ng", type=int, default=1, help="Number of gate fingers (default: 1)")
    dev.add_argument("--m", type=int, default=1, help="Multiplier (default: 1)")
    dev.add_argument("--rfmode", type=int, default=None, choices=[0, 1],
                     help="Subcircuit rfmode; not netlisted when omitted (default: omitted)")

    sweep = parser.add_argument_group("sweep (axes not given keep the sweep_config defaults)")
    sweep.add_argument("--lengths", type=float, nargs="+", default=None, metavar="L",
                       help="Channel lengths in m, e.g. --lengths 0.13e-6 1.04e-6")
    for name in ("vgs", "vds", "vbs"):
        sweep.add_argument(f"--{name}", type=float, nargs="+", default=None,
                           metavar="V", help=f"{name.upper()} as START STOP STEP, or one value")
    return parser


def setup_from_args(args: argparse.Namespace) -> SimulationSetup:
    return SimulationSetup(
        pdk=args.pdk,
        corner=args.corner,
        temperature=args.temperature,
        device=ReferenceDevice(w=args.w, ng=args.ng, m=args.m, rfmode=args.rfmode),
        pdk_root=args.pdk_root,
        osdi_dir=args.osdi_dir,
    )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.output is not None and args.devices == "both":
        parser.error("--output names one file; use it with --devices nmos or --devices pmos")
    if args.n_process < 1:
        parser.error("--n-process must be at least 1")
    for name in ("vgs", "vds", "vbs"):
        value = getattr(args, name)
        if value is not None:
            try:
                lut_setup.check_range(f"--{name}", value)
            except ValueError as exc:
                parser.error(str(exc))
    try:
        args.setup = setup_from_args(args)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main(argv: Optional[Sequence[str]] = None):
    args = parse_args(argv)
    options = dict(lengths=args.lengths, vgs=args.vgs, vds=args.vds, vbs=args.vbs,
                   dump_op_vars=args.dump_op_vars)
    try:
        if args.output is not None:
            generate_lookup_table(args.devices, args.setup, output=args.output,
                                  n_process=args.n_process, **options)
        else:
            generate_lookup_tables(output_dir=args.output_dir, n_process=args.n_process,
                                   devices=args.devices, setup=args.setup, **options)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
