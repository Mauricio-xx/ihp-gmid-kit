# IHP gm/ID Design Kit

Analog IC design toolkit using the gm/ID methodology for the **IHP SG13G2 130nm BiCMOS PDK**
(and its CMOS-only variant, ihp-sg13cmos5l, for the lookup tables).

## Features

- **Lookup table generator** with comprehensive sweep coverage (76 lengths, 13 VBS points), selectable PDK, corner, temperature and reference device, and provenance metadata in every table
- **Design charts generator** for the gm/ID plots (fT, gain, ID/W, gm/W, plus γ and f_co when the LUT has noise)
- **Noise layer** (PSP `sid`/`sfl` → γ, f_co, Svg) reusable across analog blocks, not wired to one topology
- **Interactive tutorials** (Jupyter notebooks in English and Spanish)
- **Portable & self-contained** - includes vendorized mosplot library
- **Color-blind friendly** plots using Tol Bright palette

## Quick Start

### Prerequisites

1. **Python 3.9+** with numpy, scipy, matplotlib
2. **ngspice** installed and in PATH
3. **IHP-Open-PDK** with PDK_ROOT environment variable set

### Installation

```bash
git clone https://github.com/Mauricio-xx/ihp-gmid-kit.git
cd ihp-gmid-kit
pip install -r requirements.txt
```

### Generate Lookup Tables

LUT files are not included due to size (~200 MB). Generate them locally:

```bash
export PDK_ROOT=/path/to/IHP-Open-PDK

cd src/ihp_gmid
python lookup_generator.py --output-dir ../../data --n-process 4
```

Generation takes approximately 10-15 minutes. With no option the generator builds the
default tables: ihp-sg13g2, corner `mos_tt`, 27 C, a 1 um single-finger reference device and
the full sweep of `sweep_config.py`. Every setting can be changed (`--help` lists them):

```bash
# Reduced NMOS slice at 85 C in the slow corner, two lengths, VBS = 0 only
python lookup_generator.py --devices nmos --corner mos_ss --temperature 85 \
    --lengths 0.13e-6 1.04e-6 --vbs 0 --output ../../data/nmos_ss_85c

# Same device family from the CMOS-only PDK
python lookup_generator.py --pdk ihp-sg13cmos5l --devices nmos --output ../../data/cmos5l_nmos
```

The same options exist from Python: `lookup_generator.generate_lookup_table("nmos",
SimulationSetup(...), lengths=[...], output=...)`, with `SimulationSetup` and `ReferenceDevice`
from `ihp_gmid.lut_setup`.

The table stores the values of the reference device; the plotting and noise layers turn them
into densities by dividing by `w * m` from its `device_parameters` (`w` is the total width over
all `ng` fingers). Each `.npz` carries a `metadata` entry with the PDK, corner,
temperature, device parameters, sweep, the operating-point names used and the kit, PDK and
ngspice versions.

**RF devices.** Characterize an RF transistor (`--rfmode 1`, a multi-finger unit cell used
`m` times) as its own unit cell, e.g. `--w 10e-6 --ng 10 --rfmode 1`, not from the 1 um
default table: the gate resistance and the per-finger layout terms do not scale with `ng`.
A design then uses whole copies of that cell. At rfmode=1 the table capacitances and `sid`
do not cover everything the RF model adds; see
[docs/rf-capacitance-and-noise.md](docs/rf-capacitance-and-noise.md).

### Using the Lookup Tables

```python
import sys
import os

# Add vendor to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'vendor'))

from mosplot.plot import load_lookup_table, Mosfet

# Load NMOS lookup table
lookup_table = load_lookup_table("./data/sg13_lv_nmos.npz")

# Create Mosfet instance
nmos = Mosfet(
    lookup_table=lookup_table,
    mos="sg13_lv_nmos",
    vbs=0.0,
    vds=0.6,
    vgs=(0.3, 1.2)
)

# Plot gm/ID vs fT
nmos.plot_by_expression(
    x_expression=nmos.gmid_expression,
    y_expression=nmos.transist_frequency_expression,
    filtered_values=nmos.length,
    y_scale="log"
)
```

### Running the Tutorials

```bash
cd tutorials/cs_amplifier
jupyter notebook tutorial_en.ipynb  # English
jupyter notebook tutorial_es.ipynb  # Spanish
```

## Repository Structure

```
ihp-gmid-kit/
├── data/                      # Lookup tables (generated locally)
├── src/ihp_gmid/              # Main package
│   ├── design_charts.py       # Design charts generator
│   ├── lookup_generator.py    # Lookup table generator (CLI and API)
│   ├── lut_setup.py           # PDK, corner, device and metadata setup for the generator
│   ├── sweep_config.py        # Sweep parameters
│   └── noise/                 # Noise layer (device noise FoMs and topology noise)
│       └── rf_ild.py          # Inductively degenerated CS stage: input match and noise factor
├── tests/                     # Unit tests (no ngspice needed)
├── tutorials/cs_amplifier/    # CS amplifier tutorial
│   ├── tutorial_en.ipynb      # English notebook
│   ├── tutorial_es.ipynb      # Spanish notebook
│   └── design_script.py       # Automated design script
├── docs/                      # Notes on width accuracy, RF capacitance and noise
├── vendor/mosplot/            # Vendorized mosplot library
└── examples/                  # Usage examples
```

## Generating Design Charts

```bash
cd examples
python generate_design_charts.py
```

This generates the 4 fundamental gm/ID charts:
- fT vs gm/ID (intrinsic: gm / (2 pi cgg), overlaps excluded)
- Intrinsic Gain (gm/gds) vs gm/ID
- Current Density (ID/W) vs gm/ID
- Transconductance Density (gm/W) vs gm/ID

## Lookup Table Coverage

| Parameter | Range | Step | Points |
|-----------|-------|------|--------|
| VGS | 0 to 1.5V | 10mV | 151 |
| VDS | 0 to 1.5V | 50mV | 31 |
| VBS | 0 to -1.2V (NMOS), 0 to 1.2V (PMOS) | 100mV | 13 |
| Length | 0.13 to 9.88 um | 130nm | 76 |

Saved parameters: id, gm, gmbs, gds, vth, vdsat, cgg, cgs, cgd, cdd, sid, sfl, and when the
model exposes them rg (gate resistance), sig (induced gate noise at 1 kHz), cigid (gate-drain
noise correlation), cgsol and cgdol (gate overlap capacitances) and cjs and cjd (junction
capacitances). cgg, cgs, cgd and cdd are intrinsic; the total gate capacitance is
cgg + cgsol + cgdol (see [docs/rf-capacitance-and-noise.md](docs/rf-capacitance-and-noise.md)).
PSP names some of these differently (`gmb`, `vdss`); the generator asks the device which names
it has and fails if a required one is missing.

`sid`/`sfl` are PSP operating-point drain-current noise (white and 1 Hz flicker). They are not a frequency LUT. Device FoMs and topology NEF live in `src/ihp_gmid/noise/`.

```bash
# Gate: sid/sfl must match .noise before regenerating tables
python src/ihp_gmid/validate_noise.py
python src/ihp_gmid/validate_noise.py --model sg13_lv_pmos
```

## IHP SG13G2 PDK Notes

| Parameter | NMOS | PMOS |
|-----------|------|------|
| Model | sg13_lv_nmos | sg13_lv_pmos |
| L range | 0.13 - 10 um | 0.13 - 10 um |
| W range | 0.15 - 10 um | 0.15 - 10 um |
| VDS max | 1.5V | -1.5V |

## License

Apache License 2.0 - See [LICENSE](LICENSE)

This project includes [mosplot](https://github.com/medwatt/gmid) (Apache 2.0) - See [NOTICE](NOTICE)
