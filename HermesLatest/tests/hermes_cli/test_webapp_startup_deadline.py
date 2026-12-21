"""The Webapp permits a bounded cold start without accepting an unready gateway."""
from types import SimpleNamespace

import pytest

from hermes_cli import gateway_runtime, webapp_launcher


@pytest.mark.parametrize("ready", [True, False])
def test_webapp_uses_existing_ensure_with_cold_start_budget(monkeypatch, tmp_path, ready):
    calls=[]
    result=SimpleNamespace(state="ready" if ready else "starting",detail="deadline",reason_code="deadline")
    def ensure(home, **kwargs):
        calls.append((home,kwargs))
        return result
    monkeypatch.setattr(gateway_runtime,"ensure_gateway_runtime",ensure)
    monkeypatch.setattr(gateway_runtime,"attachable",lambda value: value is result and ready)
    if ready:
        webapp_launcher._ensure(tmp_path)
    else:
        with pytest.raises(webapp_launcher.GatewayUnreachable,match="starting: deadline"):
            webapp_launcher._ensure(tmp_path)
    # An explicit timeout disables the native progress window, even for a healthy start.
    assert calls == [(tmp_path, dict(idle_exit=False))]


def test_webapp_can_finish_a_progressing_four_minute_start(monkeypatch, tmp_path):
    from hermes_cli import gateway_runtime_progress as progress

    now = [0.0]
    monkeypatch.setattr(progress.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(progress, "_starting_owner_pid", lambda homes, child: 17)
    monkeypatch.setattr(progress, "_cpu_seconds", lambda pid: now[0] / 4)

    def ensure(home, *, timeout=None, idle_exit):
        assert home == tmp_path and not idle_exit
        runway = progress.StartRunway(timeout, gateway_runtime.DEFAULT_ENSURE_TIMEOUT)
        for elapsed in range(261):
            now[0] = elapsed
            assert runway.extend([home], None) > elapsed
        return SimpleNamespace(state="ready")

    monkeypatch.setattr(gateway_runtime, "ensure_gateway_runtime", ensure)
    monkeypatch.setattr(gateway_runtime, "attachable", lambda result: result.state == "ready")
    webapp_launcher._ensure(tmp_path)
