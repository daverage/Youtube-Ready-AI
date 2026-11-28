from youtube_ready import ai_runtime


def test_ensure_ollama_runtime_reports_missing_binary(monkeypatch):
    monkeypatch.setattr(ai_runtime, "ollama_executable", lambda: None)
    monkeypatch.setattr(ai_runtime, "_ollama_running", lambda: False)

    status = ai_runtime.ensure_ai_runtime("ollama", "llama3", start=True)

    assert status.available is False
    assert status.running is False
    assert "not installed" in status.message


def test_ensure_ollama_runtime_starts_server(monkeypatch):
    calls = {"running": 0, "popen": 0}

    def fake_running():
        calls["running"] += 1
        return calls["running"] > 1

    class FakeProcess:
        def poll(self):
            return None

    def fake_popen(*_args, **_kwargs):
        calls["popen"] += 1
        return FakeProcess()

    monkeypatch.setattr(ai_runtime.shutil, "which", lambda _name: "/usr/local/bin/ollama")
    monkeypatch.setattr(ai_runtime, "_ollama_running", fake_running)
    monkeypatch.setattr(ai_runtime.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(ai_runtime.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(ai_runtime, "_ollama_models", lambda: ["llama3"])
    monkeypatch.setattr(ai_runtime, "_OLLAMA_PROCESS", None)

    status = ai_runtime.ensure_ai_runtime("ollama", "llama3", start=True)

    assert status.running is True
    assert status.started is True
    assert status.model_available is True
    assert calls["popen"] == 1


def test_ensure_mlx_runtime_loads_requested_model(monkeypatch):
    loaded = []
    monkeypatch.setattr(ai_runtime, "_load_mlx", lambda model: loaded.append(model))

    status = ai_runtime.ensure_ai_runtime("mlx", "mlx-community/test", start=True)

    assert status.running is True
    assert status.model_available is True
    assert loaded == ["mlx-community/test"]


def test_stop_started_runtime_only_stops_our_process(monkeypatch):
    class Proc:
        terminated = False

        def poll(self):
            return None

        def terminate(self):
            Proc.terminated = True

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(ai_runtime, "_OLLAMA_PROCESS", Proc())
    ai_runtime.stop_started_runtime()
    assert Proc.terminated and ai_runtime._OLLAMA_PROCESS is None
    ai_runtime.stop_started_runtime()  # nothing started: no-op


def test_pull_reports_progress_and_errors(monkeypatch):
    monkeypatch.setattr(ai_runtime, "_start_ollama", lambda: ai_runtime.AIRuntimeStatus("ollama", True, True))

    def fake_pull(model, state):
        state.total, state.completed, state.message = 10, 5, "pulling"

    monkeypatch.setattr(ai_runtime, "_pull_ollama", fake_pull)
    ai_runtime.start_pull("ollama", "gemma4:12b-mlx", wait=True)
    assert ai_runtime.PULL.as_dict()["status"] == "done"
    assert ai_runtime.PULL.as_dict()["percent"] == 50.0

    monkeypatch.setattr(ai_runtime, "_pull_ollama", lambda m, s: (_ for _ in ()).throw(RuntimeError("no space")))
    ai_runtime.start_pull("ollama", "x", wait=True)
    assert ai_runtime.PULL.status == "error" and "no space" in ai_runtime.PULL.message


def test_install_without_package_manager_explains_instead(monkeypatch):
    monkeypatch.setattr(ai_runtime, "ollama_install_command", lambda **_k: None)
    state = ai_runtime.start_ollama_install(wait=True)
    assert state["status"] == "error" and "ollama.com" in state["message"]


def test_install_runs_package_manager_then_starts(monkeypatch):
    ran = []

    class Done:
        returncode = 0
        stdout = stderr = ""

    monkeypatch.setattr(ai_runtime, "ollama_install_command", lambda **_k: ["brew", "install", "ollama"])
    monkeypatch.setattr(ai_runtime.subprocess, "run", lambda cmd, **_k: ran.append(cmd) or Done())
    monkeypatch.setattr(ai_runtime, "_start_ollama", lambda timeout=8.0: ai_runtime.AIRuntimeStatus("ollama", True, True))
    ai_runtime.INSTALL.status = "idle"
    assert ai_runtime.start_ollama_install(wait=True)["status"] == "done"
    assert ran == [["brew", "install", "ollama"]]
