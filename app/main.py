"""Hygge Support: one customer-facing playground, no public admin endpoints."""
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from .config import ROOT, load_settings
from .playground import router
from .demo_limits import DemoLimits
from .tracing import configure_tracing
from uuid import uuid4
from fastapi.middleware.cors import CORSMiddleware
import os
from urllib.parse import urlsplit

load_settings()
configure_tracing()
app = FastAPI(title='Hygge Support', version='1.2')
app.include_router(router)
frontend_origins = [v.strip().rstrip('/') for v in os.getenv('FRONTEND_ORIGINS', '').split(',') if v.strip()]
for origin in frontend_origins:
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise ValueError('FRONTEND_ORIGINS must contain exact origins without paths or credentials')
demo_limits = DemoLimits()
app.middleware('http')(demo_limits)


@app.middleware('http')
async def request_context(request, call_next):
    request.state.request_id = str(uuid4())
    response = await call_next(request)
    response.headers['X-Request-ID'] = request.state.request_id
    return response


if frontend_origins:
    app.add_middleware(CORSMiddleware, allow_origins=frontend_origins,
        allow_credentials=False, allow_methods=['GET','POST'],
        allow_headers=['Authorization','Content-Type'], expose_headers=['X-Request-ID'])

@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={'error': {
        'message': exc.detail, 'retryable': exc.status_code in (429, 503)}})


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={'error': {
        'message': 'Invalid request. Messages must contain 1–2000 characters.', 'retryable': False}})


@app.get('/health')
@app.get('/api/health')
def health():
    return {'ok': True}


DIST = ROOT / 'frontend' / 'dist'
SERVE_FRONTEND = os.getenv('SERVE_FRONTEND', 'true').lower() == 'true'
if SERVE_FRONTEND and (DIST / 'assets').exists():
    app.mount('/assets', StaticFiles(directory=DIST / 'assets'), name='assets')


@app.get('/{path:path}', include_in_schema=False)
def spa(path: str):
    if not SERVE_FRONTEND or path.startswith('api/') or not (DIST / 'index.html').exists():
        raise HTTPException(404, 'Resource not found')
    if path == 'favicon.svg':
        return FileResponse(DIST / 'favicon.svg')
    return FileResponse(DIST / 'index.html')
