"""ARTINA's network, its model file, and picking with it.

The weights here are made up: the trained ones may not be passed on. What
Keras 2 makes of the same network with the same made-up weights is written
below, so a wrong layer, padding or order shows.
"""

from __future__ import annotations

import http.server
import threading
import zipfile

import numpy as np
import pytest

from helspin.domain.artina_net import LONG, SHORT, level, log_odds, network, piece
from helspin.domain.peaks import PeakError
from helspin.infrastructure import artina_model
from helspin.infrastructure.peak_spectrum import PpmAxis
from helspin.services import peak_picking
from helspin.services.peak_picking import ARTINA, Settings, artina_planes, start

from .artina_fixtures import made_up_pieces, made_up_weights, write_keras_file
from .peak_fixtures import spectrum_2d, spectrum_3d

KERAS = [3.5241129398345947, 2.7390072345733643, 3.4430923461914062]


@pytest.fixture(scope="module")
def weights():
    return made_up_weights()


def test_the_network_agrees_with_keras(weights):
    assert network(made_up_pieces(), weights) == pytest.approx(KERAS, rel=1e-4)


def test_a_piece_is_centred_and_goes_on_at_the_other_side():
    plane = np.arange(300 * 40, dtype=float).reshape(300, 40)
    cut = piece(plane, (1.5, 2.5), (1.0, 1.0))
    assert cut.shape == (LONG, SHORT)
    assert cut[127, 15] == plane[1, 2] and cut[128, 16] == plane[2, 3]
    assert cut[0, 15] == plane[1 - 127, 2]                # wrapped, not zero
    half = piece(plane, (150, 20), (0.5, 1.0))            # between the points
    assert half[128, 15] - half[127, 15] == pytest.approx(0.5 * 40)


def test_the_level_leaves_blanked_regions_out():
    data = np.zeros((10, 10))
    data[:2] = -4.0
    assert level(data) == 25.0


def test_each_plane_of_a_3d_is_the_one_through_the_point(weights):
    data = spectrum_3d()[0].data
    steps, factor = (0.5, 0.4, 0.3), level(data)
    for axis, plane in ((0, data[:, 4, :]), (1, data[3])):
        cut = np.abs(piece(plane, ((3, 4)[axis], 5), (steps[axis], steps[2])))
        seen = np.maximum(np.log(cut * factor + 1e-5) / np.log(1.4), 0)[None]
        assert (log_odds(data, np.array([[3, 4, 5]]), steps, axis, weights)
                == pytest.approx(network(seen, weights), rel=1e-4))


def test_picking_sorts_by_score_and_cuts_by_it(weights):
    told = []
    session = start(spectrum_2d(), Settings(ARTINA, cut=0.0, signs="both"),
                    artina=weights, progress=told.append)
    scores = [p.score for p in session.peaks().peaks]
    assert scores == sorted(scores, reverse=True) and told[-1] == 1.0
    session.settings = Settings(ARTINA, cut=(scores[0] + scores[1]) / 2, signs="both")
    assert len(session.peaks().peaks) == 1


def test_only_the_strongest_maxima_are_judged(weights, monkeypatch):
    spectrum = spectrum_2d()
    every = start(spectrum, Settings(ARTINA, min_snr=3), artina=weights)
    monkeypatch.setattr(peak_picking, "ARTINA_MOST", 5)
    few = start(spectrum, Settings(ARTINA, min_snr=3), artina=weights)
    assert every.left_out == 0 and every.cut == peak_picking.ARTINA_CUT
    assert few.left_out == len(every.candidates.at) - 5 > 0
    strongest = np.sort(np.abs(every.candidates.heights))[-5:]
    assert np.sort(np.abs(few.candidates.heights)) == pytest.approx(strongest)


def test_picking_needs_the_model_and_1h(weights):
    with pytest.raises(PeakError, match="not installed"):
        start(spectrum_2d(), Settings(ARTINA))
    with pytest.raises(PeakError, match="detected on 1H"):
        artina_planes([PpmAxis("15N", 100, 130.0, 30.0, 60.0),
                       PpmAxis("13C", 100, 180.0, 20.0, 150.0)])


def test_a_model_file_is_read_and_kept(weights, tmp_path):
    source = tmp_path / "fold_3.h5"
    write_keras_file(source, weights)
    assert not artina_model.installed(tmp_path)
    artina_model.install_file(tmp_path, source)
    assert artina_model.installed(tmp_path)
    kept = artina_model.load(tmp_path)
    assert kept.keys() == weights.keys()
    assert all(np.array_equal(kept[k], weights[k]) for k in weights)
    assert not list(tmp_path.glob("*.part"))


def test_another_file_is_refused(weights, tmp_path):
    text, other = tmp_path / "a.h5", tmp_path / "b.h5"
    text.write_text("no model")
    write_keras_file(other, dict(list(weights.items())[:5]))
    empty = tmp_path / "c.zip"
    with zipfile.ZipFile(empty, "w") as archive:
        archive.writestr("readme.txt", "x")
    for source, why in ((text, "not a Keras"), (other, "another network"),
                        (empty, "no fold_1.h5")):
        with pytest.raises(PeakError, match=why):
            artina_model.install_file(tmp_path, source)
    assert not artina_model.installed(tmp_path)


class _Server(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.server.data)))
        self.end_headers()

    def do_GET(self):
        first, last = map(int, self.headers["Range"].split("=")[1].split("-"))
        part = self.server.data[first:last + 1]
        self.send_response(206 if self.server.parts else 200)
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        if self.server.parts:
            self.server.sent += len(part)
            self.wfile.write(part)


@pytest.fixture
def server(monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Server) as running:
        running.sent, running.parts = 0, True
        threading.Thread(target=running.serve_forever, daemon=True).start()
        yield running
        running.shutdown()


def test_the_download_takes_only_the_model_from_the_archive(weights, tmp_path, server):
    model, archive = tmp_path / "m.h5", tmp_path / "a.zip"
    write_keras_file(model, weights)
    filler = np.random.default_rng(0).bytes(12 << 20)
    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("examples/before.npy", filler)
        out.write(model, artina_model.MODEL)
        out.writestr("examples/after.npy", filler)
    server.data = archive.read_bytes()
    url, told = f"http://127.0.0.1:{server.server_port}/a.zip", []
    artina_model.download(tmp_path / "models", told.append, url)
    kept = artina_model.load(tmp_path / "models")
    assert all(np.array_equal(kept[k], weights[k]) for k in weights)
    assert server.sent < model.stat().st_size + (5 << 20) and told

    server.parts = False                        # would send the whole 1.9 GB
    with pytest.raises(PeakError, match="does not send parts"):
        artina_model.download(tmp_path / "other", None, url)
    assert not artina_model.installed(tmp_path / "other")
