from __future__ import annotations

import ipaddress
import json
import os
import hashlib
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler

from app.vendor.brigand.local_runtime import NoRedirect


def is_local(url):
    hostname = urlsplit(url).hostname
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname or "").is_loopback
    except ValueError:
        return False


def check_endpoint(url, permissions=None):
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Endpoint must be an HTTP(S) URL without credentials/query/fragment")
    if not is_local(url):
        permissions = permissions or {}
        if not permissions.get("external_enabled"):
            raise PermissionError("External AI/data transfer is disabled")
        if not permissions.get("paid_enabled"):
            raise PermissionError("Potentially billable API calls require explicit approval")
        if parts.scheme != "https":
            raise ValueError("External endpoints require HTTPS")


class Transport:
    def __init__(self, url, permissions=None, timeout=180, api_key_env=""):
        check_endpoint(url, permissions)
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.key_env = api_key_env
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.observer = None

    def call(self, route, payload=None):
        headers = {"Content-Type": "application/json"}
        secret = os.environ.get(self.key_env, "") if self.key_env else ""
        if secret:
            headers["Authorization"] = "Bearer " + secret
        request = Request(self.url + route, data=None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers)
        if self.observer:
            self.observer('request', {'url':self.url + route, 'body':payload,
                                     'body_sha256':hashlib.sha256(request.data or b'').hexdigest()})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(32 * 1024 * 1024+1)
                if len(raw)>32*1024*1024:raise ValueError('Response size limit exceeded')
                value = json.loads(raw)
                def contains_credential(item):
                    if isinstance(item,str):return bool(secret) and (item==secret or (len(secret)>=8 and secret in item))
                    if isinstance(item,dict):return any(contains_credential(k) or contains_credential(v) for k,v in item.items())
                    if isinstance(item,list):return any(contains_credential(v) for v in item)
                    return False
                if contains_credential(value):raise RuntimeError('Provider response contained configured credentials; body omitted')
                if self.observer:
                    self.observer('response', {'body':value, 'raw_text':raw.decode('utf-8'),
                                              'body_sha256':hashlib.sha256(raw).hexdigest()})
                return value
        except HTTPError as exc:
            # Provider response bodies can echo credentials, prompts or private content.
            raise RuntimeError(f"HTTP {exc.code}; provider response omitted") from None
        except URLError:
            raise RuntimeError("Endpoint unavailable or request timed out") from None
        except ValueError:
            raise RuntimeError("Invalid JSON response or refused redirect") from None


def translation_backend(settings,permissions=None):
    from app.backends.registry import specification
    factory=specification(settings['backend']).get('factory')
    if factory:return factory(settings,permissions)
    return TranslationBackend(settings,permissions)


class TranslationBackend:
    """Explicit single provider. Never starts/stops a server or falls back."""
    def __init__(self, settings, permissions=None):
        self.settings = settings
        self.http = Transport(settings["endpoint"], permissions, settings["timeout"], settings["api_key_env"])
        self.last_usage = {}
        self.last_diagnostics = {}
        self.last_model_output=''

    def final_content(self, content, thinking=''):
        if not isinstance(content, str):
            raise ValueError('Missing final answer content')
        separated = bool(thinking)
        count = len(thinking or '')
        match = re.match(r'^\s*<think>(.*?)</think>\s*', content, re.DOTALL)
        if match:
            count += len(match.group(1))
            content = content[match.end():]
            separated = True
        if '<think>' in content or '</think>' in content or not content.strip():
            raise ValueError('No usable final answer; thinking is never decoded as a translation')
        self.last_diagnostics.update(thinking_present=separated, thinking_characters=count,
                                     thinking_requested=self.settings.get('thinking', 'disabled'))
        return content

    def models(self):
        if self.settings["backend"] == "Ollama":
            data = self.http.call("/api/tags")
            return [r["name"] for r in data["models"]]
        return [r["id"] for r in self.http.call("/models")["data"]]

    def complete(self, messages, schema=None):
        e = self.settings
        if not e["model"]:
            raise ValueError("Select a model ID")
        if e['backend']!='Ollama' and e.get('thinking')=='enabled':raise ValueError('Thinking control is implemented only for Ollama transport; use default/disabled here')
        # Conservative UTF-8 upper bound; not represented as measured token usage.
        budget_upper = sum(len(m["content"].encode("utf-8")) + 16 for m in messages)
        if budget_upper + e["max_tokens"] > e["context_length"]:
            raise ValueError("Context budget exceeded (conservative UTF-8 bound); reduce context or increase context_length")
        if e["backend"] == "Ollama":
            if e["model"].endswith(":cloud"):
                raise PermissionError("Ollama cloud models are not supported; choose an installed local model")
            body = {"model": e["model"], "messages": messages, "stream": False,
                    "options": {"temperature": e["temperature"], "top_p": e["top_p"],
                                "num_ctx": e["context_length"], "num_predict": e["max_tokens"]}}
            if e.get("thinking") in {"enabled", "disabled"}:
                body["think"] = e["thinking"] == "enabled"
            if schema and e["structured_output"]:
                body["format"] = schema
            response = self.http.call("/api/chat", body)
            self.last_usage = {"prompt_tokens": response.get("prompt_eval_count"),
                               "completion_tokens": response.get("eval_count")}
            message = response.get('message', {})
            self.last_model_output=message.get('content') or ''
            self.last_diagnostics = {'finish_reason': response.get('done_reason'),
                'thinking_present': bool(message.get('thinking')), 'thinking_characters':len(message.get('thinking') or ''),
                'thinking_requested': e.get('thinking', 'disabled')}
            if response.get("done_reason") == "length":
                raise ValueError("Truncated model output")
            return self.final_content(message.get('content'), message.get('thinking')), self.last_usage
        body = {"model": e["model"], "messages": messages, "temperature": e["temperature"],
                "top_p": e["top_p"], "max_tokens": e["max_tokens"], "stream": False}
        if schema and e["structured_output"]:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "doscoi_result", "strict": True, "schema": schema}}
        response = self.http.call("/chat/completions", body)
        self.last_usage = response.get('usage', {})
        if not isinstance(response.get('choices'),list) or len(response['choices'])!=1:raise ValueError('Expected exactly one Chat completion')
        choice = response["choices"][0]
        self.last_model_output=choice.get('message',{}).get('content') or ''
        if choice.get("finish_reason") in {"length", "content_filter"}:
            raise ValueError("Truncated or blocked model output")
        return self.final_content(choice['message'].get('content'), choice['message'].get('reasoning_content')), self.last_usage


TRANSLATION_SCHEMA = {
    "type": "object", "properties": {"translations": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "string"}, "translation": {"type": "string"}},
        "required": ["id", "translation"], "additionalProperties": False}}},
    "required": ["translations"], "additionalProperties": False,
}


def decode_translations(raw, rows, expected_request_id=None, source_sha256=None, segment_layouts=None):
    value = json.loads(raw)
    keys = {'translations', 'request_id'} if expected_request_id else {'translations'}
    if not isinstance(value, dict) or set(value) != keys or not isinstance(value["translations"], list):
        raise ValueError("Expected a structured translations object")
    if expected_request_id and value['request_id'] != expected_request_id:
        raise ValueError('Response request_id mismatch')
    result = {}
    for item in value["translations"]:
        fields = {'id', 'translation', 'source_sha256'} if source_sha256 is not None else {'id','translation'}
        if not isinstance(item, dict) or set(item) != fields or not isinstance(item['id'], str):
            raise ValueError("Invalid translation object")
        if source_sha256 is not None and source_sha256.get(item['id']) != item['source_sha256']:
            raise ValueError('Response ID/source hash mismatch')
        if item["id"] in result:
            raise ValueError("Duplicate translation ID")
        layout=(segment_layouts or {}).get(item['id'])
        text=item['translation']
        if layout:
            if not isinstance(text,dict) or set(text)!=set(layout['fields']) or any(not isinstance(v,str) or '\n' in v or '\r' in v for v in text.values()):
                raise ValueError('Invalid structured translation gaps')
            text=''.join(text[key]+(layout['tokens'][i] if i<len(layout['tokens']) else '') for i,key in enumerate(layout['fields']))
        if not isinstance(text,str):
            raise ValueError('Translation must be a string')
        result[item["id"]] = text
    if set(result) != {r["id"] for r in rows}:
        raise ValueError("Missing or unexpected translation IDs")
    return result
