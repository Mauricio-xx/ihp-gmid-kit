"""Generator setup: CLI, PDK paths, parameter mapping and metadata. No ngspice."""

import contextlib
import io
import os
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "vendor"))

from ihp_gmid import lookup_generator, lut_setup, sweep_config  # noqa: E402
from ihp_gmid.noise import physics  # noqa: E402
from mosplot.lookup_table_generator.simulators import NgspiceSimulator  # noqa: E402
from mosplot.plot.mosfet import Mosfet  # noqa: E402


SHOW_TEXT = """\
 PSPNQS103VA: A simulator independent device loaded with OSDI
     device    n.x1.nsg13_lv_nmos
      model x1:sg13g2_lv_nmos_psp_rf
          w                 1e-05
         nf                    10
        ids                 0.001
       vdss                   0.2
         gm                  0.01
        gmb                 0.002
        gds                 0.001
        vth                   0.4
        cgg                 1e-14
        cgs                 7e-15
        cgd                 3e-15
        cdd                 2e-15
         rg                  10.0
        sfl                 1e-13
        sid                 1e-22
        sig                 1e-39
      cigid                   0.5

"""


def _parse(argv):
    """parse_args, turning a parser error into its message."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            return lookup_generator.parse_args(argv)
        except SystemExit:
            return err.getvalue()


def _fake_pdk(root, pdk, corner_lib=True, osdi=()):
    models = os.path.join(root, pdk, lut_setup.MODELS_SUBDIR)
    os.makedirs(models, exist_ok=True)
    if corner_lib:
        open(os.path.join(models, lut_setup.CORNER_LIB_NAME), "w").close()
    if osdi:
        folder = os.path.join(root, pdk, lut_setup.OSDI_SUBDIR)
        os.makedirs(folder, exist_ok=True)
        for name in osdi:
            open(os.path.join(folder, name), "w").close()


class CliTests(unittest.TestCase):
    def test_defaults_match_the_previous_generator(self):
        args = _parse([])
        self.assertEqual(args.devices, "both")
        self.assertEqual(args.n_process, 4)
        self.assertEqual(args.output_dir, "../../data")
        setup = args.setup
        self.assertEqual(setup.pdk, "ihp-sg13g2")
        self.assertEqual(setup.corner, "mos_tt")
        self.assertEqual(setup.temperature, 27)
        # Same netlist parameters, same order, no rfmode: the default netlist is unchanged.
        self.assertEqual(list(setup.device.netlist_parameters().items()),
                         [("w", 1e-6), ("ng", 1), ("m", 1)])
        self.assertIsNone(args.lengths)
        self.assertIsNone(args.vgs)

    def test_rf_unit_cell_options(self):
        args = _parse(["--pdk", "ihp-sg13cmos5l", "--w", "10e-6", "--ng", "10", "--m", "1",
                       "--rfmode", "1", "--lengths", "0.13e-6", "--vbs", "0",
                       "--vds", "0", "1.5", "0.05", "--devices", "nmos", "--output", "x.npz",
                       "--corner", "mos_ss", "--temperature", "-40"])
        setup = args.setup
        self.assertEqual(setup.pdk, "ihp-sg13cmos5l")
        self.assertEqual(setup.corner, "mos_ss")
        self.assertEqual(setup.temperature, -40.0)
        self.assertEqual(setup.device.netlist_parameters(),
                         {"w": 10e-6, "ng": 10, "m": 1, "rfmode": 1})
        self.assertEqual(args.lengths, [0.13e-6])
        self.assertEqual(lut_setup.check_range("vbs", args.vbs), (0.0, 0.0, 1.0))

    def test_rejects_bad_input(self):
        self.assertIn("--output", _parse(["--output", "x.npz"]))  # devices defaults to both
        self.assertIn("invalid choice", _parse(["--pdk", "ihp-sg13g3"]))
        self.assertIn("invalid choice", _parse(["--rfmode", "2"]))
        self.assertIn("ng must be", _parse(["--ng", "0"]))
        self.assertIn("flip its sign", _parse(["--vgs", "0", "1.5", "-0.01"]))
        self.assertIn("whole number", _parse(["--vds", "0", "1.5", "0.07"]))
        self.assertIn("START STOP STEP", _parse(["--vgs", "0", "1.5"]))
        self.assertIn("--n-process", _parse(["--n-process", "0"]))


class PathTests(unittest.TestCase):
    def test_corner_lib_per_pdk(self):
        with tempfile.TemporaryDirectory() as root:
            for pdk in lut_setup.SUPPORTED_PDKS:
                _fake_pdk(root, pdk)
                self.assertEqual(
                    lut_setup.corner_lib_path(root, pdk),
                    os.path.join(root, pdk, "libs.tech", "ngspice", "models", "cornerMOSlv.lib"),
                )

    def test_missing_corner_lib_names_the_pdk(self):
        with tempfile.TemporaryDirectory() as root:
            _fake_pdk(root, "ihp-sg13g2")
            with self.assertRaises(FileNotFoundError) as ctx:
                lut_setup.corner_lib_path(root, "ihp-sg13cmos5l")
            self.assertIn("ihp-sg13cmos5l", str(ctx.exception))

    def test_osdi_search_order(self):
        with tempfile.TemporaryDirectory() as root:
            _fake_pdk(root, "ihp-sg13cmos5l")
            self.assertEqual(lut_setup.osdi_files(root, "ihp-sg13cmos5l"), [])
            _fake_pdk(root, "ihp-sg13g2", osdi=("psp103.osdi", "psp103_nqs.osdi"))
            # cmos5l ships none here: fall back to ihp-sg13g2's compiled models.
            fallback = lut_setup.osdi_files(root, "ihp-sg13cmos5l")
            self.assertEqual([os.path.basename(p) for p in fallback], ["psp103.osdi", "psp103_nqs.osdi"])
            self.assertTrue(all("ihp-sg13g2" in p for p in fallback))
            _fake_pdk(root, "ihp-sg13cmos5l", osdi=("psp103.osdi",))
            own = lut_setup.osdi_files(root, "ihp-sg13cmos5l")
            self.assertTrue(all("ihp-sg13cmos5l" in p for p in own))
            with self.assertRaises(FileNotFoundError):
                lut_setup.osdi_files(root, "ihp-sg13g2", osdi_dir=os.path.join(root, "nowhere"))

    def test_pdk_root_required(self):
        saved = os.environ.pop("PDK_ROOT", None)
        try:
            with self.assertRaises(EnvironmentError):
                lut_setup.resolve_pdk_root(None)
            self.assertEqual(lut_setup.resolve_pdk_root("/x"), "/x")
        finally:
            if saved is not None:
                os.environ["PDK_ROOT"] = saved


class SweepTests(unittest.TestCase):
    def test_defaults_come_from_sweep_config(self):
        kind = lut_setup.DEVICE_KINDS["pmos"]
        sweep = lut_setup.make_sweep(kind)
        ref = sweep_config.pmos_sweep
        self.assertEqual((sweep.length, sweep.vgs, sweep.vds, sweep.vbs),
                         (ref.length, ref.vgs, ref.vds, ref.vbs))

    def test_axes_replaced(self):
        kind = lut_setup.DEVICE_KINDS["nmos"]
        sweep = lut_setup.make_sweep(kind, lengths=[0.13e-6, 1.04e-6], vbs=[0])
        self.assertEqual(sweep.length, [0.13e-6, 1.04e-6])
        self.assertEqual(sweep.vbs, (0.0, 0.0, 1.0))
        self.assertEqual(sweep.vgs, sweep_config.nmos_sweep.vgs)
        with self.assertRaises(ValueError):
            lut_setup.make_sweep(kind, lengths=[])


class ParameterTests(unittest.TestCase):
    def test_show_output_parsed(self):
        names = lut_setup.parse_show_output(SHOW_TEXT, "n.x1.nsg13_lv_nmos")
        self.assertEqual(names["vdss"], "0.2")
        self.assertNotIn("device", names)
        self.assertNotIn("model", names)
        self.assertEqual(lut_setup.parse_show_output(SHOW_TEXT, "n.x1.nsg13_lv_pmos"), {})

    def test_psp_names_resolved(self):
        names = lut_setup.parse_show_output(SHOW_TEXT, "n.x1.nsg13_lv_nmos")
        resolved = lut_setup.resolve_parameters(names)
        self.assertEqual(resolved.keys, lut_setup.REQUIRED_PARAMETERS + ("rg", "sig", "cigid"))
        self.assertEqual(resolved.device_variables["vdsat"], "vdss")
        self.assertEqual(resolved.device_variables["gmbs"], "gmb")
        self.assertNotIn("id", resolved.device_variables)
        self.assertEqual(resolved.dtypes, {"sig": "float64"})

    def test_optional_only_when_exposed(self):
        names = {"gm", "gmb", "gds", "vth", "vdss", "cgg", "cgs", "cgd", "cdd", "sid", "sfl"}
        resolved = lut_setup.resolve_parameters(names)
        self.assertEqual(resolved.keys, lut_setup.REQUIRED_PARAMETERS)
        self.assertEqual(resolved.absent_optional,
                         ("rg", "sig", "cigid", "cgsol", "cgdol", "cjs", "cjd"))

    def test_overlap_and_junction_caps_saved_when_exposed(self):
        names = set(lut_setup.parse_show_output(SHOW_TEXT, "n.x1.nsg13_lv_nmos"))
        names |= {"cgsol", "cgdol", "cjs", "cjd", "cgb"}
        resolved = lut_setup.resolve_parameters(names)
        # The new keys come after the existing ones, so older key order is a prefix.
        self.assertEqual(resolved.keys, lut_setup.REQUIRED_PARAMETERS
                         + ("rg", "sig", "cigid", "cgsol", "cgdol", "cjs", "cjd"))
        for key in ("cgsol", "cgdol", "cjs", "cjd"):
            self.assertEqual(resolved.device_variables[key], key)
            self.assertEqual(lut_setup.PARAMETERS[key].dtype, "float32")
        self.assertNotIn("cgb", resolved.keys)
        self.assertEqual(resolved.absent_optional, ())

    def test_missing_required_is_an_error(self):
        names = {"gm", "gmb", "gds", "vth", "cgg", "cgs", "cgd", "cdd", "sid", "sfl"}
        with self.assertRaises(ValueError) as ctx:
            lut_setup.resolve_parameters(names, instance="n.x1.dev")
        self.assertIn("vdsat", str(ctx.exception))
        self.assertIn("n.x1.dev", str(ctx.exception))

    def test_simulator_saves_device_names(self):
        sim = NgspiceSimulator.__new__(NgspiceSimulator)  # no ngspice or PDK check
        sim.mos_spice_symbols = ("x1", "n.x1.nsg13_lv_nmos")
        sim.parameters_to_save = ["id", "vdsat", "gmbs"]
        sim.device_variables = {"vdsat": "vdss", "gmbs": "gmb"}
        sim.osdi_paths = None
        sim.temperature = 27
        sim.output_file_path = "out"
        lines = "\n".join(s for s in sim.setup_dc_simulation(sweep_config.nmos_sweep) if s)
        self.assertIn("save @n.x1.nsg13_lv_nmos[vdss]", lines)
        self.assertIn("save @n.x1.nsg13_lv_nmos[gmb]", lines)
        self.assertNotIn("[vdsat]", lines)


class MetadataTests(unittest.TestCase):
    def _metadata(self, temperature):
        setup = lut_setup.SimulationSetup(
            pdk="ihp-sg13cmos5l", temperature=temperature,
            device=lut_setup.ReferenceDevice(w=10e-6, ng=10, m=2, rfmode=1),
        )
        kind = lut_setup.DEVICE_KINDS["nmos"]
        sweep = lut_setup.make_sweep(kind, lengths=[0.13e-6], vbs=[0])
        resolved = lut_setup.resolve_parameters(
            lut_setup.parse_show_output(SHOW_TEXT, kind.internal))
        return setup, kind, lut_setup.build_metadata(
            setup, kind, sweep, pdk_root="/pdk", corner_lib="/pdk/lib", osdi=["/a.osdi"],
            parameters=resolved, pdk_commit="abc", kit_commit="def", simulator_version="ngspice-45",
        )

    def test_keys_and_values(self):
        setup, kind, meta = self._metadata(85)
        for key in ("pdk", "pdk_root", "pdk_commit", "corner", "corner_lib", "osdi_files",
                    "temperature_c", "temperature_k", "model", "instance", "device_parameters",
                    "sweep", "parameters_requested", "device_variables",
                    "optional_parameters_absent", "simulator_version", "kit_version", "kit_commit"):
            self.assertIn(key, meta)
        self.assertEqual(meta["pdk"], "ihp-sg13cmos5l")
        self.assertEqual(meta["corner"], "mos_tt")
        self.assertEqual(meta["instance"], "n.x1.nsg13_lv_nmos")
        self.assertEqual(meta["device_parameters"], {"w": 10e-6, "ng": 10, "m": 2, "rfmode": 1})
        self.assertEqual(meta["sweep"]["length"], [0.13e-6])
        self.assertEqual(meta["kit_version"], lut_setup.kit_version())
        self.assertNotEqual(meta["kit_version"], "unknown")
        self.assertEqual(setup.description(kind), "IHP SG13CMOS5L LV NMOS")

    def test_temperature_consistent_with_noise_layer(self):
        _, _, meta = self._metadata(85)
        self.assertEqual(meta["temperature_c"], 85.0)
        self.assertAlmostEqual(physics.kelvin_from_lut(meta), meta["temperature_k"], places=12)
        self.assertAlmostEqual(physics.kelvin_from_lut({"temperature_c": 85.0}),
                               meta["temperature_k"], places=12)
        # A table that carries metadata in its model block still reads the right T.
        table = {"sg13_lv_nmos": {"metadata": meta, "temperature_k": meta["temperature_k"]},
                 "metadata": meta}
        self.assertAlmostEqual(physics.kelvin_from_lut(table), 358.15, places=12)


class WidthTests(unittest.TestCase):
    def test_width_counts_multiplier(self):
        mos = Mosfet.__new__(Mosfet)
        mos.parameters = []
        mos.device_parameters = {"w": 10e-6, "ng": 10, "m": 3}
        self.assertAlmostEqual(mos.compute_device_width(), 30e-6)
        mos.device_parameters = {"w": 1e-6, "ng": 1}
        self.assertAlmostEqual(mos.compute_device_width(), 1e-6)


if __name__ == "__main__":
    unittest.main()
