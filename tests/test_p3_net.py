"""The numpy P3 networks give what the original TensorFlow models give."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from helspin.domain.p3_net import p3_features, p3_head
from helspin.domain.peaks import NETWORKS
from helspin.services.peak_picking import network_weights

REFERENCE = np.load(Path(__file__).with_name("p3_reference.npz"))


@pytest.mark.parametrize("name", [n for pair in NETWORKS.values() for n in pair])
def test_same_numbers_as_tensorflow(name):
    lines = REFERENCE["3" if "3D" in name else "2"]
    expected = REFERENCE[name.replace("/", "|")]
    weights = network_weights()
    got = p3_head(p3_features(lines, weights, name), weights, name)
    assert np.ptp(expected) > 0.5              # both peaks and noise in there
    np.testing.assert_allclose(got, expected, atol=1e-5)


def test_an_unknown_network_is_named():
    with pytest.raises(KeyError, match="nonsense"):
        p3_head(np.zeros((1, 20), np.float32), network_weights(), "nonsense")
