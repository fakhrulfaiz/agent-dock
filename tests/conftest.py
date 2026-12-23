import subprocess
import sys

import pytest

from dock.process import uv_path
from helpers import CREW_PROJECT, EXAMPLES, Server
from samples import fake_programs, write_coding

sys.path.append(str(CREW_PROJECT.parents[1] / "src/dock/worker"))  # where an agent's process finds the adapters


@pytest.fixture(scope="session")
def crew_environment():
    subprocess.run([uv_path(), "sync", "--quiet", "--project", CREW_PROJECT], check=True)


@pytest.fixture(scope="session")
def chat_environment():
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "chat"], check=True)


@pytest.fixture(scope="session")
def adk_environment():
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "language-desk"], check=True)


@pytest.fixture(scope="session")
def pydantic_ai_environment():
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "reminders"], check=True)


@pytest.fixture(scope="session")
def openai_agents_environment():
    subprocess.run([uv_path(), "sync", "--quiet", "--project", EXAMPLES / "help-desk"], check=True)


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


@pytest.fixture
def coding(server, tmp_path):
    """(starts the service, the agent's folder, the commands it ran)"""
    directory = write_coding(tmp_path / "agents", "repo", "model: small\nmodels: [big, unknown]\n")
    programs = fake_programs(tmp_path / "bin", "opencode")
    ran = directory / "work/ran"
    return lambda **more: server(programs | more), directory, lambda: ran.read_text().splitlines() if ran.exists() else []
