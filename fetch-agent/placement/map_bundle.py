"""Serialise placement maps as `name=0x…` bundles for visual debugging."""

from pathlib import Path

from placement.heat_math import export_uint8

_MAPS_SEQ = [1]


def maps_hex(picker: "HeatPicker") -> str:
    """The picker's maps as `name=0x…` uint8 hex tokens."""
    parts = [
        "heat=0x" + export_uint8(picker.heat).hex(),
        "cold=0x" + export_uint8(picker.cold).hex(),
        "weight=0x" + export_uint8(picker.weights).hex(),
        "invalid=0x" + export_uint8(picker.invalidmap).hex(),
    ]
    if picker.height:
        parts.append("height=0x" + export_uint8(picker.height).hex())
    return " ".join(parts)


def write_maps_file(directory: str, kind: str, picker: "HeatPicker") -> Path:
    """Write the placement maps as one bundle file into `directory`."""
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    seq = _MAPS_SEQ[0]
    _MAPS_SEQ[0] += 1
    path = folder / f"{kind}-{seq:04d}.txt"
    header = f"# SyndiNERD placement maps kind={kind}\n"
    path.write_text(header + maps_hex(picker) + "\n", encoding="utf-8")
    return path
