# Width accuracy and the fixed-finger convention

## The problem

The lookup tables store per-unit-width densities (`id/W`, `gm/W`, ...) taken from a
single device swept at one reference finger width. Sizing then scales those densities
by the caller's total width `W`. This is only exact while the realized device keeps its
per-finger width near the reference.

At a **fixed gate bias in moderate/weak inversion** a single finger's `Id/W` is not
width-invariant. Measured on `sg13_lv_nmos` (PSP103, OSDI, `mos_tt`, 27 C, Vgs = 0.30 V,
Vds = 0.6 V, Vbs = 0, one finger), normalized to the 10 um device:

```
W (um)          1.65   3.30   5.00   6.60  10.00  16.50  33.00
Id/W ratio      0.57   0.67   0.77   0.85   1.00   1.22   1.59   (L-avg, 0.35/0.5/1/2)
                0.60   0.69   0.78   0.86   1.00   1.21   1.54   (L = 1.0 um)
                0.42   0.56   0.68   0.79   1.00   1.32   1.93   (L = 0.13 um)
```

A single-finger reference is off by roughly -43% at 1.65 um and +59% at 33 um, i.e. a
2.8x span, and worse at Lmin. That error lands 1:1 on any `Id`-dependent metric (power,
bias current, output level).

## Why it is bias dependent

The effect is a strong function of the gate overdrive, not just width. Same device,
L = 1.0 um, `Id/W` ratio vs the 10 um finger:

```
Vgs     1.65   3.30   6.60  16.50  33.00
0.10    0.40   0.51   0.75   1.45   2.42
0.30    0.60   0.69   0.86   1.21   1.54
0.60    0.82   0.87   0.94   1.08   1.19
1.00    0.90   0.93   0.97   1.04   1.10
```

In strong inversion (Vgs >= 0.8 V) the band collapses to 0.87..1.13, so a design that
re-solves Vgs to hit a target `gm/ID` (which lands in stronger inversion for the current
it needs) barely sees it. A design that pins the gate at a fixed voltage in moderate
inversion sees the full 2.8x. Narrow/wide-width `Vth` plus `W_eff` are the physical
cause; they are relatively larger when the overdrive is small.

## The resolution: fixed-finger

Finger multiplication is **exact**. For `(w_finger, ng)` pairs with equal per-finger
width, `ng * Id(one finger)` matches `Id(ng fingers)` to 0.000%, capacitances included,
over the whole Vgs x Vds surface. So the width dependence disappears the moment every
device is realized as fingers of the reference width:

    ng = round(W_total / w_finger_ref)      netlist:  w = W_total, ng = ng

A device of any width that is a multiple of the reference finger then reproduces the LUT
density exactly, at any bias.

The reference finger is **1 um** (was 10 um). The 10 um reference could not describe the
low-current half of the design space at all: widths below 10 um are a single sub-reference
finger that cannot be split, so they stayed 0.57..0.86 off. A 1 um finger makes widths
from 1 um up fingerable and exact.

## What consumers must do

- Netlist `w = W_total` together with `ng = round(W_total / 1 um)`, never `ng = 1` for an
  arbitrary width. A sizing helper built on the table should return `ng` with `w`.
- Keep width grids on integer multiples of 1 um so every point is exactly fingerable.
- Total widths below 1 um cannot be fingered and remain an extrapolation; flag them.

Arbitrary continuous `W` (a non-multiple of the finger) still carries a small residual.
The only version exact for any `W` is a real finger-width axis in the LUT
(`w_finger` in {0.15, 0.5, 1, 2, 5, 10} um, interpolated); that costs one extra sweep
dimension and is deferred until a consumer needs continuous widths.

## Provenance

Rebuilt with `src/ihp_gmid/lookup_generator.py` (`device_parameters["w"] = 1e-6`),
corner `cornerMOSlv.lib mos_tt`, TEMP/TNOM 27 C, 76 lengths 0.13..9.88 um, Vgs 0..1.5 V,
Vds 0..1.5 V, Vbs 0..-1.2 V. The reference device (`w`, `ng`, `m`, and `rfmode` when set) is
recorded in the `.npz` `device_parameters` and `metadata`; consumers divide by `w * m` to get
densities, so they scale from the right reference width.

## RF devices: characterize the unit cell

The finger scaling above holds for the default rfmode=0 device. An RF transistor
(`rfmode=1`) is a multi-finger unit cell, used `m` times, whose model adds terms that do not
scale with `ng`: the gate resistance `rg` and the per-finger layout terms. Its densities can
not be read off the 1 um single-finger table. Characterize the unit cell itself, for example

    python lookup_generator.py --devices nmos --w 10e-6 --ng 10 --m 1 --rfmode 1 ...

and size the design in whole cells (`m`). The table stores `rg` of the cell when the model
exposes it. PSP exposes `rg` at rfmode=0 as well, so the default 1 um table carries one too.
In either case `rg` belongs to the characterized `w` and `ng` only (it is tabulated per `L`).
It does not scale with width or finger count like the densities, so another geometry needs a
table of its own.

An RF cell's table is not the whole small-signal picture: at rfmode=1 the OP capacitances
undercount the AC ones and `sid` leaves out the substrate-network noise. See
[rf-capacitance-and-noise.md](rf-capacitance-and-noise.md).
