"""The two ways a clean checkout can be misconfigured, and what it says.

Both were found by the cold rehearsal: following the README's run block exactly
gave an app that ignored .env and answered the first eval call with a 500 and a
KeyError traceback.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_a_missing_tms_base_url_names_the_variable(client, monkeypatch):
    """A person reading this can fix it. A KeyError in a log cannot be acted on
    from a browser."""
    api, st = client
    monkeypatch.delenv("TMS_BASE_URL", raising=False)

    response = api.post("/api/eval/conversations",
                        json={"awb": "DLV-ANY", "tms_api_key": "test-key"})
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "TMS_BASE_URL" in detail
    assert "not set" in detail


def test_a_request_without_a_key_still_answers_400(client):
    api, st = client
    response = api.post("/api/eval/conversations", json={"awb": "DLV-ANY"})
    assert response.status_code in (400, 422)


def test_the_dotenv_file_is_read_before_the_environment(tmp_path):
    """The README says copy .env.example to .env and fill it in, so importing the
    app has to see it - in a fresh process, with nothing exported."""
    (tmp_path / ".env").write_text(
        "TMS_BASE_URL=https://from-the-dotenv-file.example\n"
        "LLM_MODEL=from-the-dotenv-file\n", encoding="utf-8")

    environment = {key: value for key, value in os.environ.items()
                   if key not in ("TMS_BASE_URL", "LLM_MODEL")}
    environment["PYTHONPATH"] = ROOT
    environment["DB_PATH"] = str(tmp_path / "x.db")

    result = subprocess.run(
        [sys.executable, "-c",
         "import os; import app.main; "
         "print(os.environ.get('TMS_BASE_URL')); "
         "print(os.environ.get('LLM_MODEL'))"],
        cwd=str(tmp_path), env=environment, capture_output=True, text=True,
        timeout=60)

    assert result.returncode == 0, result.stderr
    assert "https://from-the-dotenv-file.example" in result.stdout
    assert "from-the-dotenv-file" in result.stdout


def test_a_real_environment_variable_still_wins(tmp_path):
    """The host sets its variables for real; .env must not override them."""
    (tmp_path / ".env").write_text("LLM_MODEL=from-the-dotenv-file\n",
                                   encoding="utf-8")
    environment = dict(os.environ, PYTHONPATH=ROOT,
                       LLM_MODEL="from-the-host",
                       DB_PATH=str(tmp_path / "y.db"))

    result = subprocess.run(
        [sys.executable, "-c",
         "import os; import app.main; print(os.environ.get('LLM_MODEL'))"],
        cwd=str(tmp_path), env=environment, capture_output=True, text=True,
        timeout=60)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "from-the-host"
