import io
import json
from urllib.error import HTTPError

import pytest
from app.backends.http import TranslationBackend, Transport
from app.core.config import defaults


class Response:
    def __init__(self, data):
        self.data = json.dumps(data).encode()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def read(self, limit):
        return self.data


@pytest.mark.parametrize("backend", ["Strata", "llama.cpp", "OpenAI compatible", "Custom endpoint", "Ollama"])
def test_provider_request_and_usage_contract(backend):
    settings = defaults()["engine"]
    settings.update(backend=backend, model="test-local", context_length=16384, thinking="disabled")
    if backend == "Ollama":
        settings["endpoint"] = "http://127.0.0.1:11434"
    provider = TranslationBackend(settings)
    observed = []
    class Opener:
        def open(self, request, timeout):
            observed.append(request)
            return Response({"message": {"content": "{}"}, "done_reason": "stop", "eval_count": 5, "prompt_eval_count": 10}
                            if backend == "Ollama" else {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
    provider.http.opener = Opener()
    raw, usage = provider.complete([{"role": "user", "content": "Synthetic test only"}], {"type": "object"})
    body = json.loads(observed[0].data)
    assert raw == "{}" and usage["completion_tokens"] == 5
    assert body["stream"] is False and body["model"] == "test-local"
    if backend == "Ollama":
        assert observed[0].full_url.endswith("/api/chat") and body["think"] is False
        assert body["format"] == {"type": "object"}
    else:
        assert observed[0].full_url.endswith("/v1/chat/completions")
        assert body["response_format"]["json_schema"]["strict"] is True


def test_provider_http_errors_never_expose_response_body(monkeypatch):
    monkeypatch.setenv("TEST_DOSCOI_KEY", "synthetic-secret-not-real")
    transport = Transport("http://127.0.0.1:8080/v1", api_key_env="TEST_DOSCOI_KEY")
    class Opener:
        def open(self, request, timeout):
            assert request.get_header("Authorization") == "Bearer synthetic-secret-not-real"
            raise HTTPError(request.full_url, 401, "No", {}, io.BytesIO(b"synthetic-secret-not-real private source"))
    transport.opener = Opener()
    with pytest.raises(RuntimeError) as error:
        transport.call("/chat/completions", {})
    assert "synthetic-secret" not in str(error.value) and "private source" not in str(error.value)
    assert "401" in str(error.value)


def test_redirect_refused_and_context_not_silently_truncated():
    from app.vendor.brigand.local_runtime import NoRedirect
    with pytest.raises(ValueError, match="Redirect"):
        NoRedirect().redirect_request(None, None, None, None, None, None)
    settings = defaults()["engine"]
    settings.update(model="test", context_length=100, max_tokens=30)
    with pytest.raises(ValueError, match="Context budget"):
        TranslationBackend(settings).complete([{"role": "user", "content": "x" * 100}])
