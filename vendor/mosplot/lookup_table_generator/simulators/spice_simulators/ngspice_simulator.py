# Modified by the IHP gm/ID Design Kit project; see NOTICE and the git history for the changes.
# imports <<<
import os
import tempfile

import numpy as np

from .base_simulator import BaseSimulator
from .parsers.ngspice import parse_file
# >>>

# LUT key -> device operating-point name where the two differ or are common.
# PSP names the body transconductance gmb; the LUT key stays gmbs (mosplot).
DEFAULT_DEVICE_VARIABLES = {
    "weff": "weff", "vth": "vth", "vdsat": "vdsat", "vdssat": "vdssat",
    "gm": "gm", "gmbs": "gmb", "gds": "gds",
    "cgg": "cgg", "cgs": "cgs", "cbg": "cbg", "cgd": "cgd", "cdd": "cdd",
    "sid": "sid", "sfl": "sfl",
}

class NgspiceSimulator(BaseSimulator):
    def __init__(
        self,
        *,
        temperature=27,
        raw_spice=None,
        lib_mappings=None,
        include_paths=None,
        osdi_paths=None,
        simulator_path="ngspice",
        mos_spice_symbols=("m1", "m1"),
        device_parameters={"w": 10e-6},
        parameters_to_save=["weff", "id", "vth", "vdsat", "vdssat", "gm", "gmbs", "gds", "cgg", "cgs", "cgb", "cgd", "cdd"],
        device_variables=None,
        parameter_dtypes=None,
    ):
        super().__init__(
                raw_spice=raw_spice,
                temperature=temperature,
                lib_mappings=lib_mappings,
                include_paths=include_paths,
                simulator_path=simulator_path,
                mos_spice_symbols=mos_spice_symbols,
                device_parameters=device_parameters,
                parameters_to_save=parameters_to_save,
        )
        self.osdi_paths = osdi_paths
        self._init_config["osdi_paths"] = osdi_paths
        # LUT key -> device operating-point name, for keys whose name differs.
        self.device_variables = dict(device_variables or {})
        self._init_config["device_variables"] = device_variables
        # LUT key -> numpy dtype name; float32 when not listed.
        self.parameter_dtypes = dict(parameter_dtypes or {})
        self._init_config["parameter_dtypes"] = parameter_dtypes

    def make_temp_files(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.input_file_path = os.path.join(self.tmp_dir, "input.txt")
        self.log_file_path = os.path.join(self.tmp_dir, "log.txt")
        self.output_file_path = os.path.join(self.tmp_dir, "output.txt")

    def build_simulation_command(self, verbose):
        if verbose:
            return [self.simulator_path, "-b", self.input_file_path]
        return [self.simulator_path, "-b", "-o", self.log_file_path, self.input_file_path]

    def setup_op_simulation(self, sweep):
        osdi = None
        if self.osdi_paths:
            osdi = "\n".join([f"pre_osdi {p}" for p in self.osdi_paths])
        return [
            f".options TEMP = {self.temperature}",
            f".options TNOM = {self.temperature}",
            ".control",
            osdi,
            "op",
            "show all",
            ".endc",
            ".end",
        ]

    def setup_dc_simulation(self, sweep):
        symbol = self.mos_spice_symbols[1]
        variables = dict(DEFAULT_DEVICE_VARIABLES)
        variables.update(self.device_variables)
        # key -> [save command, candidate output column names]. ngspice names an
        # instance vector v(@...), @... or i(@...) depending on the unit it infers.
        self.parameter_table = {}
        for key in self.parameters_to_save:
            if key == "id":
                self.parameter_table["id"] = ["save i(vds)", ("i(i_vds)",)]
                continue
            ref = f"@{symbol}[{variables.get(key, key)}]"
            self.parameter_table[key] = [f"save {ref}", (f"v({ref})", ref, f"i({ref})")]
        vgs_start, vgs_stop, vgs_step = sweep.vgs
        vds_start, vds_stop, vds_step = sweep.vds
        analysis_string = f"dc VDS {vds_start} {vds_stop} {vds_step} VGS {vgs_start} {vgs_stop} {vgs_step}"
        osdi = None
        if self.osdi_paths:
            osdi = "\n".join([f"pre_osdi {p}" for p in self.osdi_paths])
        polarity = "-" if sweep.mos_type == "nmos" else ""
        return [
            f".options TEMP = {self.temperature}",
            f".options TNOM = {self.temperature}",
            ".control",
            osdi,
            "\n".join([val[0] for val in self.parameter_table.values()]),
            analysis_string,
            f"let i_vds = {polarity}i(vds)",
            f"write {self.output_file_path} all",
            ".endc",
            ".end",
        ]

    def parse_output(self):
        analysis, _ = parse_file(self.output_file_path)
        return analysis

    def _column(self, key, column_names):
        for name in self.parameter_table[key][1]:
            if name in column_names:
                return name
        raise KeyError(
            f"ngspice wrote no column for '{key}' (looked for {', '.join(self.parameter_table[key][1])})"
        )

    def extract_parameters(self, analysis, n_vgs, n_vds):
        results = {}
        column_names = analysis[0].dtype.names
        data = analysis[0]
        for p in self.parameter_table.keys():
            col_name = self._column(p, column_names)
            results[p] = np.array(data[col_name]).reshape(n_vgs, n_vds)
        return results

    def save_parameters(self, analysis, transistor_type, length, vbs, lookup_table, n_vgs, n_vds):
        results = self.extract_parameters(analysis, n_vgs, n_vds)
        for p, res in results.items():
            lookup_table[transistor_type][p][length][vbs] = res
