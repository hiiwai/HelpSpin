"""0.9.33: every processed data set (pdata/<n>) can be browsed and plotted.

Reported: "different processing data is not shown here". The explorer listed
experiments only, and every load read pdata/1 -- so a second processing of
the same FID (another window function, a 1D projection of a 2D, the off- and
difference spectra of an STD) could not be opened at all.

Now an opened experiment lists its procnos, each draggable on its own. Rules
pinned here:

* procno 1 keeps the experiment's own path (sessions, plots and failure
  marks from earlier versions mean what they meant); any other procno is
  ".../<expno>/pdata/<n>" everywhere (trace, session, Refresh, failure mark);
* a procno's shape comes from ITS files: a 1D projection of a 2D is 1D;
* procnos are listed only when an experiment is opened -- browsing costs
  what it did before;
* an experiment whose pdata/1 holds no spectrum loads the first procno that
  has one, instead of failing.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QMimeData, Qt

from helspin.core import dataset_index as index_store
from helspin.domain.errors import DatasetNotFound, UnsupportedDimension
from helspin.domain.paths import (
    dataset_name,
    dataset_path,
    is_procno_path,
    processed_dir,
    split_procno,
)
from helspin.domain.ports import DataRoot
from helspin.infrastructure.nmrglue_reader import NmrglueReader
from helspin.ui.dataset_filter import DatasetFilterProxy
from helspin.ui.dataset_model import (
    COL_DIM,
    COL_NAME,
    MIME_DATASET,
    DatasetTreeModel,
    NodeKind,
    payload_path,
)
from helspin.ui.spectrum_canvas import SpectrumCanvas, processed_stamp

pytestmark = pytest.mark.usefixtures("qapp")


# --- real Bruker data, readable by nmrglue -----------------------------------


def write_acqus(expno: Path, pulprog="zg30", dim=1) -> None:
    expno.mkdir(parents=True, exist_ok=True)
    (expno / "acqus").write_text(
        f"##$NUC1= <1H>\n##$PULPROG= <{pulprog}>\n##$NS= 8\n##$RG= 64\n"
        "##$SW_h= 6000.0\n##$SFO1= 600.13\n##$O1= 0.0\n##$BF1= 600.13\n"
        f"##$PARMODE= {dim - 1}\n##$DATE= 1765000000\n##END=\n"
    )
    if dim == 2:
        (expno / "acqu2s").write_text(
            "##$NUC1= <15N>\n##$SW_h= 2000.0\n##$SFO1= 60.8\n##$O1= 0.0\n"
            "##$BF1= 60.8\n##END=\n"
        )
        (expno / "ser").write_bytes(b"\x00" * 8)
    else:
        (expno / "fid").write_bytes(b"\x00" * 8)


def write_1d(pdata: Path, si=256, scale=1.0, title="") -> Path:
    pdata.mkdir(parents=True, exist_ok=True)
    x = np.arange(si)
    spec = scale * 1500.0 / (1 + ((x - si * 0.4) / 5.0) ** 2)
    (pdata / "procs").write_text(
        f"##$SI= {si}\n##$SW_p= 6000.0\n##$SF= 600.13\n##$OFFSET= 5.0\n"
        f"##$FTSIZE= {si}\n##$STSR= 0\n##$STSI= 0\n"
        "##$NC_proc= 0\n##$BYTORDP= 0\n##$XDIM= 0\n##END=\n"
    )
    (pdata / "1r").write_bytes(spec.astype("<i4").tobytes())
    if title:
        (pdata / "title").write_text(title)
    return pdata


def write_2d(pdata: Path, si_f1=16, si_f2=64) -> Path:
    pdata.mkdir(parents=True, exist_ok=True)
    peak = np.exp(-((np.arange(si_f2) - si_f2 * 0.4) ** 2) / 8.0)
    data = np.linspace(1.0, 0.4, si_f1)[:, None] * peak[None, :] * 1e6
    (pdata / "procs").write_text(
        f"##$SI= {si_f2}\n##$SW_p= 6000.0\n##$SF= 600.13\n##$OFFSET= 10.0\n"
        f"##$FTSIZE= {si_f2}\n##$STSR= 0\n##$STSI= 0\n"
        f"##$NC_proc= 0\n##$BYTORDP= 0\n##$XDIM= {si_f2}\n##END=\n"
    )
    (pdata / "proc2s").write_text(
        f"##$SI= {si_f1}\n##$SW_p= 2000.0\n##$SF= 60.8\n##$OFFSET= 130.0\n"
        f"##$FTSIZE= {si_f1}\n##$STSR= 0\n##$STSI= 0\n"
        f"##$NC_proc= 0\n##$BYTORDP= 0\n##$XDIM= {si_f1}\n##END=\n"
    )
    data.astype("<i4").tofile(pdata / "2rr")
    return pdata


@pytest.fixture
def root(tmp_path):
    """S/41: a 2D (HSQC) with pdata/1 = 2D map, pdata/2 = 1D projection
    (titled), pdata/3 = parameters only. S/7: an STD-like 1D whose pdata/1
    is empty and whose spectra are in pdata/2 and pdata/3."""
    base = tmp_path / "nmr"
    hsqc = base / "S" / "41"
    write_acqus(hsqc, "hsqcetf3gpsi", dim=2)
    write_2d(hsqc / "pdata" / "1")
    write_1d(hsqc / "pdata" / "2", si=64, title="F2 projection\n")
    (hsqc / "pdata" / "3").mkdir(parents=True)
    (hsqc / "pdata" / "3" / "procs").write_text("##END=\n")

    std = base / "S" / "7"
    write_acqus(std, "stddiffesgp")
    (std / "pdata" / "1").mkdir(parents=True)
    (std / "pdata" / "1" / "procs").write_text("##END=\n")
    write_1d(std / "pdata" / "2", scale=1.0, title="off resonance")
    write_1d(std / "pdata" / "3", scale=0.1, title="STD difference")
    return base


# --- domain.paths: one path per (experiment, procno) --------------------------


def test_procno_paths_name_and_split(tmp_path):
    expno = tmp_path / "S" / "41"
    assert dataset_path(expno, 1) == expno          # unchanged since 0.9.32
    assert dataset_path(expno, 2) == expno / "pdata" / "2"
    assert split_procno(expno / "pdata" / "2") == (expno, 2)
    assert split_procno(expno) == (expno, 1)
    assert split_procno(expno, 5) == (expno, 5)
    assert is_procno_path(expno / "pdata" / "12")
    assert not is_procno_path(expno) and not is_procno_path(expno / "pdata")
    assert not is_procno_path(tmp_path / "x" / "2")       # parent not pdata
    assert dataset_name(expno) == "S/41"
    assert dataset_name(expno / "pdata" / "2") == "S/41/2"


def test_processed_dir_prefers_pdata_1(root):
    hsqc = root / "S" / "41"
    assert processed_dir(hsqc) == hsqc / "pdata" / "1"
    assert processed_dir(hsqc / "pdata" / "2") == hsqc / "pdata" / "2"


def test_processed_dir_falls_back_when_pdata_1_holds_no_spectrum(root):
    std = root / "S" / "7"
    assert processed_dir(std) == std / "pdata" / "2"


def test_an_explicit_procno_is_never_redirected(root):
    """Asked for pdata/3 of the HSQC (parameters only): that is what is
    looked at -- substituting another procno would plot the wrong data."""
    hsqc = root / "S" / "41"
    assert processed_dir(hsqc / "pdata" / "3") == hsqc / "pdata" / "3"
    assert processed_dir(hsqc, 3) == hsqc / "pdata" / "3"


def test_processed_dir_with_no_spectrum_anywhere_keeps_the_default(tmp_path):
    expno = tmp_path / "S" / "1"
    write_acqus(expno)
    (expno / "pdata" / "1").mkdir(parents=True)
    assert processed_dir(expno) == expno / "pdata" / "1"
    bare = tmp_path / "S" / "2"
    write_acqus(bare)                                   # no pdata at all
    assert processed_dir(bare) == bare / "pdata" / "1"


# --- core.dataset_index.list_procnos ------------------------------------------


def test_list_procnos_reports_each_procno_and_its_shape(root, tmp_path):
    entries, error = index_store.list_procnos(root / "S" / "41")
    assert error == ""
    assert [e.name for e in entries] == ["1", "2", "3"]
    first, second, third = entries
    assert (first.dim, first.has_processed, first.loadable) == (2, True, True)
    assert (second.dim, second.has_processed) == (1, True)
    assert second.title == "F2 projection"
    assert third.has_processed is False and not third.loadable
    assert "pdata/3" in third.processed_note

    cube = tmp_path / "C" / "5"
    write_acqus(cube)
    (cube / "pdata" / "1").mkdir(parents=True)
    (cube / "pdata" / "1" / "3rrr").write_bytes(b"\x00" * 8)
    write_2d(cube / "pdata" / "2")                       # a plane of the 3D
    (cube / "pdata" / "notes").mkdir()                   # not a procno
    (cube / "pdata" / "4.bak").write_text("x")           # not a procno
    entries, _ = index_store.list_procnos(cube)
    assert [e.name for e in entries] == ["1", "2"]
    assert entries[0].dim == 3 and not entries[0].loadable
    assert "3D" in entries[0].processed_note
    assert entries[1].dim == 2 and entries[1].loadable


def test_list_procnos_sorts_numerically(tmp_path):
    expno = tmp_path / "S" / "1"
    write_acqus(expno)
    for n in (10, 2, 1):
        write_1d(expno / "pdata" / str(n))
    entries, _ = index_store.list_procnos(expno)
    assert [e.name for e in entries] == ["1", "2", "10"]


def test_list_procnos_without_pdata_says_why(tmp_path):
    expno = tmp_path / "S" / "1"
    write_acqus(expno)
    entries, error = index_store.list_procnos(expno)
    assert entries == [] and "never processed" in error


def test_list_procnos_costs_one_listing_plus_one_per_procno(root, monkeypatch):
    calls = []
    real = os.scandir

    def counting(path="."):
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(index_store.os, "scandir", counting)
    index_store.list_procnos(root / "S" / "41")
    assert len(calls) == 1 + 3


# --- the reader: procno paths, shape per procno, fallback ----------------------


def test_reader_reads_a_1d_projection_stored_in_a_2d_experiment(root):
    """The experiment is 2D (ser + acqu2s); its pdata/2 is a 1D projection.
    Deciding the shape from the raw data read it as a 2D -- and failed."""
    hsqc = root / "S" / "41"
    dim, spec = NmrglueReader().read_auto(hsqc / "pdata" / "2")
    assert dim == 1 and spec.real.size == 64
    assert spec.ns == 8                         # acqus read from the experiment
    dim, spec = NmrglueReader().read_auto(hsqc)
    assert dim == 2 and spec.real.shape == (16, 64)


def test_reader_read_1d_and_read_2d_take_procno_paths(root):
    hsqc = root / "S" / "41"
    reader = NmrglueReader()
    assert reader.read_1d(hsqc / "pdata" / "2").real.size == 64
    assert reader.read_1d(hsqc, procno=2).real.size == 64
    assert reader.read_2d(hsqc).real.shape == (16, 64)


def test_experiment_with_empty_pdata_1_loads_its_first_spectrum(root):
    """STD: pdata/1 empty, spectra in 2 and 3. The browser offered the
    experiment (it checks every procno) and the drop read pdata/1 and
    failed; now it reads pdata/2."""
    std = root / "S" / "7"
    reader = NmrglueReader()
    dim, spec = reader.read_auto(std)
    off = reader.read_1d(std / "pdata" / "2")
    diff = reader.read_1d(std / "pdata" / "3")
    assert dim == 1 and np.array_equal(spec.real, off.real)
    assert not np.array_equal(off.real, diff.real)


def write_f1_trace(pdata: Path, si=16) -> Path:
    """A COLUMN / F1 projection of the 2D: a 1D whose procs describe the
    15N axis (what TopSpin writes for rsc / f1projp into a procno)."""
    pdata.mkdir(parents=True, exist_ok=True)
    (pdata / "procs").write_text(
        f"##$SI= {si}\n##$SW_p= 2000.0\n##$SF= 60.8\n##$OFFSET= 130.0\n"
        f"##$AXNUC= <15N>\n##$FTSIZE= {si}\n##$STSR= 0\n##$STSI= 0\n"
        "##$NC_proc= 0\n##$BYTORDP= 0\n##$XDIM= 0\n##END=\n"
    )
    (pdata / "1r").write_bytes(np.arange(si, dtype="<i4").tobytes())
    return pdata


def test_an_f1_column_in_a_procno_is_drawn_on_its_own_axis(root):
    """nmrglue calibrates a 1D from acqus (1H). A column / F1 projection
    describes the 15N axis in its procs; on the 1H scale it would be drawn
    at a meaningless ppm. Its own procs decide: first point = OFFSET."""
    hsqc = root / "S" / "41"
    write_f1_trace(hsqc / "pdata" / "4")
    spec = NmrglueReader().read_1d(hsqc / "pdata" / "4")
    ppm = spec.axis.ppm_scale()
    assert spec.axis.nucleus == "15N"
    assert ppm[0] == pytest.approx(130.0, abs=1e-6)
    # The full SW_p spans the axis, as for every spectrum (AxisCalibration).
    assert ppm[0] - ppm[-1] == pytest.approx(2000.0 / 60.8, rel=1e-9)


def test_a_row_in_a_procno_keeps_the_acquisition_calibration(root):
    """An F2 row or projection matches acqus: calibrated exactly as a
    spectrum always was (centre from SFO1, as before 0.9.33)."""
    hsqc = root / "S" / "41"
    row = NmrglueReader().read_1d(hsqc / "pdata" / "2")
    import nmrglue as ng

    dic, data = ng.bruker.read_pdata(str(hsqc / "pdata" / "2"))
    u = ng.bruker.guess_udic(dic, data)[0]
    assert row.axis.car_hz == pytest.approx(float(u["car"]))
    assert row.axis.sw_hz == pytest.approx(float(u["sw"]))


def test_a_plane_of_a_3d_is_calibrated_from_its_procs(tmp_path):
    """A 2rr in a procno of a 3D experiment: its F1 need not be acqu2s's
    nucleus. Here acqu2s is 13C but the plane's F1 is 15N (proc2s)."""
    cube = tmp_path / "C" / "5"
    write_acqus(cube, "hncogp3d", dim=2)
    (cube / "acqu2s").write_text(
        "##$NUC1= <13C>\n##$SW_h= 3000.0\n##$SFO1= 150.9\n##$O1= 0.0\n"
        "##$BF1= 150.9\n##END=\n")
    (cube / "acqu3s").write_text(
        "##$NUC1= <15N>\n##$SW_h= 2000.0\n##$SFO1= 60.8\n##$O1= 0.0\n"
        "##$BF1= 60.8\n##END=\n")
    write_2d(cube / "pdata" / "2")
    proc2s = (cube / "pdata" / "2" / "proc2s").read_text()
    (cube / "pdata" / "2" / "proc2s").write_text(
        proc2s.replace("##END=", "##$AXNUC= <15N>\n##END="))
    spec = NmrglueReader().read_2d(cube / "pdata" / "2")
    f1 = spec.axis_f1.ppm_scale()
    assert spec.axis_f1.nucleus == "15N"
    assert f1[0] == pytest.approx(130.0, abs=1e-6)
    # F2 matches acqus (1H) and is calibrated as any 2D is.
    assert spec.axis_f2.obs_mhz == pytest.approx(600.13)


def test_a_procno_without_a_spectrum_is_named_in_the_error(root):
    with pytest.raises(DatasetNotFound, match="pdata/3"):
        NmrglueReader().read_1d(root / "S" / "41" / "pdata" / "3")
    with pytest.raises(DatasetNotFound, match="pdata/9"):
        NmrglueReader().read_auto(root / "S" / "41" / "pdata" / "9")


def test_a_3d_procno_is_refused_as_3d(tmp_path):
    cube = tmp_path / "C" / "5"
    write_acqus(cube)
    (cube / "pdata" / "1").mkdir(parents=True)
    (cube / "pdata" / "1" / "3rrr").write_bytes(b"\x00" * 8)
    with pytest.raises(UnsupportedDimension):
        NmrglueReader().read_auto(cube / "pdata" / "1")


def test_probe_accepts_a_procno_path(root):
    info = NmrglueReader().probe(root / "S" / "41" / "pdata" / "2")
    assert info.pulse_program == "hsqcetf3gpsi"
    assert info.procno == 2


def test_refresh_stamp_follows_the_procno(root):
    hsqc = root / "S" / "41"
    names = {name for name, *_ in processed_stamp(hsqc / "pdata" / "2")}
    assert "1r" in names and "2rr" not in names
    names = {name for name, *_ in processed_stamp(hsqc)}
    assert "2rr" in names and "1r" not in names
    std = root / "S" / "7"
    assert processed_stamp(std) == processed_stamp(std / "pdata" / "2")


# --- the browser model -------------------------------------------------------


def model_for(base: Path) -> DatasetTreeModel:
    return DatasetTreeModel([DataRoot(name="L2026", path=base)])


def opened(model, expno_name="41"):
    """(sample index, experiment index, experiment node), all opened."""
    root_idx = model.index(0, 0)
    model.fetchMore(root_idx)
    sample_idx = model.index(0, 0, root_idx)
    model.fetchMore(sample_idx)
    sample = sample_idx.internalPointer()
    row = [c.display_name for c in sample.children].index(expno_name)
    expno_idx = model.index(row, 0, sample_idx)
    model.fetchMore(expno_idx)
    return sample_idx, expno_idx, expno_idx.internalPointer()


def test_an_opened_experiment_shows_one_row_per_procno(root):
    model = model_for(root)
    _sample_idx, expno_idx, node = opened(model)
    assert [model.index(r, COL_NAME, expno_idx).data()
            for r in range(model.rowCount(expno_idx))] == [
        "pdata/1", "pdata/2", "pdata/3"]
    dims = [model.index(r, COL_DIM, expno_idx).data() for r in range(3)]
    assert dims == ["2D", "1D", None]
    grey = [model.index(r, 0, expno_idx).data(Qt.ForegroundRole)
            for r in range(3)]
    assert grey[0] is None and grey[1] is None and grey[2] is not None
    tip = model.index(1, 0, expno_idx).data(Qt.ToolTipRole)
    assert "S/41/2" in tip and "F2 projection" in tip
    assert "pdata/3" in model.index(2, 0, expno_idx).data(Qt.ToolTipRole)
    assert all(c.kind is NodeKind.PROCNO for c in node.children)
    for r in range(3):
        assert model.flags(model.index(r, 0, expno_idx)) & Qt.ItemIsDragEnabled


def payload(model, indexes) -> list:
    mime = model.mimeData(indexes)
    return json.loads(bytes(mime.data(MIME_DATASET)).decode("utf-8"))


def test_a_procno_drags_as_its_own_spectrum(root):
    model = model_for(root)
    _sample_idx, expno_idx, node = opened(model)
    model.probe_node(node)                       # the experiment's PULPROG
    (item,) = payload(model, [model.index(1, 0, expno_idx)])
    assert item["path"] == str(root / "S" / "41" / "pdata" / "2")
    assert item["label"] == "S/41/2"
    assert item["dimensionality"] == 1           # its own shape, not the 2D's
    assert item["procno"] == 2 and item["expno"] == "41"
    assert item["sample"] == "S"
    assert item["pulse_program"] == "hsqcetf3gpsi"


def test_an_experiment_and_its_pdata_1_are_one_spectrum(root):
    model = model_for(root)
    sample_idx, expno_idx, node = opened(model)
    items = payload(model, [model.index(expno_idx.row(), 0, sample_idx),
                            model.index(0, 0, expno_idx)])
    assert len(items) == 1
    assert items[0]["path"] == str(root / "S" / "41")
    assert items[0]["label"] == "S/41"
    assert payload_path(node.children[0]) == node.path


def test_a_failed_procno_greys_only_its_own_row(root):
    model = model_for(root)
    _sample_idx, _expno_idx, node = opened(model)
    procno_2 = node.children[1]
    assert model.mark_expno_failed(root / "S" / "41" / "pdata" / "2", "bad")
    assert procno_2.failed and procno_2.error == "bad"
    assert not node.failed and not node.children[0].failed
    # A procno of an experiment that is NOT open has no row to mark.
    assert not model.mark_expno_failed(root / "S" / "7" / "pdata" / "2", "x")
    # The experiment itself is marked as before.
    assert model.mark_expno_failed(root / "S" / "41", "also bad")
    assert node.failed


def test_a_relisting_keeps_rows_and_clears_resolved_marks(root):
    model = model_for(root)
    _sample_idx, _expno_idx, node = opened(model)
    procno_3 = node.children[2]
    model.mark_expno_failed(root / "S" / "41" / "pdata" / "3", "empty")
    write_1d(root / "S" / "41" / "pdata" / "3")           # processed now
    write_1d(root / "S" / "41" / "pdata" / "5")           # and a new one
    import shutil
    shutil.rmtree(root / "S" / "41" / "pdata" / "2")      # and one gone
    entries, _ = index_store.list_procnos(node.path)
    model.merge_procnos(node, entries)
    assert [c.display_name for c in node.children] == [
        "pdata/1", "pdata/3", "pdata/5"]
    assert node.children[1] is procno_3                    # same row
    assert not procno_3.failed and procno_3.loadable


def test_filtering_keeps_the_procnos_of_a_shown_experiment(root):
    model = model_for(root)
    sample_idx, expno_idx, _node = opened(model)
    proxy = DatasetFilterProxy()
    proxy.setSourceModel(model)
    for text in ("S", "hsqc", "pdata"):
        proxy.setFilterFixedString(text)
        assert proxy.filterAcceptsRow(1, expno_idx)


def test_an_experiment_is_openable_before_its_procnos_are_listed(root):
    model = model_for(root)
    root_idx = model.index(0, 0)
    model.fetchMore(root_idx)
    sample_idx = model.index(0, 0, root_idx)
    model.fetchMore(sample_idx)
    expno_idx = model.index(0, 0, sample_idx)
    assert expno_idx.internalPointer().children is None   # nothing listed
    assert model.hasChildren(expno_idx) and model.canFetchMore(expno_idx)
    assert model.rowCount(expno_idx) == 0


# --- the live browser: background listing, refresh, menu -----------------------


def idle(browser) -> bool:
    p = browser._populator
    return (not p._inflight and not p._bg_queue and not p._bg_active
            and not p._listing_procnos)


@pytest.fixture
def browser(qtbot, root, monkeypatch):
    from helspin.ui.browser import DatasetBrowser

    listed = []
    real = index_store.list_procnos
    monkeypatch.setattr(index_store, "list_procnos",
                        lambda path: listed.append(str(path)) or real(path))
    b = DatasetBrowser([DataRoot(name="L2026", path=root)])
    qtbot.addWidget(b)
    node = b.model.root_nodes()[0]
    qtbot.waitUntil(lambda: bool(node.children) and idle(b), timeout=10000)
    sample = node.children[0]
    b._request_populate(b.model._index_for(sample))
    qtbot.waitUntil(lambda: bool(sample.children) and idle(b), timeout=10000)
    yield b, sample, listed
    b.shutdown()


def test_browsing_lists_no_procnos_until_an_experiment_is_opened(qtbot, browser):
    b, sample, listed = browser
    assert listed == []                       # opening the SAMPLE listed none
    expno = next(c for c in sample.children if c.display_name == "41")
    b._request_populate(b.model._index_for(expno))
    qtbot.waitUntil(lambda: expno.children is not None and idle(b),
                    timeout=10000)
    assert listed == [str(expno.path)]
    assert [c.display_name for c in expno.children] == [
        "pdata/1", "pdata/2", "pdata/3"]


def test_refresh_all_lists_a_new_procno_of_an_opened_experiment(qtbot, browser,
                                                                 root):
    b, sample, listed = browser
    expno = next(c for c in sample.children if c.display_name == "41")
    other = next(c for c in sample.children if c.display_name == "7")
    b._request_populate(b.model._index_for(expno))
    qtbot.waitUntil(lambda: expno.children is not None and idle(b),
                    timeout=10000)
    first = expno.children[0]
    write_1d(root / "S" / "41" / "pdata" / "4")
    b.refresh_all()
    qtbot.waitUntil(lambda: idle(b) and len(expno.children) == 4,
                    timeout=10000)
    assert expno.children[0] is first
    assert other.children is None             # never opened: never listed
    assert str(other.path) not in listed


def test_an_opened_experiment_has_its_own_refresh(qtbot, browser, root):
    b, sample, _listed = browser
    expno = next(c for c in sample.children if c.display_name == "41")
    index = b.model._index_for(expno)
    labels = [a.text() for a in b._build_context_menu(index).actions()]
    assert "Refresh" not in labels            # nothing listed yet
    b._request_populate(index)
    qtbot.waitUntil(lambda: expno.children is not None and idle(b),
                    timeout=10000)
    menu = b._build_context_menu(index)
    refresh = next(a for a in menu.actions() if a.text() == "Refresh")
    write_1d(root / "S" / "41" / "pdata" / "6")
    refresh.trigger()
    qtbot.waitUntil(lambda: idle(b) and len(expno.children) == 4,
                    timeout=10000)
    procno_index = b.model._index_for(expno.children[0])
    labels = [a.text() for a in b._build_context_menu(procno_index).actions()]
    assert labels == ["Refresh All"]


def test_an_unreadable_pdata_is_reported_not_marked(qtbot, browser, monkeypatch):
    b, sample, _listed = browser
    monkeypatch.setattr(index_store, "list_procnos",
                        lambda path: ([], "could not read pdata (boom)"))
    messages = []
    b.statusChanged.connect(messages.append)
    expno = next(c for c in sample.children if c.display_name == "41")
    b._request_populate(b.model._index_for(expno))
    qtbot.waitUntil(lambda: expno.children is not None and idle(b),
                    timeout=10000)
    assert expno.children == [] and not expno.failed
    assert any("S/41" in m and "boom" in m for m in messages)


def test_selecting_a_dimmed_procno_says_why(qtbot, browser):
    b, sample, _listed = browser
    expno = next(c for c in sample.children if c.display_name == "41")
    b._request_populate(b.model._index_for(expno))
    qtbot.waitUntil(lambda: expno.children is not None and idle(b),
                    timeout=10000)
    messages = []
    b.statusChanged.connect(messages.append)
    source = b.model._index_for(expno.children[2])
    b._on_current_row(b._proxy.mapFromSource(source), None)
    assert messages and messages[-1].startswith("41/pdata/3:")


# --- the plot: drop, session, refresh ---------------------------------------


def mime_for(model, indexes) -> QMimeData:
    return model.mimeData(indexes)


@pytest.fixture
def canvas(qtbot):
    c = SpectrumCanvas(reader=NmrglueReader())
    qtbot.addWidget(c)
    return c


def test_two_procnos_of_one_experiment_plot_as_two_spectra(qtbot, root, canvas):
    model = model_for(root)
    _sample_idx, expno_idx, node = opened(model, "7")
    assert canvas.handle_mime_data(mime_for(
        model, [model.index(1, 0, expno_idx), model.index(2, 0, expno_idx)]))
    qtbot.waitUntil(lambda: len(canvas.traces) == 2 and not canvas._inflight,
                    timeout=10000)
    labels = sorted(t.label for t in canvas.traces)
    assert labels == ["S/7", "S/7/3"] or labels == ["S/7/2", "S/7/3"]
    paths = {t.path for t in canvas.traces}
    assert root / "S" / "7" / "pdata" / "3" in paths
    a, b = canvas.traces
    assert not np.array_equal(a.intensity, b.intensity)


def test_a_procno_survives_a_session_round_trip(qtbot, root, canvas):
    path = root / "S" / "7" / "pdata" / "3"
    canvas.add_dataset(path, "S/7/3", 1)
    qtbot.waitUntil(lambda: len(canvas.traces) == 1 and not canvas._inflight,
                    timeout=10000)
    before = canvas.traces[0].intensity.copy()
    state = json.loads(json.dumps(canvas.session_state()))
    assert canvas.restore_session(state) == []
    (trace,) = canvas.traces
    assert trace.path == path and trace.label == "S/7/3"
    assert np.array_equal(trace.intensity, before)


def test_refresh_rereads_a_reprocessed_procno(qtbot, root, canvas):
    path = root / "S" / "7" / "pdata" / "3"
    canvas.add_dataset(path, "S/7/3", 1)
    qtbot.waitUntil(lambda: len(canvas.traces) == 1 and not canvas._inflight,
                    timeout=10000)
    trace = canvas.traces[0]
    old = trace.intensity.copy()
    write_1d(path, scale=5.0)
    later = time.time() + 5
    for f in path.iterdir():
        os.utime(f, (later, later))
    results = []
    canvas.reloadFinished.connect(lambda *r: results.append(r))
    assert canvas.reload_plotted() == 1
    qtbot.waitUntil(lambda: bool(results), timeout=10000)
    assert results == [(1, 0, 0)] and canvas.traces[0] is trace
    assert not np.array_equal(trace.intensity, old)


def test_dropping_the_same_procno_twice_adds_it_once(qtbot, root, canvas):
    model = model_for(root)
    _sample_idx, expno_idx, _node = opened(model, "7")
    mime = mime_for(model, [model.index(2, 0, expno_idx)])
    canvas.handle_mime_data(mime)
    qtbot.waitUntil(lambda: len(canvas.traces) == 1 and not canvas._inflight,
                    timeout=10000)
    canvas.handle_mime_data(mime)
    qtbot.wait(200)
    qtbot.waitUntil(lambda: not canvas._inflight and not canvas._reloading,
                    timeout=10000)
    assert len(canvas.traces) == 1


# --- CEST panel and messages ---------------------------------------------------


def test_cest_overlay_reads_the_dragged_procno(qtbot, root, monkeypatch):
    from helspin.ui import cest_panel as module

    seen = []

    def fake_load(expno, *, procno=1, prefer="auto"):
        seen.append((Path(expno), procno))
        raise RuntimeError("stop here")

    monkeypatch.setattr(module, "load_pseudo_2d", fake_load)
    panel = module.CestPanel()
    qtbot.addWidget(panel)
    message = panel.add_overlay_from(root / "S" / "41" / "pdata" / "2")
    assert seen == [(root / "S" / "41", 2)]
    assert message.startswith("41: could not load")
    assert panel._overlay_label(root / "S" / "41" / "pdata" / "2", {}) == "S/41/2"
    assert panel._overlay_label(root / "S" / "41", {}) == "S/41"


def test_check_lists_the_procnos_of_an_experiment(root, capsys):
    from helspin.__main__ import check_datasets

    assert check_datasets(root / "S" / "41") == 0
    out = capsys.readouterr().out
    assert "OK  pdata/1    2D" in out
    assert "OK  pdata/2    1D  F2 projection" in out
    assert "NO  pdata/3" in out and "no 1r or 2rr" in out
