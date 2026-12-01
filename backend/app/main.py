import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.api import auth, cleaning, competition, photos, planning, push, rewards
from backend.app.config import FRONTEND, IOS_ORIGIN
from backend.app.db import engine

from backend.app.services.reminders import tick


@asynccontextmanager
async def lifespan(app):
    async def reminders():
        while True:
            try:
                await asyncio.to_thread(tick)
            except Exception:
                logging.getLogger(__name__).exception('Reminder scheduler failed')
            await asyncio.sleep(10)

    scheduler = asyncio.create_task(reminders())
    try:
        yield
    finally:
        scheduler.cancel()
        with suppress(asyncio.CancelledError):
            await scheduler


app = FastAPI(lifespan=lifespan,title='Мел и солнечный дом', docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router, prefix='/api/v1')
app.include_router(push.router, prefix='/api/v1')
app.include_router(competition.router, prefix='/api/v1')
app.include_router(photos.router, prefix='/api/v1')
app.include_router(planning.router, prefix='/api/v1')
app.include_router(rewards.router, prefix='/api/v1')
app.include_router(cleaning.router, prefix='/api/v1')
if IOS_ORIGIN:
    app.add_middleware(
        CORSMiddleware, allow_origins=[IOS_ORIGIN],
        allow_methods=['GET', 'POST', 'PATCH', 'PUT', 'DELETE'],
        allow_headers=['Authorization', 'Content-Type', 'X-CSRF-Token', 'Idempotency-Key'],
    )


@app.middleware('http')
async def response_headers(request, call_next):
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'same-origin'
    if request.url.path.startswith('/api/') or request.url.path == '/sw.js':
        response.headers['Cache-Control'] = 'no-store'
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    fields = ['.'.join(map(str, item['loc'][1:])) for item in exc.errors()]
    return JSONResponse(status_code=422, content={
        'code': 'validation', 'message': 'Проверь заполнение полей.', 'field_errors': fields,
    })


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    detail = exc.detail if isinstance(exc.detail, dict) else {
        'code': 'http_error', 'message': exc.detail,
    }
    return JSONResponse(status_code=exc.status_code, content=detail, headers=exc.headers)


@app.get('/health/live')
def live():
    return {'status': 'ok'}


@app.get('/health/ready')
def ready():
    try:
        with engine.connect() as conn:
            revision = conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()
            conn.execute(text('SELECT id FROM zone LIMIT 1'))
    except SQLAlchemyError:
        revision = None
    if revision != '0007_planning':
        return JSONResponse(status_code=503, content={'status': 'not_ready'})
    return {'status': 'ok'}


@app.get('/{path:path}')
def frontend(path: str):
    if path.startswith(('api/', 'health/')):
        raise HTTPException(404)
    target = (FRONTEND / path).resolve()
    if not target.is_relative_to(FRONTEND):
        raise HTTPException(404)
    if target.is_file():
        media_type = {'manifest.webmanifest': 'application/manifest+json', 'mel.glb': 'model/gltf-binary'}.get(path)
        cache = 'public, max-age=31536000, immutable' if path.startswith('assets/') else 'no-cache'
        return FileResponse(target, media_type=media_type, headers={'Cache-Control': cache})
    if path not in {'', 'today', 'home', 'week', 'rewards', 'settings'}:
        raise HTTPException(404)
    index = FRONTEND / 'index.html'
    if not index.is_file():
        return JSONResponse(status_code=503, content={'message': 'Сначала собери клиентскую часть.'})
    return FileResponse(index, headers={'Cache-Control': 'no-cache'})

