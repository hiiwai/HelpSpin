"""Spectra whose peaks a person has checked, kept to train on later.

One file per spectrum in HelSpin's own folder: the spectrum, its corrected
peaks, and the picker's measurements and the verdict for every candidate.
Saving a spectrum again replaces its file, so it never counts twice.

Nothing learns from these yet. Refitting the picker's thirteen numbers to one
or two checked spectra was tried and made the next spectrum slightly worse
(HANDOFF.md), so the picker stays as shipped until there are enough to train
and test on.

WORKER-SAFE: no Qt.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from ..domain.peak_list import to_json
from ..domain.peaks import FEATURES, PeakError
from .peak_picking import Session


def save_checked(folder: Path, session: Session) -> Path:
    if session.ranker is None:
        raise PeakError("Pick this spectrum with MR-Ai first: plain maxima carry no "
                        "measurements to learn from.")
    features, is_peak = session.truth()
    if not is_peak.any():
        raise PeakError("There are no peaks to save.")
    source = str(session.spectrum.path)
    digest = hashlib.sha1(source.encode()).hexdigest()[:16]
    target = Path(folder) / f"{session.spectrum.ndim}D-{digest}.npz"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")          # a crash leaves the old file
    axes = [[a.nucleus, a.size, a.left, a.width, a.mhz] for a in session.spectrum.axes]
    with open(part, "wb") as handle:
        np.savez_compressed(
            handle, features=features.astype(np.float32), is_peak=is_peak,
            measured=np.array(FEATURES), corrections=session.corrections,
            spectrum=session.spectrum.data.astype(np.float32), noise=session.noise,
            axes=json.dumps(axes),
            pulse_program=session.spectrum.pulse_program, peaks=to_json(session.peaks()))
    os.replace(part, target)
    return target


def count_checked(folder: Path) -> int:
    return len(list(Path(folder).glob("*D-*.npz")))
