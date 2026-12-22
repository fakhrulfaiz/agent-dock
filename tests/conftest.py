import pytest

from helpers import Server


@pytest.fixture
def server(tmp_path):
    (tmp_path / "agents").mkdir()
    started = []

    def make(env=None):
        started.append(Server(tmp_path, env).start())
        return started[-1]

    yield make
    for one in started:
        one.stop()
