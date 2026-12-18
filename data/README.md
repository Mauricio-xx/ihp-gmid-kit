# Lookup Tables

MOSFET characterization lookup tables for the IHP SG13G2 130nm PDK (default) or ihp-sg13cmos5l.

**Note:** LUT files are not included in this repository due to size (~200 MB total). You must generate them locally using the provided scripts.

## Generating Lookup Tables

Requirements:
- IHP-Open-PDK installed
- ngspice in PATH
- PDK_ROOT environment variable set

```bash
export PDK_ROOT=/path/to/IHP-Open-PDK

cd src/ihp_gmid
python lookup_generator.py --output-dir ../../data --n-process 4
```

Generation takes approximately 10-15 minutes with 4 parallel processes. PDK, corner,
temperature, reference device and sweep can be changed from the command line; see the
main README and `python lookup_generator.py --help`.

## Output Files

| File | Description | Size |
|------|-------------|------|
| `sg13_lv_nmos.npz` | Low-voltage NMOS characterization | ~97 MB |
| `sg13_lv_pmos.npz` | Low-voltage PMOS characterization | ~102 MB |

## Sweep Parameters

| Parameter | Range | Step | Points |
|-----------|-------|------|--------|
| VGS | 0 to 1.5V | 10mV | 151 |
| VDS | 0 to 1.5V | 50mV | 31 |
| VBS | 0 to -1.2V (NMOS), 0 to 1.2V (PMOS) | 100mV | 13 |
| Length | 0.13 to 9.88 um | 130nm | 76 |

## Saved Parameters

- id (drain current)
- gm (transconductance)
- gmbs (body transconductance; PSP OP name is gmb)
- gds (output conductance)
- vth (threshold voltage)
- vdsat (saturation voltage; PSP OP name is vdss)
- cgg, cgs, cgd (gate capacitances for fT calculation)
- cdd (drain self-capacitance)
- sid (white drain-current noise, A^2/Hz)
- sfl (flicker drain-current noise at 1 Hz, A^2/Hz)
- rg, sig, cigid (gate resistance, induced gate noise, gate-drain noise correlation), only when
  the device model exposes them. rg is the gate resistance of the whole reference instance, not a
  density: it falls as 1/m with parallel copies, while sig scales with them like sid. cigid is a
  dimensionless coefficient. PSP reports rg at rfmode=0 too, so the default tables carry it.
  rg holds only for the characterized w and ng (it is tabulated per L): it does not scale with
  width or finger count the way the densities do, so another geometry needs its own table
- temperature_c / temperature_k (needed for γ)
- metadata (PDK, corner, temperature, device parameters, sweep, versions)

A parameter that is constant over the whole table (for example rg, which does not depend on
bias) is stored as a one-element array. Values are those of the reference device in `device_parameters`;
densities divide by its `w * m`.
