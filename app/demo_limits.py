"""Bounded per-process public-demo limits. Deploy with one worker or a shared gateway."""
import os
import time
from collections import OrderedDict, deque
from fastapi.responses import JSONResponse


class DemoLimits:
    def __init__(self):
        self.ips = OrderedDict()
        self.day = 0
        self.total = 0
        self.running = 0

    async def __call__(self, request, call_next):
        path = request.url.path
        limited = request.method == 'POST' and path in ('/api/chat', '/api/sessions')
        if not limited:
            return await call_next(request)
        now = time.time()
        day = int(now // 86400)
        if day != self.day:
            self.day, self.total = day, 0
        # Trust the socket peer only. Configure forwarded headers at a trusted gateway.
        ip = request.client.host if request.client else 'unknown'
        calls = self.ips.pop(ip, deque())
        while calls and calls[0] < now - 60:
            calls.popleft()
        self.ips[ip] = calls
        if len(self.ips) > 10000:
            self.ips.popitem(last=False)
        if len(calls) >= 20 or self.total >= int(os.getenv('DEMO_DAILY_REQUEST_LIMIT', '1000')):
            return JSONResponse(status_code=429, content={'error': {'message': 'Request limit reached. Please try later.', 'retryable': True}})
        if self.running >= int(os.getenv('DEMO_MAX_CONCURRENT', '4')):
            return JSONResponse(status_code=503, content={'error': {'message': 'The service is busy. Please try again.', 'retryable': True}})
        calls.append(now)
        self.total += 1
        self.running += 1
        try:
            return await call_next(request)
        finally:
            self.running -= 1
