# Capacitance and noise terms the table does not carry

The tables store PSP operating-point (OP) variables. Three of them are easy to misread at
RF: the gate capacitances, the drain noise of an RF cell, and the induced gate noise. This
note says what each table value contains, what it leaves out, and how to measure the rest.

Line numbers refer to the PSP 103.8.2 source shipped with the PDK
(`ihp-sg13g2/libs.tech/verilog-a/psp103/PSP103_module.include`) and to the model card
`ihp-sg13g2/libs.tech/ngspice/models/sg13g2_moslv_parm.lib`. They may move in other PDK
versions; the quoted code identifies the place.

The examples use two neutral devices: the default 1 um single-finger `sg13_lv_nmos`, and an
`sg13_lv_nmos` cell with w 10 um, l 0.13 um, 10 fingers, at Vgs = Vds = 0.6 V, Vbs = 0,
`mos_tt`, 27 C. They illustrate the size of each effect; your own cell and bias will differ.

## Gate capacitance: cgg is intrinsic

`cgg`, `cgs`, `cgd` and `cdd` are PSP's intrinsic capacitances, the derivatives of the
channel charges. The gate-source and gate-drain overlap capacitances (`cgsol`, `cgdol`) and
the source and drain junction capacitances (`cjs`, `cjd`) are separate OP variables. The
generator saves these four as optional keys when the model exposes them (PSP does).

With them the usual totals can be formed from the table:

    C_gate,total  = cgg + cgsol + cgdol
    C_gd,total    = cgd + cgdol
    C_drain,total = cdd + cgdol + cjd          (gate, source and bulk at AC ground)

PSP uses the same gate total for its own unity-gain frequency: `fug = gm / (2.0 * PI * (cgg
+ cgsol + cgdol))` (line 2174). For the default 1 um device at L = 0.13 um and Vgs = Vds =
0.75 V, cgg is 0.44 fF against a total of 1.69 fF, so `gm / (2 pi cgg)` gives 153 GHz while
`fug` is 40 GHz. The `transist_frequency_expression` of `Mosfet`, and the fT chart built from
it, use `cgg` alone: they show the intrinsic fT, which is an upper bound. The total form is
one expression away:

```python
import numpy as np
from mosplot.plot import Expression

ft_total = Expression(
    variables=["gm", "cgg", "cgsol", "cgdol"],
    function=lambda gm, cgg, cgsol, cgdol: gm / (2 * np.pi * (cgg + cgsol + cgdol)),
    label="$f_T$ (Hz)",
)
```

`cjs` does not depend on Vgs or Vds, so a table with a single VBS stores it as a
one-element array, like `rg`; it broadcasts against the other keys.

For a default (rfmode=0) device the OP totals are the small-signal capacitances. On the
10 um cell above, an AC run gives the same gate total (12.47 fF), the same gate-drain value
and a drain total within 1.3 %, from 10 MHz to 5 GHz.

## RF cells (rfmode=1): measure the AC capacitances

With `rfmode=1` the model card switches to the RF parameter set. Among other changes it
turns on PSP's non-quasi-static option (`swnqs = 'rfmode * 5.0'`, line 313 of
`sg13g2_moslv_parm.lib` for the NMOS RF model) and changes the overlap terms. The OP
capacitances it reports then no longer add up to the small-signal ones. On the same 10 um
cell at rfmode=1, `cgg` drops to 1.16 fF (3.63 fF at rfmode=0) and the gate total from the
table is 13.7 fF, while the AC input capacitance is 16.7 fF: the table is 17.5 % low, from
10 MHz to 5 GHz. The drain total is 14 to 16 % low as well. The gate-drain value
(`cgd + cgdol`) still agrees.

For an RF cell, take the capacitances from an AC run of the unit cell itself: the cell with
an AC source on the gate, drain and source held by DC sources (AC ground), and

    C_in = Im(Y_gg) / (2 pi f),   C_gd = -Im(Y_gd) / (2 pi f)

read from the source currents at the design frequency. In ngspice, with the PDK's
`.spiceinit` (it puts the model folder on the source path):

```
* AC input capacitance of an RF cell
.lib cornerMOSlv.lib mos_tt
Vg g 0 dc 0.6 ac 1
Vd d 0 dc 0.6
X1 d g 0 0 sg13_lv_nmos w=10u l=0.13u ng=10 m=1 rfmode=1
.control
ac lin 1 1e9 1e9
let cin = imag(-i(vg)) / (2*pi*1e9)
print cin
.endc
.end
```

Moving the AC source to the drain gives `C_gd` from the gate current and the drain total
from the drain current. Repeat over the bias range you size with.

## Drain noise of RF cells: the substrate network is not in sid

`sid` is the white channel noise of the intrinsic device. With `rfmode=1` the model card also
adds the substrate network of the RF layout: `rbulko`, `rwello` (`'rfmode * 0.002 * ng/w'`
for the NMOS) and `rjunso`, `rjundo` (lines 315 and 316 of `sg13g2_moslv_parm.lib`; the PMOS
RF model has the same terms). The thermal noise of
these resistors reaches the drain through the body transconductance and the junctions, and
no OP variable reports it. A noise budget built from `sid` alone is therefore optimistic for
an RF cell.

On the 10 um cell at rfmode=1, the short-circuit drain noise at 1 GHz from an ngspice
`noise` run has 3.7e-24 A^2/Hz from `rbulk`, `rwell`, `rjuns` and `rjund`. The OP `sid` of
the same cell is 2.5e-23 A^2/Hz, so the substrate network adds about 15 % to it. At rfmode=0
the substrate sources are zero.

The channel noise itself is `sid`, but the noise run lists it under two names. The `idid`
entry carries only the part not correlated with the induced gate noise,
`sid * (1 - cigid^2)` (line 1948). The correlated part, `sid * cigid^2`, is driven by the
induced gate noise source (lines 1942 and 1947), so ngspice books it under `igig`. On the
10 um cell `cigid` is 0.458: `idid` reads 2.01e-23 A^2/Hz, the drain `igig` entry 5.34e-24,
and their sum equals `sid` within 0.02 % from 10 MHz to 5 GHz at both rfmode values, with
the gate held by an ideal source. With a source impedance on the gate, the `igig` entry also
carries the induced gate noise itself, so the sum no longer equals `sid`. `idid`
alone therefore understates the channel noise, here by 21 %. To size an RF stage,
run ngspice `noise` on the cell or the stage and read the per-source contributions
(`print all` in the noise plot lists them by name, for example
`onoise_n.x1.nsg13_lv_nmos_rbulk`). For the drain current, hold the drain with a DC
source and sense its current with a 1 ohm current-controlled voltage source, whose output
node is then the noise output. ngspice prints root spectral densities (V/sqrt(Hz)) unless
`set sqrnoise` is given before the run; with it, the values are power densities in A^2/Hz,
the unit of `sid`.

## Induced gate noise: sig is the value at 1 kHz

The OP description of `sig` says "Induced gate noise current spectral density at 1 Hz"
(line 374), but the code evaluates it at 1 kHz:

    sig1k = 2.0e3 * `PI * CGeff;                          (line 1969)
    sig1k = sig1k * sig1k * mig;                          (line 1970)
    sig   = MULT_i * nt * sig1k / (1.0 + sig1k * mig);   (line 2191)

So the induced gate noise at frequency f is

    S_ig(f) = sig * (f / 1 kHz)^2

which is the low-frequency limit of the model's expression: at high enough frequency the
second term of the denominator makes it saturate. On the 10 um cell the gate short-circuit
noise from ngspice matches `sig * (f / 1 kHz)^2` within 0.1 % from 10 MHz to 5 GHz at both
rfmode values. Scaling with (f / 1 Hz)^2 instead would overstate it by a factor of 1e6.

`cigid` is the imaginary part of the correlation coefficient between the induced gate noise
and the drain noise (line 375). In the model's noise network (lines 1942 to 1947) the induced
gate current returns half through the source and half through the drain.

## Sizing an inductively degenerated stage

`ihp_gmid.noise.rf_ild` solves the input network of an inductively degenerated
common-source stage (coils with their losses, gate resistance, pad capacitance, optional
cascode) at one frequency and returns the input impedance, S11 and the noise factor with
each source's share. It takes plain numbers, so the values above go in as measured: the
AC capacitances of an RF cell, `rg / m` for m parallel cells, `sid`, `sig` and `cigid`
scaled to the design. Its `c_gs` and `c_gd` are totals, overlaps included. From the table,
`c_gd = cgd + cgdol` and `c_gs = (cgg + cgsol + cgdol) - c_gd`; passing `cgg` or `cgs`
alone undercounts the input capacitance several times over (about 4 times on the default
1 um device above). For an rfmode=1 cell use the AC values: `c_gd = C_gd` and
`c_gs = C_in - C_gd`. It does not include the substrate-network noise or the load.
