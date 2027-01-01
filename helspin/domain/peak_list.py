"""Peak lists: the peaks of one spectrum, their text formats, and edits.

A list knows each dimension's nucleus and keeps its peaks in the order
(indirect ..., direct), as the spectrum matrix does. Formats differ in order
and are converted when written and read.

Every peak has an ``ident`` that never changes and is never reused, so the
same peak can be followed from one spectrum to the next in a titration.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections.abc import Sequence
from dataclasses import asdict, astuple, dataclass, field, replace
from datetime import datetime
from pathlib import PureWindowsPath
from xml.sax.saxutils import escape, quoteattr

from .paths import dataset_name, split_procno

AUTO, HAND = "auto", "hand"
LIST, ADAPTED = "list", "adapted"      # from another list; then put on a top here


class PeakListError(ValueError):
    """A peak list that cannot be read, with the reason."""


@dataclass
class Peak:
    ident: int
    ppm: tuple[float, ...]                    # (indirect ..., direct)
    height: float = 0.0
    score: float = math.nan                   # 0..1; NaN when not judged
    origin: str = AUTO                        # found, or added by hand
    label: str = ""


@dataclass(frozen=True)
class Point:
    """Where a list stands in a titration or a temperature series; what is not
    known is None."""

    number: int
    ligand: float | None = None               # micromolar
    protein: float | None = None              # micromolar
    kelvin: float | None = None

    def header(self) -> str:
        """For comment lines; ``from_header`` reads it back."""
        parts = [f"Point {self.number}"]
        for name, value, unit in (("ligand", self.ligand, "uM"),
                                  ("protein", self.protein, "uM"),
                                  ("temperature", self.kelvin, "K")):
            if value is not None:
                parts.append(f"{name} {value:.10g} {unit}")
        return "; ".join(parts)

    @classmethod
    def from_header(cls, text: str) -> Point | None:
        number = re.match(r"Point (\d+)\s*(?:;|$)", text)
        if not number:
            return None

        def value(name: str, unit: str) -> float | None:
            hit = re.search(rf";\s*{name} ([0-9.eE+-]+) {unit}\b", text)
            try:
                return float(hit[1]) if hit else None
            except ValueError:
                return None
        return cls(int(number[1]), value("ligand", "uM"), value("protein", "uM"),
                   value("temperature", "K"))

    def title(self) -> str:
        """"01, 50 \u00b5M"; the temperature where there is no ligand."""
        value = (f", {self.ligand:g} \u00b5M" if self.ligand is not None
                 else f", {self.kelvin:g} K" if self.kelvin is not None else "")
        return f"{self.number:02d}{value}"


@dataclass
class PeakList:
    nuclei: tuple[str, ...]                   # ("15N", "1H"), direct last
    peaks: list[Peak] = field(default_factory=list)
    noise: float = 0.0
    spectrum: str = ""                        # where it was picked
    pulse_program: str = ""                   # Bruker PULPROG: the kind of spectrum
    mhz: tuple[float, ...] = ()               # of each nucleus
    point: Point | None = None                # in a series of spectra

    @property
    def ndim(self) -> int:
        return len(self.nuclei)

    def next_ident(self) -> int:
        return max((p.ident for p in self.peaks), default=0) + 1

    def experiment(self) -> str:
        """One line for formats with no place of their own for this. The
        nuclei and field are there because laboratories rename programs."""
        if not self.pulse_program:
            return ""
        nuclei = ", ".join(f"{n} {f:.3f} MHz" for n, f in
                           zip(self.nuclei, self.mhz, strict=True)) if self.mhz else ""
        return f"PULPROG {self.pulse_program}" + (f" ({nuclei})" if nuclei else "")

    def sorted_by_score(self) -> list[Peak]:
        return sorted(self.peaks, key=lambda p: (
            -p.score if math.isfinite(p.score) else -2.0, -abs(p.height)))


# -- whose list a file is ---------------------------------------------------


def file_stem(name: str) -> str:
    """What a list of the spectrum "sample/30" is called unless renamed."""
    return re.sub(r'[<>:"/\\|?*\s]+', "_", name).strip("._")


def belongs(stem: str, stated: str, spectrum) -> bool:
    """Is a list in the sample's folder one of this spectrum?

    By what the file says it was picked from, else by its name: "sample_30",
    "sample_30_2" and "sample_30 checked" are experiment 30's, "sample_301" is
    not. ``stated`` may be a path of another computer.
    """
    name = dataset_name(spectrum)
    if stated:
        said = dataset_name(PureWindowsPath(stated).as_posix())
        if said == name:
            return True
        if said.split("/")[0] == name.split("/")[0]:
            return False                       # another experiment of this sample
    expno, procno = split_procno(spectrum)
    if procno == 1 and stem == expno.name:
        return True
    start = file_stem(name)
    return any(s.startswith(start) and not s[len(start):len(start) + 1].isalnum()
               for s in (stem, re.sub(r"^\d{2,3}_", "", stem)))     # 01_sample_30


# -- HelSpin's own format: everything, losslessly --------------------------


def to_json(peaks: PeakList) -> str:
    data = asdict(peaks)
    for p in data["peaks"]:
        if not math.isfinite(p["score"]):
            p["score"] = None
    return json.dumps({"format": "helspin-peaks-1", **data}, indent=1)


def from_json(text: str) -> PeakList:
    try:
        data = json.loads(text)
        if data["format"] != "helspin-peaks-1":
            raise PeakListError(f"unknown peak list format {data['format']!r}")
        found = PeakList(tuple(data["nuclei"]), [], float(data["noise"]),
                         str(data["spectrum"]), str(data.get("pulse_program", "")),
                         tuple(map(float, data.get("mhz", ()))))
        if data.get("point"):
            found.point = Point(**data["point"])
        for p in data["peaks"]:
            score = math.nan if p["score"] is None else float(p["score"])
            found.peaks.append(Peak(int(p["ident"]), tuple(map(float, p["ppm"])),
                                    float(p["height"]), score, str(p["origin"]),
                                    str(p["label"])))
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise PeakListError(f"not a HelSpin peak list ({exc})") from None
    return found


# -- XEASY / CYANA ----------------------------------------------------------


def _atom_names(nuclei: Sequence[str]) -> list[str]:
    """INAME labels: 1H -> HN when it pairs with 15N, else the element."""
    has_n = any("N" in n for n in nuclei)
    names = []
    for i, nucleus in enumerate(nuclei):
        element = re.sub(r"[^A-Za-z]", "", nucleus) or "X"
        if element == "H" and has_n and i == len(nuclei) - 1:
            element = "HN"
        while element in names:
            element += "2"
        names.append(element)
    return names


def to_xeasy(peaks: PeakList) -> str:
    """CYANA / XEASY .peaks: w1 is the direct dimension, then the others."""
    order = [peaks.ndim - 1, *range(peaks.ndim - 1)]
    names = _atom_names(peaks.nuclei)
    lines = [f"# Number of dimensions {peaks.ndim}"]
    lines += [f"#INAME {i + 1} {names[d]}" for i, d in enumerate(order)]
    if peaks.pulse_program:
        lines.append(f"# {peaks.experiment()}")
    if peaks.spectrum:
        lines.append(f"# Picked from {dataset_name(peaks.spectrum)}")
    if peaks.point is not None:
        lines.append(f"# {peaks.point.header()}")
    for p in peaks.peaks:
        shifts = " ".join(f"{p.ppm[d]:7.3f}" for d in order)
        zeros = " ".join(["0"] * peaks.ndim)
        line = (f"{p.ident:5d} {shifts} 1 U {p.height:10.3e} 0.00e+00 e 0 {zeros}")
        lines.append(line + (f" # {p.label}" if p.label else ""))
    return "\n".join(lines) + "\n"


def from_xeasy(text: str, nuclei: Sequence[str],
               limits: Sequence[tuple[float, float]]) -> PeakList:
    """Read a .peaks file onto a spectrum with these nuclei and ppm ranges.

    The columns may be in any order. They are matched to the spectrum by
    #INAME where that decides it and by which order puts most peaks inside
    the spectrum where it does not (two 13C dimensions, no header).
    """
    from itertools import permutations

    n = len(nuclei)
    rows: list[tuple[int, list[float], float, str]] = []
    names: dict[int, str] = {}
    program = spectrum = ""
    point: Point | None = None
    for line in text.splitlines():
        header = re.match(r"#\s*INAME\s+(\d+)\s+(\S+)", line)
        if header:
            names[int(header[1]) - 1] = header[2]
            continue
        kind = re.match(r"#\s*PULPROG\s+(\S+)", line)
        if kind:
            program = kind[1]
        picked = re.match(r"#\s*Picked from\s+(\S.*?)\s*$", line)
        if picked:
            spectrum = picked[1]
        if line.startswith("# Point "):
            point = Point.from_header(line[2:].strip())
        dims = re.match(r"#\s*Number of dimensions\s+(\d+)", line)
        if dims and int(dims[1]) != n:
            raise PeakListError(f"a {dims[1]}D peak list cannot be used on a {n}D")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        body, _, comment = line.partition("#")
        parts = body.split()
        try:
            ident = int(parts[0])
            shifts = [float(x) for x in parts[1:1 + n]]
            if len(shifts) < n or len(parts) < n + 4:
                continue                       # continuation: more assignments
            height = float(parts[n + 3])
        except (ValueError, IndexError):
            continue
        rows.append((ident, shifts, height, comment.strip()))
    if not rows:
        raise PeakListError("no peaks found in the file")

    def element(name: str) -> str:
        letters = re.sub(r"[^A-Za-z]", "", name).upper()
        return letters[:1]

    def fitness(order: Sequence[int]) -> tuple[int, int]:
        # order[d] is the file column of spectrum dimension d
        named = sum(element(names.get(order[d], "")) == element(nuclei[d])
                    for d in range(n))
        inside = sum(all(min(lim) <= s[order[d]] <= max(lim)
                         for d, lim in enumerate(limits)) for _, s, _, _ in rows)
        return named, inside

    best = max(permutations(range(n)), key=fitness)
    found = PeakList(tuple(nuclei), spectrum=spectrum, pulse_program=program,
                     point=point)
    used: set[int] = set()
    for ident, shifts, height, comment in rows:
        if ident in used:
            ident = max(used) + 1
        used.add(ident)
        found.peaks.append(Peak(ident, tuple(shifts[best[d]] for d in range(n)),
                                height, math.nan, HAND, comment))
    return found


# -- Sparky, CSV, TopSpin ---------------------------------------------------


def to_sparky(peaks: PeakList) -> str:
    head = "      Assignment " + " ".join(f"{f'w{i + 1}':>10}" for i in range(peaks.ndim))
    lines = [head + "   Data Height", ""]
    for p in peaks.peaks:
        name = re.sub(r"\s+", "_", p.label) or "-".join("?" * peaks.ndim)
        shifts = " ".join(f"{x:10.3f}" for x in p.ppm)
        lines.append(f"{name:>16} {shifts} {p.height:13.0f}")
    return "\n".join(lines) + "\n"


def to_csv(peaks: PeakList) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    top = peaks.ndim
    writer.writerow(["peak", *[f"F{i + 1} {n} (ppm)" for i, n in enumerate(peaks.nuclei)],
                     "height", "height / noise", "score", "origin", "label",
                     "pulse program", "MHz",
                     *(["point", "ligand (uM)", "protein (uM)", "temperature (K)"]
                       if peaks.point else [])])
    at = ["" if x is None else x for x in astuple(peaks.point)] if peaks.point else []
    for p in peaks.peaks:
        score = f"{p.score:.3f}" if math.isfinite(p.score) else ""
        snr = f"{abs(p.height) / peaks.noise:.1f}" if peaks.noise > 0 else ""
        writer.writerow([p.ident, *[f"{p.ppm[d]:.4f}" for d in range(top)],
                         f"{p.height:.6g}", snr, score, p.origin, p.label,
                         peaks.pulse_program, " ".join(f"{f:.3f}" for f in peaks.mhz),
                         *at])
    return out.getvalue()


THREE = {"A": "Ala", "R": "Arg", "N": "Asn", "D": "Asp", "C": "Cys", "Q": "Gln",
         "E": "Glu", "G": "Gly", "H": "His", "I": "Ile", "L": "Leu", "K": "Lys",
         "M": "Met", "F": "Phe", "P": "Pro", "S": "Ser", "T": "Thr", "W": "Trp",
         "Y": "Tyr", "V": "Val"}
_RESIDUE = re.compile(r"(?P<name>[A-Za-z]{3}|[A-Za-z])(?P<number>\d+)$")
_ATOMS = re.compile(r"(?P<residue>(?:[A-Za-z]{3}|[A-Z])\d+)"
                    r"(?P<first>[NCH][A-Z]?\d*)\s*[-/]\s*(?P<second>[NCH][A-Z]?\d*)$")


def annotation(label: str, nuclei: Sequence[str]) -> str:
    """A label as Dynamics Center writes assignments: "10GlyN/10GlyH".

    Residue number, name, atom for each dimension, F1 first (its manual,
    version 007, page 168). "G10" in a 15N-1H spectrum is taken as the amide;
    what is not understood stays as it is.
    """
    text = label.strip()
    atoms = _ATOMS.match(text)
    residue = _RESIDUE.match(atoms["residue"] if atoms else text)
    if residue is None or len(nuclei) != 2:
        return text
    name = residue["name"].capitalize()
    name = THREE.get(name, name)
    if name not in THREE.values():
        return text
    if atoms:
        pair = [atoms["first"], atoms["second"]]
        if [a[0] for a in pair] == [n.lstrip("0123456789") for n in reversed(nuclei)]:
            pair.reverse()                       # typed with the direct dimension first
        pair = ["H" if a == "HN" else a for a in pair]
    elif tuple(nuclei) == ("15N", "1H"):
        pair = ["N", "H"]
    else:
        return text
    return "/".join(f"{residue['number']}{name}{atom}" for atom in pair)


def to_dynamics(peaks: PeakList) -> str:
    """The same file, with the labels as Dynamics Center reads assignments."""
    return to_topspin(replace(peaks, peaks=[
        replace(p, label=annotation(p.label, peaks.nuclei)) for p in peaks.peaks]))


def to_topspin(peaks: PeakList) -> str:
    """peaklist.xml, which TopSpin and Dynamics Center read from a procno folder.

    A peak without a label gets no annotation: Dynamics Center would take its
    list number for a residue number.
    """
    n = peaks.ndim
    details = "; ".join(filter(None, (
        peaks.experiment(), peaks.point.header() if peaks.point else "")))
    now = datetime.now().isoformat(timespec="seconds")
    about = {"creator": "HelSpin", "date": now}
    if peaks.spectrum:
        expno, procno = split_procno(peaks.spectrum)
        about |= {"expNo": expno.name, "name": expno.parent.name,
                  "procNo": str(procno)} if expno.name.isdecimal() else {}
        about["source"] = peaks.spectrum
    header = " ".join(f"{name}={quoteattr(value)}" for name, value in about.items())
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f'<PeakList modified="{now}">',
             f"  <PeakList{n}D>", f"    <PeakList{n}DHeader {header}>",
             f"      <PeakPickDetails>{escape(details)}</PeakPickDetails>",
             f"    </PeakList{n}DHeader>"]
    for p in peaks.peaks:
        at = " ".join(f'F{i + 1}="{x:.5f}"' for i, x in enumerate(p.ppm))
        note = f" annotation={quoteattr(p.label)}" if p.label else ""
        lines.append(f'    <Peak{n}D {at}{note} intensity="{p.height:.2f}" type="0"/>')
    lines += [f"  </PeakList{n}D>", "</PeakList>"]
    return "\n".join(lines) + "\n"


WRITERS = {
    "CYANA / XEASY (*.peaks)": (".peaks", to_xeasy),
    "Sparky (*.list)": (".list", to_sparky),
    "CSV table (*.csv)": (".csv", to_csv),
    "TopSpin (*.xml)": (".xml", to_topspin),
    "Bruker Dynamics Center (*.xml)": (".xml", to_dynamics),
    "HelSpin (*.json)": (".json", to_json),
}


def match(a: PeakList, b: PeakList, scale: Sequence[float],
          reach: float = 1.0) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Pair two lists of one spectrum: (pairs of idents, only in a, only in b).

    Closest pairs first, each peak once, none further apart than ``reach``
    peak widths (``scale`` is the width per dimension in ppm).
    """
    close = []
    for p in a.peaks:
        for q in b.peaks:
            if abs(p.ppm[-1] - q.ppm[-1]) > reach * scale[-1]:
                continue
            far = math.dist([x / s for x, s in zip(p.ppm, scale, strict=True)],
                            [x / s for x, s in zip(q.ppm, scale, strict=True)])
            if far <= reach:
                close.append((far, p.ident, q.ident))
    left, right = {p.ident for p in a.peaks}, {q.ident for q in b.peaks}
    pairs = []
    for _far, i, j in sorted(close):
        if i in left and j in right:
            left.discard(i)
            right.discard(j)
            pairs.append((i, j))
    return pairs, sorted(left), sorted(right)
