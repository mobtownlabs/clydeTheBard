"""startup_check.verify_claude_access: fail fast on a bad key or model, tolerate outages."""
import anthropic
import httpx2
import pytest

from startup_check import verify_claude_access


def api_error(cls, status):
    request = httpx2.Request("GET", "https://api.anthropic.com/v1/models/x")
    return cls("boom", response=httpx2.Response(status, request=request), body=None)


class FakeModels:
    def __init__(self, exc=None):
        self.exc = exc
        self.calls = []

    def retrieve(self, model_id):
        self.calls.append(model_id)
        if self.exc:
            raise self.exc
        return object()


class FakeClient:
    def __init__(self, exc=None):
        self.models = FakeModels(exc)


def test_ok_returns_and_checks_configured_model():
    client = FakeClient()
    verify_claude_access(client, "claude-sonnet-5-5")
    assert client.models.calls == ["claude-sonnet-5-5"]


@pytest.mark.parametrize(
    "cls,status,hint",
    [
        (anthropic.AuthenticationError, 401, "ANTHROPIC_API_KEY"),
        (anthropic.PermissionDeniedError, 403, "ANTHROPIC_API_KEY"),
        (anthropic.NotFoundError, 404, "CLAUDE_MODEL"),
    ],
)
def test_bad_key_or_model_exits_nonzero(cls, status, hint, capsys):
    with pytest.raises(SystemExit) as exc:
        verify_claude_access(FakeClient(api_error(cls, status)), "claude-nope")
    assert exc.value.code == 1
    assert hint in capsys.readouterr().out


def test_outage_does_not_block_startup(capsys):
    request = httpx2.Request("GET", "https://api.anthropic.com/v1/models/x")
    verify_claude_access(FakeClient(anthropic.APIConnectionError(request=request)), "claude-sonnet-5-5")
    verify_claude_access(FakeClient(api_error(anthropic.InternalServerError, 500)), "claude-sonnet-5-5")
    assert "Warning" in capsys.readouterr().out
