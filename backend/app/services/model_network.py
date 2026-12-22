"""Model traffic only. No process-wide proxy or certificate changes."""
import requests

from app.config import get_settings


def model_request(method, url, **kwargs):
    kwargs['allow_redirects'] = False
    if get_settings().model_proxy_mode == 'system':
        return getattr(requests, method)(url, **kwargs)
    with requests.Session() as session:
        session.trust_env = False
        return session.request(method, url, verify=True, **kwargs)


def model_client(**kwargs):
    from openai import OpenAI
    if get_settings().model_proxy_mode == 'direct' and 'http_client' not in kwargs:
        from openai import DefaultHttpxClient
        kwargs['http_client'] = DefaultHttpxClient(trust_env=False, verify=True, follow_redirects=False)
    return OpenAI(**kwargs)
