"""DEEP Picker as a separate program: installing, calling, reading its list."""

from __future__ import annotations

import io
import json
import shutil
import tarfile
import time

import numpy as np
import pytest

from helspin.domain.peaks import PeakError, noise_level
from helspin.infrastructure import deep_picker
from helspin.infrastructure.peak_spectrum import read_peak_spectrum
from helspin.services.peak_picking import DEEP, Settings, start

from .deep_picker_stand_in import posix, write_stand_in
from .peak_fixtures import spectrum_2d, spectrum_3d


@posix
def test_it_is_called_and_its_list_read(tmp_path):
    program = write_stand_in(tmp_path / "mine")
    deep_picker.install_file(tmp_path / "p", program)
    assert deep_picker.installed(tmp_path / "p")
    spectrum = spectrum_2d()
    found = deep_picker.find(tmp_path / "p", spectrum, 5.0)
    assert found[0] == pytest.approx([20.5, 30.0, 1e9, 0.9])      # points from 0
    asked = json.loads((tmp_path / "mine.json").read_text())
    assert float(asked["-noise_level"]) == pytest.approx(noise_level(spectrum.data), 1e-5)
    assert asked["-scale"] == "5" and asked["-negative"] == "yes"

    session = start(spectrum, Settings(DEEP, cut=0.01, signs="both"), deep=found)
    peaks = session.peaks().peaks
    assert len(peaks) == 3                             # the fourth is off the spectrum
    assert peaks[0].ppm == pytest.approx([float(a.ppm(x)) for a, x in
                                          zip(spectrum.axes, (40.0, 60.25), strict=True)])
    assert [p.score for p in peaks] == sorted((p.score for p in peaks), reverse=True)
    session.settings = Settings(DEEP, cut=0.01)
    assert len(session.peaks().peaks) == 2             # positive ones


def test_the_spectrum_it_gets_has_the_same_points_and_ppm(tmp_path):
    spectrum = spectrum_2d()
    deep_picker._write_nmrpipe(tmp_path / "a.ft2", spectrum)
    back = read_peak_spectrum(tmp_path / "a.ft2")
    assert np.allclose(back.data, spectrum.data, rtol=1e-5)
    for a, b in zip(back.axes, spectrum.axes, strict=True):
        assert float(a.ppm(7.0)) == pytest.approx(float(b.ppm(7.0)), abs=0.02)


@posix
def test_stopping_ends_the_program(tmp_path):
    deep_picker.install_file(tmp_path, write_stand_in(
        tmp_path / "slow", "import time; time.sleep(60)"))
    asked = []

    def report(_part):
        asked.append(1)
        if len(asked) > 3:
            raise InterruptedError
    began = time.monotonic()
    with pytest.raises(InterruptedError):
        deep_picker.find(tmp_path, spectrum_2d(), 5.0, report)
    assert time.monotonic() - began < 20


@posix
def test_what_goes_wrong_is_said(tmp_path):
    deep_picker.install_file(tmp_path, write_stand_in(
        tmp_path / "bad", "sys.exit('out of memory')"))
    with pytest.raises(PeakError, match="out of memory"):
        deep_picker.find(tmp_path, spectrum_2d(), 5.0)
    with pytest.raises(PeakError, match="2D spectra only"):
        deep_picker.find(tmp_path, spectrum_3d()[0], 5.0)
    other = tmp_path / "other"
    other.write_text("#!/bin/sh\necho hello\n")
    other.chmod(0o755)
    with pytest.raises(PeakError, match="not the deep_picker"):
        deep_picker.install_file(tmp_path / "new", other)
    assert not deep_picker.installed(tmp_path / "new")


def test_without_a_compiler_nothing_is_downloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(deep_picker, "_fetch", lambda *_a: pytest.fail("downloaded"))
    with pytest.raises(PeakError, match="no C\\+\\+ compiler"):
        deep_picker.install(tmp_path)


def test_unpacking_stays_in_its_folder(tmp_path):
    archive = tmp_path / "a.tar"
    with tarfile.open(archive, "w") as tar:
        for name in ("top/fine.h", "top/../../outside.h", "top/unwanted.txt"):
            item = tarfile.TarInfo(name)
            item.size = 1
            tar.addfile(item, io.BytesIO(b"x"))
        link = tarfile.TarInfo("top/link.h")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        tar.addfile(link)
    deep_picker._unpack(archive, tmp_path / "out", lambda n: n.endswith(".h"))
    assert [p.name for p in tmp_path.rglob("*.h")] == ["fine.h"]


@posix
@pytest.mark.skipif(not (shutil.which("g++") or shutil.which("clang++")),
                    reason="no compiler")
def test_compiling_puts_the_files_together_and_says_what_failed(tmp_path, monkeypatch):
    monkeypatch.setattr(deep_picker, "CPP", ("main",))
    monkeypatch.setattr(deep_picker, "C", ("part",))
    (tmp_path / "main.cpp").write_text(
        '#include <cstdio>\nextern "C" int part();\n'
        'int main() { puts("DEEP Picker -model"); return part(); }')
    (tmp_path / "part.c").write_text("int part(void) { return 0; }")
    told = []
    deep_picker.build(tmp_path, tmp_path, tmp_path / "made", told.append)
    assert told[-1] == 1.0
    deep_picker._keep(tmp_path / "made", tmp_path)
    (tmp_path / "part.c").write_text("int part(void) { return nothing; }")
    with pytest.raises(PeakError, match="nothing"):
        deep_picker.build(tmp_path, tmp_path, tmp_path / "made", told.append)
