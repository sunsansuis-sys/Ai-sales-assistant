"""Run outside the API process. Only state changes are sent to the configured webhook."""
import json
import os
import time
import urllib.request
from urllib.parse import urlsplit


class Monitor:
    def __init__(self, send, threshold=3):
        self.failed = 0
        self.alerting = False
        self.send = send
        self.threshold = threshold

    def observe(self, ready):
        self.failed = 0 if ready else self.failed + 1
        if not ready and self.failed < self.threshold:
            return
        if self.alerting == (not ready):
            return
        self.send('recovered' if ready else 'unavailable')
        self.alerting = not ready


def emit(event):
    data = dict(event=event, service='aiwxchat', environment=os.getenv('APP_ENV','dev'), timestamp=int(time.time()))
    raw = json.dumps(data)
    print(raw, flush=True)
    url = os.getenv('ALERT_WEBHOOK')
    if url:
        if urlsplit(url).scheme != 'https':
            raise ValueError('Webhook must use HTTPS')
        req = urllib.request.Request(url, data=raw.encode(), headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req, timeout=5) as response:
            if not 200 <= response.status < 300:
                raise ValueError('Delivery failed')


def probe(url):
    try:
        with urllib.request.urlopen(url, timeout=6) as response:
            return response.status == 200 and json.loads(response.read(1024)).get('status') == 'ready'
    except Exception:
        return False


if __name__ == '__main__':
    monitor = Monitor(emit)
    while True:
        try:
            monitor.observe(probe(os.environ['WATCH_TARGET']))
        except Exception as exc:
            print('Monitor delivery failed:', type(exc).__name__, flush=True)
        time.sleep(20)
