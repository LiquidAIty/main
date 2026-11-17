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
    assert calls==[(tmp_path,dict(idle_exit=False,timeout=180.0))]
