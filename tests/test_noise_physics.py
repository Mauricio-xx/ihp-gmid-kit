"""Formula and topology audits. No ngspice, no LUT."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from ihp_gmid.noise import physics
from ihp_gmid.noise.topology import assemble
from ihp_gmid.noise.types import DeviceOperatingPoint
from ihp_gmid.noise.topologies import cs_active_load, cs_ideal_load


def _point(name, gm, sid, sfl, width=10e-6, length=0.13e-6, ident=None):
    if ident is None:
        ident = gm / 10.0
    return DeviceOperatingPoint(
        name=name,
        length=length,
        width=width,
        width_ref=10e-6,
        gm=gm,
        drain_current=ident,
        sid=sid,
        sfl=sfl,
        temperature_k=300.15,
        gmid=gm / ident,
    )


class PhysicsTests(unittest.TestCase):
    def test_gamma_classic(self):
        gm = 1e-3
        temperature_k = 300.15
        sid = (2.0 / 3.0) * 4 * physics.K_B * temperature_k * gm
        g = physics.gamma(sid, gm, temperature_k, gm / 10)
        self.assertAlmostEqual(float(g), 2.0 / 3.0, places=12)

    def test_fco_ef1(self):
        self.assertAlmostEqual(float(physics.flicker_corner(2e-16, 1e-23)), 2e7)

    def test_width_scale(self):
        sid_w = physics.scale_current_psd(4e-23, 20e-6, 10e-6)
        self.assertAlmostEqual(float(sid_w), 8e-23)

    def test_svg_scales_as_1_over_w(self):
        gm0, sid0 = 1e-3, 4e-23
        svg0 = physics.svg_thermal(sid0, gm0)
        gm1 = physics.scale_gm(gm0, 40e-6, 10e-6)
        sid1 = physics.scale_current_psd(sid0, 40e-6, 10e-6)
        svg1 = physics.svg_thermal(sid1, gm1)
        self.assertAlmostEqual(float(svg0 / svg1), 4.0, places=12)

    def test_masks_dead_gm(self):
        self.assertTrue(np.isnan(physics.gamma(1e-30, 0.0, 300.0, 0.0)))


class TopologyTests(unittest.TestCase):
    def test_ideal_cs_nef_is_one(self):
        topo = cs_ideal_load(_point("Min", 2e-4, 3e-24, 1e-16))
        self.assertAlmostEqual(topo.nef, 1.0, places=12)
        self.assertEqual(topo.input_name, "Min")

    def test_active_load_nef(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        load = _point("Mload", 1e-4, 3e-24, 2e-16)
        topo = cs_active_load(inp, load)
        expected = (inp.gamma * inp.gm + load.gamma * load.gm) / (inp.gamma * inp.gm)
        self.assertAlmostEqual(topo.nef, expected, places=12)
        self.assertGreater(topo.svg_th, cs_ideal_load(inp).svg_th)

    def test_thermal_gm_inverts_svg(self):
        topo = cs_ideal_load(_point("Min", 2e-4, 3e-24, 1e-16))
        spec = 1e-16
        gm_need = topo.gm_for_thermal_density(spec)
        svg = 4 * physics.K_B * 300.15 * topo.input.gamma / gm_need
        self.assertAlmostEqual(svg, spec, places=16)

    def test_report_is_auditable(self):
        report = cs_ideal_load(_point("Min", 2e-4, 3e-24, 1e-16)).report()
        self.assertIn("nef", report)
        self.assertIn("contributors", report)
        self.assertEqual(report["contributors"][0]["name"], "Min")
        self.assertEqual(report["contributors"][0]["h"], 1.0)

    def test_default_transfer_is_one(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        load = _point("Mload", 1e-4, 3e-24, 2e-16)
        topo = assemble([inp, load], "Min")
        self.assertEqual(topo.transfer("Min"), 1.0)
        self.assertEqual(topo.transfer("Mload"), 1.0)
        unweighted = (inp.gamma * inp.gm + load.gamma * load.gm) / (inp.gamma * inp.gm)
        self.assertAlmostEqual(topo.nef, unweighted, places=12)

    def test_h_weights_nef_svg_and_rms(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        casc = _point("Mc", 4e-4, 8e-24, 4e-16)
        h_c = 0.05
        topo = assemble(
            [inp.as_contributor("Min"), casc.as_contributor("Mc", h=h_c)],
            "Min",
        )
        expected_nef = (inp.gamma * inp.gm + h_c**2 * casc.gamma * casc.gm) / (
            inp.gamma * inp.gm
        )
        expected_svg = (inp.sid + h_c**2 * casc.sid) / (inp.gm**2)
        self.assertAlmostEqual(topo.nef, expected_nef, places=12)
        self.assertAlmostEqual(topo.svg_th, expected_svg, places=16)
        self.assertAlmostEqual(topo.svg(1e6), (inp.sid + inp.sfl / 1e6 + h_c**2 * (casc.sid + casc.sfl / 1e6)) / (inp.gm**2), places=16)
        via_map = assemble([inp, casc], "Min", transfer={"Mc": h_c})
        self.assertAlmostEqual(via_map.nef, expected_nef, places=12)
        self.assertAlmostEqual(via_map.vn_rms(1.0, 1e6), topo.vn_rms(1.0, 1e6), places=16)

    def test_h_zero_drops_device(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        load = _point("Mload", 1e-4, 3e-24, 2e-16)
        muted = assemble([inp, load], "Min", transfer={"Mload": 0.0})
        self.assertAlmostEqual(muted.nef, 1.0, places=12)
        self.assertAlmostEqual(muted.svg_th, cs_ideal_load(inp).svg_th, places=16)

    def test_unknown_transfer_name_raises(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        with self.assertRaises(ValueError):
            assemble([inp], "Min", transfer={"Mx": 0.1})

    def test_nonfinite_h_raises(self):
        inp = _point("Min", 2e-4, 4e-24, 1e-16)
        with self.assertRaises(ValueError):
            inp.as_contributor("Min", h=float("nan"))


if __name__ == "__main__":
    unittest.main()
