"""Inductively degenerated common-source stage: input match and noise factor.

Plain numbers in, numbers out, like the rest of the noise layer: no LUT, SPICE or
technology constant. The one fixed frequency is SIG_REFERENCE_HZ, the 1 kHz at which
PSP evaluates sig; it is a model convention, not a design value. Every other value
is an argument, already scaled to the design (all device values are those of the
whole input device).

Network, solved exactly at one frequency (a nodal solve of 2 to 4 nodes):

    e_s, R_s --- R_lg --- L_g ---+--- r_g ---+ gi
                                 |           |
                                C_p         C_gs + C_ex (gi to s), C_gd (gi to the drain)
                                 |           |  gm v(gi, s) from the drain to s
                                gnd          s --- L_s --- R_ls --- gnd

Without a cascode the drain is at AC ground and the output is the current into the
drain of the input device. With a cascode the drain is node x: it carries C_x to ground and
the cascode's input conductance g_c (its gm + gmb, plus gds if wanted), and the
output is the cascode's drain current.

Noise sources: R_lg, r_g and R_ls at the circuit temperature; the drain current
noise s_id (drain to source); the induced gate noise
S_ig(f) = s_ig_1khz (f / 1 kHz)^2, which leaves the internal gate and returns half
through the source and half through the drain, as in PSP's noise network; their
correlation <i_g i_d*> = +j c_corr sqrt(S_ig s_id), with i_g leaving the gate and
i_d flowing from drain to source; the cascode's drain current noise.
For a PSP device pass s_ig_1khz = sig and c_corr = cigid from the table as they
are: PSP evaluates sig at 1 kHz (see docs/rf-capacitance-and-noise.md), and with
this sign convention the helper reproduces ngspice's noise figure of a PSP stage.

The noise factor is referred to a source at T0 = 290 K (IEEE definition):

    F = 1 + (S_in - 4 k T_s R_s) / (4 k T0 R_s)

with S_in the output noise divided by |output current per volt of e_s|^2. The noise of
R_s at its own temperature T_s cancels, so F does not depend on T_s. With
C_p = C_gd = r_g = 0, no losses and no gate noise, at the series resonance with
wT L_s = R_s (wT = gm / C_gs), the drain share of F - 1 reduces to the textbook
gamma gm R_s (w / wT)^2 with gamma = s_id / (4 k T0 gm) (Shaeffer and Lee, IEEE
JSSC 32(5), 1997).

What it leaves out: the load and everything after the output current, bias
networks, the body effect and gds of the input device, and any term the device
values do not carry (for RF cells, see docs/rf-capacitance-and-noise.md). It is a
sizing aid; check the final stage with a circuit simulator.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional

import numpy as np

from .physics import K_B, celsius_to_kelvin, DEFAULT_TEMPERATURE_C

T0_K = 290.0
SIG_REFERENCE_HZ = 1e3


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class IldDevice:
    """Input device at its operating point, scaled to the design width.

    c_gs and c_gd are the total small-signal capacitances, overlaps included, not
    the table's intrinsic cgs and cgd. From the table keys: c_gd = cgd + cgdol and
    c_gs = (cgg + cgsol + cgdol) - c_gd. Passing cgg or cgs alone undercounts the
    input capacitance several times over. For an rfmode=1 cell take them from an AC
    run of the cell instead: c_gd = C_gd and c_gs = C_in - C_gd (see
    docs/rf-capacitance-and-noise.md).

    s_ig_1khz is the induced gate noise at 1 kHz (A^2/Hz); c_corr is the imaginary
    part of the gate-drain noise correlation coefficient.
    """

    gm: float
    c_gs: float
    s_id: float
    c_gd: float = 0.0
    r_g: float = 0.0
    s_ig_1khz: float = 0.0
    c_corr: float = 0.0

    def __post_init__(self) -> None:
        _require(self.gm > 0, f"gm must be positive, got {self.gm}")
        _require(self.c_gs > 0, f"c_gs must be positive, got {self.c_gs}")
        for name in ("s_id", "c_gd", "r_g", "s_ig_1khz"):
            value = getattr(self, name)
            _require(value >= 0, f"{name} must not be negative, got {value}")
        _require(abs(self.c_corr) <= 1, f"c_corr must lie in [-1, 1], got {self.c_corr}")

    def s_ig(self, frequency: float) -> float:
        """Induced gate noise at frequency (A^2/Hz), low-frequency form of PSP."""
        return self.s_ig_1khz * (frequency / SIG_REFERENCE_HZ) ** 2


@dataclass(frozen=True)
class Cascode:
    """Common-gate device on the input drain, gate at AC ground."""

    g_c: float
    c_x: float = 0.0
    s_id: float = 0.0

    def __post_init__(self) -> None:
        _require(self.g_c > 0, f"g_c must be positive, got {self.g_c}")
        _require(self.c_x >= 0, f"c_x must not be negative, got {self.c_x}")
        _require(self.s_id >= 0, f"s_id must not be negative, got {self.s_id}")


@dataclass(frozen=True)
class IldNetwork:
    """Coils, their series losses, the source and the extra capacitances.

    c_p is the shunt capacitance at the gate node (pad, protection, wiring); c_ex
    an added gate-source capacitance.
    """

    l_g: float
    l_s: float
    r_s: float = 50.0
    r_lg: float = 0.0
    r_ls: float = 0.0
    c_p: float = 0.0
    c_ex: float = 0.0
    cascode: Optional[Cascode] = None

    def __post_init__(self) -> None:
        _require(self.r_s > 0, f"r_s must be positive, got {self.r_s}")
        _require(self.l_s > 0, f"l_s must be positive, got {self.l_s}")
        for name in ("l_g", "r_lg", "r_ls", "c_p", "c_ex"):
            value = getattr(self, name)
            _require(value >= 0, f"{name} must not be negative, got {value}")


@dataclass(frozen=True)
class IldResult:
    """transconductance is the output current per volt of source EMF; contributions
    holds each noise source's share of F - 1 (the source's own noise is not listed)."""

    frequency: float
    z_in: complex
    s11_db: float
    transconductance: complex
    noise_factor: float
    noise_figure_db: float
    contributions: Mapping[str, float] = field(default_factory=dict)


def analyse(
    device: IldDevice,
    network: IldNetwork,
    frequency: float,
    temperature_k: float = celsius_to_kelvin(DEFAULT_TEMPERATURE_C),
) -> IldResult:
    """Input impedance, S11, output transconductance and noise factor at one frequency."""
    _require(frequency > 0, f"frequency must be positive, got {frequency}")
    w = 2 * math.pi * frequency
    cascode = network.cascode

    # Nodes: gate node G, internal gate gi (merged with G when r_g = 0), source s,
    # cascode node x. The drain is ground when there is no cascode.
    gate = 0
    gi = 1 if device.r_g > 0 else gate
    source = gi + 1
    drain = source + 1 if cascode else None
    size = source + (2 if cascode else 1)
    matrix = np.zeros((size, size), dtype=complex)

    def stamp(a: Optional[int], b: Optional[int], y: complex) -> None:
        for node in (a, b):
            if node is not None:
                matrix[node, node] += y
        if a is not None and b is not None:
            matrix[a, b] -= y
            matrix[b, a] -= y

    y_source = 1 / (network.r_s + network.r_lg + 1j * w * network.l_g)
    y_ls = 1 / (network.r_ls + 1j * w * network.l_s)
    stamp(gate, None, y_source + 1j * w * network.c_p)
    if device.r_g > 0:
        stamp(gate, gi, 1 / device.r_g)
    stamp(gi, source, 1j * w * (device.c_gs + network.c_ex))
    stamp(gi, drain, 1j * w * device.c_gd)
    stamp(source, None, y_ls)
    # gm v(gi, s) leaves the drain and enters the source.
    matrix[source, gi] -= device.gm
    matrix[source, source] += device.gm
    if cascode:
        matrix[drain, gi] += device.gm
        matrix[drain, source] -= device.gm
        stamp(drain, None, cascode.g_c + 1j * w * cascode.c_x)
    inverse = np.linalg.inv(matrix)

    def output(injection: Dict[int, complex], direct: complex = 0.0) -> complex:
        """Output current per unit current injected into the given nodes.

        Without a cascode the output is the current from AC ground into the drain:
        the channel current minus what C_gd carries back to the gate. direct is the
        part of a noise source that flows from the grounded drain itself.
        """
        rhs = np.zeros(size, dtype=complex)
        for node, value in injection.items():
            rhs[node] += value
        v = inverse @ rhs
        if cascode:
            return -cascode.g_c * v[drain] + direct
        return device.gm * (v[gi] - v[source]) - 1j * w * device.c_gd * v[gi] + direct

    h_signal = output({gate: y_source})          # source EMF of 1 V as a Norton current
    z_device = 1 / (1 / inverse[gate, gate] - y_source)
    z_in = network.r_lg + 1j * w * network.l_g + z_device
    gamma_in = (z_in - network.r_s) / (z_in + network.r_s)

    # Drain noise flows from drain to source. Induced gate noise leaves gi and returns
    # half through the source and half through the drain.
    if cascode:
        h_drain = output({source: 1.0, drain: -1.0})
        h_gate = output({gi: -1.0, source: 0.5, drain: 0.5})
    else:
        h_drain = output({source: 1.0}, direct=1.0)
        h_gate = output({gi: -1.0, source: 0.5}, direct=-0.5)
    s_ig = device.s_ig(frequency)
    correlation = 1j * device.c_corr * math.sqrt(s_ig * device.s_id)

    four_k = 4 * K_B
    powers: Dict[str, float] = {}
    if network.r_lg > 0:
        powers["L_g loss"] = four_k * temperature_k * network.r_lg * abs(h_signal) ** 2
    if device.r_g > 0:
        powers["gate resistance"] = (four_k * temperature_k / device.r_g
                                     * abs(output({gate: -1.0, gi: 1.0})) ** 2)
    if network.r_ls > 0:
        powers["L_s loss"] = (four_k * temperature_k * network.r_ls
                              * abs(y_ls * output({source: 1.0})) ** 2)
    powers["drain"] = device.s_id * abs(h_drain) ** 2
    if s_ig > 0:
        powers["induced gate"] = s_ig * abs(h_gate) ** 2
        powers["gate-drain correlation"] = 2 * float(np.real(h_gate * np.conj(h_drain) * correlation))
    if cascode and cascode.s_id > 0:
        # From the cascode drain to x: it reaches the output directly and through x.
        powers["cascode"] = cascode.s_id * abs(1 + output({drain: 1.0})) ** 2

    # F - 1 is the added output noise over that of R_s at T0. The noise of R_s at
    # its own temperature cancels in the IEEE definition and is not listed.
    reference = four_k * T0_K * network.r_s * abs(h_signal) ** 2
    shares = {name: float(p / reference) for name, p in powers.items()}
    noise_factor = 1 + sum(shares.values())
    return IldResult(
        frequency=frequency,
        z_in=complex(z_in),
        s11_db=20 * math.log10(abs(gamma_in)) if gamma_in != 0 else float("-inf"),
        transconductance=complex(h_signal),
        noise_factor=float(noise_factor),
        noise_figure_db=10 * math.log10(noise_factor),
        contributions=shares,
    )


def required_branch_impedance(
    network: IldNetwork, frequency: float, z_target: Optional[complex] = None
) -> complex:
    """Impedance the device branch must show at the gate node for the source to see z_target.

    The branch is everything right of C_p (r_g, the device and L_s). With the coils and
    C_p fixed this is the first step of sizing: it sets what the device must provide.
    z_target defaults to r_s (a conjugate match to a real source).
    """
    _require(frequency > 0, f"frequency must be positive, got {frequency}")
    w = 2 * math.pi * frequency
    target = network.r_s if z_target is None else z_target
    z_node = target - network.r_lg - 1j * w * network.l_g
    _require(z_node != 0, "z_target equals the series L_g branch (R_lg + j w L_g): "
             "the device branch would have to be a short at the gate node")
    y_branch = 1 / z_node - 1j * w * network.c_p
    _require(y_branch != 0, "C_p alone already gives z_target at the gate node: "
             "the device branch would have to be an open circuit")
    return complex(1 / y_branch)
