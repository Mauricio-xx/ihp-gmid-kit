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

| File | Description |
|------|-------------|
| `sg13_lv_nmos.npz` | Low-voltage NMOS characterization |
| `sg13_lv_pmos.npz` | Low-voltage PMOS characterization |

Each full default table is on the order of 100 MB; the size grows with the number of keys the
model exposes.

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
- cgg, cgs, cgd (intrinsic gate capacitances; overlaps are not included)
- cdd (intrinsic drain self-capacitance)
- sid (white drain-current noise of the channel, A^2/Hz)
- sfl (flicker drain-current noise at 1 Hz, A^2/Hz)
- rg, sig, cigid (gate resistance, induced gate noise, gate-drain noise correlation), only when
  the device model exposes them. rg is the gate resistance of the whole reference instance, not a
  density: it falls as 1/m with parallel copies, while sig scales with them like sid. cigid is a
  dimensionless coefficient. PSP reports rg at rfmode=0 too, so the default tables carry it.
  rg holds only for the characterized w and ng (it is tabulated per L): it does not scale with
  width or finger count the way the densities do, so another geometry needs its own table.
  sig is the induced gate noise at 1 kHz, not 1 Hz: scale it as sig * (f / 1 kHz)^2
- cgsol, cgdol, cjs, cjd (gate-source and gate-drain overlap capacitances, source and drain
  junction capacitances), only when the device model exposes them. The total gate capacitance
  is cgg + cgsol + cgdol, the gate-drain total cgd + cgdol, the drain total cdd + cgdol + cjd
- temperature_c / temperature_k (needed for γ)
- metadata (PDK, corner, temperature, device parameters, sweep, versions)

A parameter that is constant over the whole table (for example rg, which does not depend on
bias, or cjs in a table with one VBS) is stored as a one-element array. Values are those of the
reference device in `device_parameters`; densities divide by its `w * m`.

For RF cells (rfmode=1) the OP capacitances undercount the small-signal ones and `sid` leaves
out the noise of the RF model's substrate network; see
[../docs/rf-capacitance-and-noise.md](../docs/rf-capacitance-and-noise.md) for what to measure
instead.
