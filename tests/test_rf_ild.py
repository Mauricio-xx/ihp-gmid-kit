"""Inductively degenerated CS helper against an independent nodal solve. No ngspice, no LUT."""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from ihp_gmid.noise import rf_ild  # noqa: E402
from ihp_gmid.noise.physics import K_B  # noqa: E402

T0 = 290.0
TEMPERATURE = 300.15


class Circuit:
    """Small modified nodal analysis: R, L, C, VCCS, voltage sources and noise sources.

    Written independently of rf_ild: the source is an ideal voltage source with its own
    branch row, the output is the current through a 0 V source, and every noise
    transfer comes from one adjoint solve.
    """

    def __init__(self):
        self.nodes = {"0": -1}
        self.elements = []
        self.vsources = []
        self.noise = []          # (list of injection dicts, covariance function of w)

    def node(self, name):
        if name not in self.nodes:
            self.nodes[name] = len(self.nodes) - 1
        return self.nodes[name]

    def admittance(self, a, b, y_of_w):
        self.elements.append((self.node(a), self.node(b), y_of_w))

    def resistor(self, a, b, r, temperature):
        self.admittance(a, b, lambda w, r=r: 1 / r)
        g = 1 / r
        self.noise.append(([{a: 1.0, b: -1.0}], lambda w, g=g: np.array([[4 * K_B * temperature * g]])))

    def inductor(self, a, b, l):
        self.admittance(a, b, lambda w, l=l: 1 / (1j * w * l))

    def capacitor(self, a, b, c):
        self.admittance(a, b, lambda w, c=c: 1j * w * c)

    def vccs(self, out_p, out_n, ctl_p, ctl_n, g):
        """Current g * v(ctl_p, ctl_n) flowing from out_p through the element to out_n."""
        self.elements.append(("g", self.node(out_p), self.node(out_n), self.node(ctl_p), self.node(ctl_n), g))

    def vsource(self, p, n):
        self.vsources.append((self.node(p), self.node(n)))
        return len(self.vsources) - 1

    def matrix(self, w):
        n = len(self.nodes) - 1
        size = n + len(self.vsources)
        a = np.zeros((size, size), dtype=complex)

        def add(i, j, y):
            if i >= 0 and j >= 0:
                a[i, j] += y

        for element in self.elements:
            if element[0] == "g":
                _, op, on, cp, cn, g = element
                add(op, cp, g); add(op, cn, -g); add(on, cp, -g); add(on, cn, g)
            else:
                i, j, y_of_w = element
                y = y_of_w(w)
                add(i, i, y); add(j, j, y); add(i, j, -y); add(j, i, -y)
        for k, (p, m) in enumerate(self.vsources):
            row = n + k
            add(p, row, 1); add(row, p, 1)
            add(m, row, -1); add(row, m, -1)
        return a, n


def reference_solve(device, network, frequency, temperature):
    """Zin and noise figure of the same network from the independent Circuit."""
    c = Circuit()
    rs = network.r_s
    c.resistor("e", "a", rs, temperature)
    if network.r_lg > 0:
        c.resistor("a", "a2", network.r_lg, temperature)
    else:
        c.vsource("a", "a2")
    c.inductor("a2", "g", network.l_g)
    c.capacitor("g", "0", network.c_p)
    if device.r_g > 0:
        c.resistor("g", "gi", device.r_g, temperature)
    else:
        c.vsource("g", "gi")
    c.capacitor("gi", "s", device.c_gs + network.c_ex)
    c.vccs("d", "s", "gi", "s", device.gm)
    c.inductor("s", "sm", network.l_s)
    if network.r_ls > 0:
        c.resistor("sm", "0", network.r_ls, temperature)
    else:
        c.vsource("sm", "0")
    cascode = network.cascode
    if cascode is None:
        c.capacitor("gi", "d", device.c_gd)
        meter = c.vsource("d", "0")            # output: current from ground into the drain
        drain_node = "d"
    else:
        c.capacitor("gi", "x", device.c_gd)
        c.vsource("d", "x")                    # the input drain is node x
        c.capacitor("x", "0", cascode.c_x)
        c.vccs("o", "x", "0", "x", cascode.g_c)
        meter = c.vsource("o", "0")
        drain_node = "x"
        c.noise.append(([{"o": -1.0, "x": 1.0}], lambda w: np.array([[cascode.s_id]])))
    source = c.vsource("e", "0")

    s_ig = device.s_ig_1khz * (frequency / 1e3) ** 2
    cross = 1j * device.c_corr * math.sqrt(s_ig * device.s_id)
    # Gate noise leaves gi, half into s and half into the drain; drain noise from drain to s.
    c.noise.append((
        [{"gi": -1.0, "s": 0.5, drain_node: 0.5}, {drain_node: -1.0, "s": 1.0}],
        lambda w: np.array([[s_ig, cross], [np.conj(cross), device.s_id]]),
    ))

    w = 2 * math.pi * frequency
    a, n = c.matrix(w)
    rhs = np.zeros(a.shape[0], dtype=complex)
    rhs[n + source] = 1.0                       # e_s = 1 V
    x = np.linalg.solve(a, rhs)
    i_source = -x[n + source]                   # current delivered by e_s into node e
    v_a = x[c.nodes["a"]]
    z_in = v_a / i_source                       # impedance seen past R_s
    # The 0 V meter's branch current flows from its + node through the source to ground;
    # the output is the current into the drain from ground, the negative of that.
    gain = -x[n + meter]

    adjoint_rhs = np.zeros(a.shape[0], dtype=complex)
    adjoint_rhs[n + meter] = -1.0
    z = np.linalg.solve(a.T, adjoint_rhs)
    total = 0.0
    for injections, covariance in c.noise:
        h = np.array([sum(value * z[c.nodes[name]] for name, value in inj.items() if c.nodes[name] >= 0)
                      for inj in injections])
        total += float(np.real(h @ covariance(w) @ h.conj()))
    s_in = total / abs(gain) ** 2
    noise_factor = 1 + (s_in - 4 * K_B * temperature * rs) / (4 * K_B * T0 * rs)
    return complex(z_in), complex(gain), 10 * math.log10(noise_factor)


DEVICE = rf_ild.IldDevice(gm=0.05, c_gs=0.5e-12, s_id=4 * K_B * T0 * 0.05, c_gd=0.1e-12, r_g=5.0,
                          s_ig_1khz=2e-36, c_corr=0.4)
NETWORK = rf_ild.IldNetwork(l_g=10e-9, l_s=1e-9, r_s=50.0, r_lg=4.0, r_ls=1.0, c_p=0.2e-12, c_ex=0.1e-12)
CASCODE = rf_ild.Cascode(g_c=0.06, c_x=0.4e-12, s_id=1e-21)


def with_(obj, **changes):
    return type(obj)(**{**obj.__dict__, **changes})


class IndependentSolveTests(unittest.TestCase):
    def test_against_reference_solve(self):
        cases = [
            ("no cascode", DEVICE, NETWORK),
            ("cascode", DEVICE, with_(NETWORK, cascode=CASCODE)),
            ("r_g = 0, lossless coils", with_(DEVICE, r_g=0.0), with_(NETWORK, r_lg=0.0, r_ls=0.0)),
            ("r_g = 0, cascode", with_(DEVICE, r_g=0.0), with_(NETWORK, cascode=CASCODE)),
        ]
        for label, device, network in cases:
            for frequency in (0.5e9, 1e9, 2e9):
                with self.subTest(case=label, frequency=frequency):
                    result = rf_ild.analyse(device, network, frequency, TEMPERATURE)
                    z_in, gain, nf_db = reference_solve(device, network, frequency, TEMPERATURE)
                    self.assertLess(abs(result.z_in - z_in), 1e-6 * abs(z_in))
                    self.assertLess(abs(result.transconductance - gain), 1e-9 * abs(gain))
                    self.assertLess(abs(result.noise_figure_db - nf_db), 1e-3)
                    self.assertAlmostEqual(result.noise_factor - 1, sum(result.contributions.values()),
                                           places=12)


class ClosedFormTests(unittest.TestCase):
    def matched(self):
        frequency, rs, ls, gm, gamma = 1e9, 50.0, 1e-9, 0.05, 1.0
        w = 2 * math.pi * frequency
        c_gs = gm * ls / rs                     # wT L_s = R_s
        l_g = 1 / (w * w * c_gs) - ls           # series resonance at the frequency
        device = rf_ild.IldDevice(gm=gm, c_gs=c_gs, s_id=4 * K_B * T0 * gm * gamma)
        return device, rf_ild.IldNetwork(l_g=l_g, l_s=ls, r_s=rs), frequency, gamma

    def test_series_match(self):
        device, network, frequency, _ = self.matched()
        result = rf_ild.analyse(device, network, frequency, T0)
        self.assertAlmostEqual(result.z_in.real, 50.0, places=9)
        self.assertAlmostEqual(result.z_in.imag, 0.0, places=6)
        self.assertLess(result.s11_db, -100)

    def test_textbook_drain_noise(self):
        device, network, frequency, gamma = self.matched()
        result = rf_ild.analyse(device, network, frequency, T0)
        w, wt = 2 * math.pi * frequency, device.gm / device.c_gs
        expected = gamma * device.gm * network.r_s * (w / wt) ** 2
        self.assertAlmostEqual(result.contributions["drain"] / expected, 1.0, places=9)
        self.assertEqual(set(result.contributions), {"drain"})

    def test_gate_coil_loss_share(self):
        device, network, frequency, _ = self.matched()
        result = rf_ild.analyse(device, with_(network, r_lg=5.0), frequency, T0)
        self.assertAlmostEqual(result.contributions["L_g loss"], 5.0 / 50.0, places=12)

    def test_correlation_sign_and_scaling(self):
        device = with_(DEVICE, c_corr=0.4)
        plus = rf_ild.analyse(device, NETWORK, 1e9, TEMPERATURE).contributions
        minus = rf_ild.analyse(with_(device, c_corr=-0.4), NETWORK, 1e9, TEMPERATURE).contributions
        none = rf_ild.analyse(with_(device, c_corr=0.0), NETWORK, 1e9, TEMPERATURE).contributions
        self.assertAlmostEqual(plus["gate-drain correlation"], -minus["gate-drain correlation"], places=15)
        self.assertEqual(none["gate-drain correlation"], 0.0)
        self.assertAlmostEqual(device.s_ig(1e9) / device.s_ig(1e6), 1e6, places=6)
        self.assertEqual(device.s_ig(1e3), device.s_ig_1khz)


class BranchImpedanceTests(unittest.TestCase):
    def test_round_trip(self):
        frequency = 1e9
        bare = with_(NETWORK, l_g=0.0, r_lg=0.0, c_p=0.0)
        z_branch = rf_ild.analyse(DEVICE, bare, frequency, TEMPERATURE).z_in
        z_seen = rf_ild.analyse(DEVICE, NETWORK, frequency, TEMPERATURE).z_in
        z_needed = rf_ild.required_branch_impedance(NETWORK, frequency, z_target=z_seen)
        self.assertLess(abs(z_needed - z_branch), 1e-9 * abs(z_branch))


class ValidationTests(unittest.TestCase):
    def test_bad_values_rejected(self):
        with self.assertRaises(ValueError):
            rf_ild.IldDevice(gm=0.05, c_gs=0.5e-12, s_id=1e-21, c_corr=1.5)
        with self.assertRaises(ValueError):
            rf_ild.IldDevice(gm=0.0, c_gs=0.5e-12, s_id=1e-21)
        with self.assertRaises(ValueError):
            rf_ild.IldNetwork(l_g=10e-9, l_s=0.0)
        with self.assertRaises(ValueError):
            rf_ild.Cascode(g_c=-1.0)
        with self.assertRaises(ValueError):
            rf_ild.analyse(DEVICE, NETWORK, 0.0)

    def test_branch_impedance_inputs_rejected(self):
        with self.assertRaises(ValueError):
            rf_ild.required_branch_impedance(NETWORK, 0.0)
        frequency = 1e9
        series = NETWORK.r_lg + 1j * 2 * math.pi * frequency * NETWORK.l_g
        with self.assertRaises(ValueError):
            rf_ild.required_branch_impedance(NETWORK, frequency, z_target=series)


if __name__ == "__main__":
    unittest.main()
