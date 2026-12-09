from pathlib import Path

import pytest

from signaldesk.dataset import load_dataset
from signaldesk.pipeline import run_desk
from signaldesk.synthetic import generate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def sample_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    generate(d)
    return d


@pytest.fixture(scope="session")
def ds(sample_dir):
    return load_dataset(sample_dir)


@pytest.fixture(scope="session")
def result(ds):
    return run_desk(ds)
