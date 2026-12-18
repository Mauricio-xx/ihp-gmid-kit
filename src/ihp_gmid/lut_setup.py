"""
PDK, device and sweep setup for lookup table generation.

Everything here is plain Python: no ngspice run, no file written. The
generator (lookup_generator.py) turns these objects into simulator runs.

Both IHP PDKs (ihp-sg13g2 and ihp-sg13cmos5l) share the LV MOSFET subcircuit
names and the internal PSP instance name, so one device table serves both.
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Prioritize vendorized mosplot over system installation
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'vendor')))

from mosplot.lookup_table_generator import TransistorSweep  # noqa: E402

try:
    from .sweep_config import nmos_sweep, pmos_sweep
except ImportError:
    from sweep_config import nmos_sweep, pmos_sweep


SUPPORTED_PDKS = ("ihp-sg13g2", "ihp-sg13cmos5l")
DEFAULT_PDK = "ihp-sg13g2"
DEFAULT_CORNER = "mos_tt"
DEFAULT_TEMPERATURE_C = 27
CORNER_LIB_NAME = "cornerMOSlv.lib"
MODELS_SUBDIR = os.path.join("libs.tech", "ngspice", "models")
OSDI_SUBDIR = os.path.join("libs.tech", "ngspice", "osdi")
# PDK whose compiled OSDI models are used when the selected PDK ships none.
# The OSDI files are the compiled PSP code; the model cards stay the
# selected PDK's own.
OSDI_FALLBACK_PDK = "ihp-sg13g2"


@dataclass(frozen=True)
class DeviceKind:
    """One LV MOSFET type and where its PSP instance lives inside the subcircuit."""

    polarity: str
    model: str
    instance: str
    internal: str
    default_sweep: TransistorSweep

    @property
    def label(self) -> str:
        return self.polarity.upper()


DEVICE_KINDS: Dict[str, DeviceKind] = {
    "nmos": DeviceKind("nmos", "sg13_lv_nmos", "x1", "n.x1.nsg13_lv_nmos", nmos_sweep),
    "pmos": DeviceKind("pmos", "sg13_lv_pmos", "x1", "n.x1.nsg13_lv_pmos", pmos_sweep),
}


@dataclass(frozen=True)
class ReferenceDevice:
    """The characterized device. The LUT stores its densities per unit of w * m.

    rfmode is netlisted only when set, so the default netlist is unchanged.
    """

    w: float = 1e-6
    ng: int = 1
    m: int = 1
    rfmode: Optional[int] = None

    def __post_init__(self):
        if not (self.w > 0):
            raise ValueError(f"w must be positive, got {self.w}")
        if int(self.ng) != self.ng or self.ng < 1:
            raise ValueError(f"ng must be a positive integer, got {self.ng}")
        if int(self.m) != self.m or self.m < 1:
            raise ValueError(f"m must be a positive integer, got {self.m}")
        if self.rfmode not in (None, 0, 1):
            raise ValueError(f"rfmode must be 0 or 1 when given, got {self.rfmode}")

    def netlist_parameters(self) -> Dict[str, float]:
        params = {"w": self.w, "ng": self.ng, "m": self.m}
        if self.rfmode is not None:
            params["rfmode"] = self.rfmode
        return params


@dataclass(frozen=True)
class SimulationSetup:
    """PDK, corner, temperature and reference device for one generation run."""

    pdk: str = DEFAULT_PDK
    corner: str = DEFAULT_CORNER
    temperature: float = DEFAULT_TEMPERATURE_C
    device: ReferenceDevice = field(default_factory=ReferenceDevice)
    pdk_root: Optional[str] = None
    osdi_dir: Optional[str] = None

    def __post_init__(self):
        if self.pdk not in SUPPORTED_PDKS:
            raise ValueError(
                f"Unknown PDK '{self.pdk}'. Supported: {', '.join(SUPPORTED_PDKS)}"
            )

    @property
    def label(self) -> str:
        """Short upper-case PDK name, e.g. SG13G2 for ihp-sg13g2."""
        name = self.pdk[4:] if self.pdk.startswith("ihp-") else self.pdk
        return name.upper()

    def description(self, kind: DeviceKind) -> str:
        return f"IHP {self.label} LV {kind.label}"


# --------------------------------------------------------------------------- paths

def resolve_pdk_root(pdk_root: Optional[str] = None) -> str:
    root = pdk_root or os.environ.get("PDK_ROOT")
    if not root:
        raise EnvironmentError(
            "PDK_ROOT is not set. Set it to the IHP-Open-PDK directory or pass --pdk-root."
        )
    return root


def corner_lib_path(pdk_root: str, pdk: str, lib_name: str = CORNER_LIB_NAME) -> str:
    """Path of the MOS corner library of one PDK. Fails if the file is absent."""
    path = os.path.join(pdk_root, pdk, MODELS_SUBDIR, lib_name)
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"Corner library not found for PDK '{pdk}': {path}\n"
            f"Check that PDK_ROOT ({pdk_root}) is an IHP-Open-PDK checkout that contains {pdk}."
        )
    return path


def osdi_files(pdk_root: str, pdk: str, osdi_dir: Optional[str] = None) -> List[str]:
    """Compiled OSDI models to load before the netlist.

    Order of search: an explicit osdi_dir, the PDK's own osdi folder, then the
    ihp-sg13g2 osdi folder. Loading them explicitly makes the run independent of
    the PDK named in the user's ~/.spiceinit. Returns [] when none is found; the
    run then relies on ~/.spiceinit.
    """
    if osdi_dir is not None:
        candidates = [osdi_dir]
    else:
        candidates = [
            os.path.join(pdk_root, pdk, OSDI_SUBDIR),
            os.path.join(pdk_root, OSDI_FALLBACK_PDK, OSDI_SUBDIR),
        ]
    for folder in candidates:
        files = sorted(glob.glob(os.path.join(folder, "*.osdi")))
        if files:
            return files
    if osdi_dir is not None:
        raise FileNotFoundError(f"No .osdi files in {osdi_dir}")
    return []


# --------------------------------------------------------------------------- sweeps

Range = Tuple[float, float, float]


def check_range(name: str, values: Sequence[float]) -> Range:
    """Validate a (start, stop, step) sweep tuple. A single value is a one-point sweep."""
    values = tuple(float(v) for v in values)
    if len(values) == 1:
        return (values[0], values[0], 1.0)
    if len(values) != 3:
        raise ValueError(f"{name} takes START STOP STEP or a single value, got {len(values)} values")
    start, stop, step = values
    if step == 0:
        raise ValueError(f"{name}: step must not be zero")
    count = (stop - start) / step
    if count < -1e-9:
        raise ValueError(f"{name}: step {step} does not go from {start} to {stop}; flip its sign")
    if abs(count - round(count)) > 1e-6:
        raise ValueError(f"{name}: ({stop} - {start}) is not a whole number of steps of {step}")
    return values


def make_sweep(
    kind: DeviceKind,
    lengths: Optional[Iterable[float]] = None,
    vgs: Optional[Sequence[float]] = None,
    vds: Optional[Sequence[float]] = None,
    vbs: Optional[Sequence[float]] = None,
) -> TransistorSweep:
    """The device's default sweep (sweep_config) with any given axis replaced."""
    base = kind.default_sweep
    if lengths is not None:
        lengths = [float(x) for x in lengths]
        if not lengths or any(not (x > 0) for x in lengths):
            raise ValueError("lengths must be a non-empty list of positive values (meters)")
    return TransistorSweep(
        mos_type=kind.polarity,
        length=base.length if lengths is None else lengths,
        vgs=base.vgs if vgs is None else check_range("vgs", vgs),
        vds=base.vds if vds is None else check_range("vds", vds),
        vbs=base.vbs if vbs is None else check_range("vbs", vbs),
    )


# --------------------------------------------------------------------------- parameters

@dataclass(frozen=True)
class LutParameter:
    """One LUT key and the device operating-point names that may provide it.

    The first candidate the device exposes is used. id is the drain branch
    current of the sweep and has no candidates.
    """

    key: str
    candidates: Tuple[str, ...]
    description: str
    dtype: str = "float32"


PARAMETERS: Dict[str, LutParameter] = {p.key: p for p in [
    LutParameter("id", (), "Drain current (A)"),
    LutParameter("gm", ("gm",), "Transconductance (S)"),
    LutParameter("gmbs", ("gmbs", "gmb"), "Body transconductance (S)"),
    LutParameter("gds", ("gds",), "Output conductance (S)"),
    LutParameter("vth", ("vth",), "Threshold voltage (V)"),
    LutParameter("vdsat", ("vdsat", "vdss"), "Drain saturation voltage (V)"),
    LutParameter("cgg", ("cgg",), "Intrinsic gate capacitance, overlaps excluded (F)"),
    LutParameter("cgs", ("cgs",), "Intrinsic gate-source capacitance (F)"),
    LutParameter("cgd", ("cgd",), "Intrinsic gate-drain capacitance (F)"),
    LutParameter("cdd", ("cdd",), "Intrinsic drain self-capacitance (F)"),
    LutParameter("sid", ("sid",), "White drain-current noise (A^2/Hz)"),
    LutParameter("sfl", ("sfl",), "Flicker drain-current noise at 1 Hz (A^2/Hz)"),
    LutParameter("rg", ("rg",), "Gate resistance (Ohm)"),
    # Induced gate noise is tiny for one finger (1e-43 .. 1e-38): below the
    # float32 normal range, so it is stored in float64.
    # PSP evaluates sig at 1 kHz (its OP description says 1 Hz): S_ig(f) = sig * (f / 1 kHz)^2.
    LutParameter("sig", ("sig",), "Induced gate noise at 1 kHz (A^2/Hz, PSP sig)", "float64"),
    LutParameter("cigid", ("cigid",), "Gate-drain noise correlation (PSP cigid)"),
    # Overlap and junction capacitances. PSP keeps them out of cgg/cgs/cgd/cdd,
    # which are intrinsic only; the gate's total is cgg + cgsol + cgdol.
    LutParameter("cgsol", ("cgsol",), "Gate-source overlap capacitance (F)"),
    LutParameter("cgdol", ("cgdol",), "Gate-drain overlap capacitance (F)"),
    LutParameter("cjs", ("cjs",), "Source junction capacitance (F)"),
    LutParameter("cjd", ("cjd",), "Drain junction capacitance (F)"),
]}

# Saved always; a device that lacks one of them is an error.
REQUIRED_PARAMETERS = (
    "id", "gm", "gmbs", "gds", "vth", "vdsat",
    "cgg", "cgs", "cgd", "cdd", "sid", "sfl",
)
# Saved only when the device model exposes them.
OPTIONAL_PARAMETERS = ("rg", "sig", "cigid", "cgsol", "cgdol", "cjs", "cjd")


@dataclass(frozen=True)
class ResolvedParameters:
    keys: Tuple[str, ...]
    device_variables: Dict[str, str]
    absent_optional: Tuple[str, ...]

    @property
    def dtypes(self) -> Dict[str, str]:
        return {k: PARAMETERS[k].dtype for k in self.keys if PARAMETERS[k].dtype != "float32"}


def resolve_parameters(
    available: Iterable[str],
    required: Sequence[str] = REQUIRED_PARAMETERS,
    optional: Sequence[str] = OPTIONAL_PARAMETERS,
    instance: str = "the device",
) -> ResolvedParameters:
    """Map LUT keys to the operating-point names the device actually exposes."""
    available = {a.lower() for a in available}
    unknown = [k for k in list(required) + list(optional) if k not in PARAMETERS]
    if unknown:
        raise ValueError(f"Unknown LUT parameters: {', '.join(unknown)}")

    def pick(key):
        param = PARAMETERS[key]
        if not param.candidates:
            return ""
        for name in param.candidates:
            if name in available:
                return name
        return None

    keys, mapping, missing, absent = [], {}, [], []
    for key in required:
        name = pick(key)
        if name is None:
            missing.append(f"{key} (looked for {', '.join(PARAMETERS[key].candidates)})")
            continue
        keys.append(key)
        if name:
            mapping[key] = name
    if missing:
        raise ValueError(
            f"{instance} does not expose: {'; '.join(missing)}. "
            "Run with --dump-op-vars to see the names it does expose."
        )
    for key in optional:
        name = pick(key)
        if name is None:
            absent.append(key)
            continue
        keys.append(key)
        if name:
            mapping[key] = name
    return ResolvedParameters(tuple(keys), mapping, tuple(absent))


_SHOW_ROW = re.compile(r"^\s*(\S+)\s+(\S+)\s*$")


def parse_show_output(text: str, internal: str) -> Dict[str, str]:
    """Operating-point variables of one instance from ngspice 'show <instance>' output.

    Returns {} when the instance is not in the output (wrong internal path).
    """
    values: Dict[str, str] = {}
    inside = False
    for line in text.splitlines():
        row = _SHOW_ROW.match(line)
        if not row:
            if inside and not line.strip():
                break
            continue
        name, value = row.group(1).lower(), row.group(2)
        if name == "device":
            if inside:
                break
            inside = value.lower() == internal.lower()
            continue
        if inside and name != "model":
            values[name] = value
    return values


# --------------------------------------------------------------------------- metadata

def git_commit(path: str) -> Optional[str]:
    """HEAD of a git checkout, with -dirty when tracked files changed. None if not a checkout."""
    try:
        commit = subprocess.run(
            ["git", "-C", path, "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", path, "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return commit + ("-dirty" if dirty else "") if commit else None


def ngspice_version(simulator_path: str = "ngspice") -> Optional[str]:
    try:
        out = subprocess.run(
            [simulator_path, "-v"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        match = re.search(r"ngspice-\S+", line)
        if match:
            return match.group(0)
    return None


def kit_version() -> str:
    """__version__ from the package's __init__.py, read as text (works in script mode too)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__init__.py")
    try:
        with open(path) as handle:
            match = re.search(r'^__version__\s*=\s*"([^"]+)"', handle.read(), re.M)
    except OSError:
        return "unknown"
    return match.group(1) if match else "unknown"


def build_metadata(
    setup: SimulationSetup,
    kind: DeviceKind,
    sweep: TransistorSweep,
    *,
    pdk_root: str,
    corner_lib: str,
    osdi: Sequence[str],
    parameters: ResolvedParameters,
    pdk_commit: Optional[str] = None,
    kit_commit: Optional[str] = None,
    simulator_version: Optional[str] = None,
) -> Dict[str, object]:
    """Provenance stored in the npz next to the tables."""
    temperature_c = float(setup.temperature)
    return {
        "pdk": setup.pdk,
        "pdk_root": pdk_root,
        "pdk_commit": pdk_commit,
        "corner": setup.corner,
        "corner_lib": corner_lib,
        "osdi_files": list(osdi),
        "temperature_c": temperature_c,
        "temperature_k": temperature_c + 273.15,
        "model": kind.model,
        "instance": kind.internal,
        "device_parameters": setup.device.netlist_parameters(),
        "sweep": {
            "length": [float(x) for x in sweep.length],
            "vgs": tuple(float(x) for x in sweep.vgs),
            "vds": tuple(float(x) for x in sweep.vds),
            "vbs": tuple(float(x) for x in sweep.vbs),
        },
        "parameters_requested": list(parameters.keys),
        "device_variables": dict(parameters.device_variables),
        "optional_parameters_absent": list(parameters.absent_optional),
        "simulator_version": simulator_version,
        "kit_version": kit_version(),
        "kit_commit": kit_commit,
    }


def kit_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
