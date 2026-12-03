import base64
from email.message import Message
from hashlib import sha256
from urllib.error import HTTPError

from ares.providers import ProviderError, fulltext_failure
from scripts.live_fulltext_check import check_article


class FakeProvider:
    def __init__(self, steps):
        self.steps = iter(steps)
        self.calls = 0

    def fulltext(self, pmcid):
        self.calls += 1
        item = next(self.steps)
        if isinstance(item, Exception):
            raise item
        return item


def sample():
    raw = b'fixture for transport and integrity tests only'
    return {
        'origin':'test', 'license_status':'fixture', 'text':'A' * 1200,
        'document': {'original_content_base64': base64.b64encode(raw).decode(),
                     'identity_status':'matched', 'original_sha256': sha256(raw).hexdigest(),
                     'locations':[{'start':0,'end':1200}]},
    }


def failure(reason, **extra):
    return ProviderError('Provider unavailable', attempts=[
        {'provider':'Europe PMC','reason':'timeout'},
        {'provider':'NCBI BioC','reason':reason,**extra},
    ])


def test_retries_temporary_failures_only_once_after_provider_delay():
    waiting = []
    first = failure('rate_limited', retry_after_seconds=22)
    provider = FakeProvider([first, sample()])
    result = check_article(provider, 'PMC42', sleep=waiting.append)
    assert result['status'] == 'passed' and provider.calls == 2
    assert waiting == [22] and result['retries'][0]['attempts'] == first.attempts

    provider = FakeProvider([first, first])
    assert check_article(provider, 'PMC42', sleep=lambda _: None)['status'] == 'failed'
    assert provider.calls == 2


def test_does_not_retry_bad_identity_bad_hash_or_long_server_delay():
    corrupt = sample()
    corrupt['document']['original_sha256'] = '0' * 64
    for first in (failure('rate_limited', retry_after_seconds=60), failure('identity_mismatch'),
                  failure('unsupported_license'), corrupt):
        provider = FakeProvider([first, sample()])
        waiting = []
        assert check_article(provider, 'PMC42', sleep=waiting.append)['status'] == 'failed'
        assert provider.calls == 1 and not waiting


def test_classification_keeps_only_numeric_provider_delay():
    headers = Message()
    headers['Retry-After'] = '24'
    error = HTTPError('https://example.org', 429, 'Limited', headers, None)
    assert fulltext_failure('NCBI BioC', error) == {
        'provider':'NCBI BioC', 'reason':'rate_limited', 'retry_after_seconds':24,
    }
