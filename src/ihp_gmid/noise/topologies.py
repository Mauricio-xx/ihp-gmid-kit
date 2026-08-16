"""Named topology builders.

A new analog block is a function that returns TopologyNoise from
DeviceOperatingPoint objects. Do not put SPICE or LUT access here.
"""

from __future__ import annotations

from typing import Callable, Dict

from .topology import TopologyNoise, assemble
from .types import DeviceOperatingPoint

Builder = Callable[..., TopologyNoise]
REGISTRY: Dict[str, Builder] = {}


def register(name: str):
    def deco(fn: Builder) -> Builder:
        REGISTRY[name] = fn
        fn.topology_name = name  # type: ignore[attr-defined]
        return fn

    return deco


@register("cs_ideal_load")
def cs_ideal_load(input_op: DeviceOperatingPoint) -> TopologyNoise:
    """Common-source with a noiseless current-source load."""
    return assemble(
        [input_op.as_contributor("Min")],
        "Min",
        name="cs_ideal_load",
        notes=["Load is assumed noiseless. Replace with cs_active_load for a MOS load."],
    )


@register("cs_active_load")
def cs_active_load(input_op: DeviceOperatingPoint, load_op: DeviceOperatingPoint) -> TopologyNoise:
    """Common-source with a MOS current-source load, both referred to the input gate."""
    return assemble(
        [input_op.as_contributor("Min"), load_op.as_contributor("Mload")],
        "Min",
        name="cs_active_load",
        notes=[
            "Min and Mload use H=1 (full Sid at the output node).",
            "A cascode is H≈1/(gm*ro), not H=1. Pass Contributor(h=) or assemble(transfer=).",
        ],
    )


def build(name: str, *args, **kwargs) -> TopologyNoise:
    try:
        builder = REGISTRY[name]
    except KeyError as exc:
        known = ", ".join(sorted(REGISTRY))
        raise KeyError(f"unknown topology {name!r}. registered: {known}") from exc
    return builder(*args, **kwargs)
