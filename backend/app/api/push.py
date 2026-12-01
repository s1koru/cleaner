import base64
import json
import os
from binascii import Error as Base64Error
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from py_vapid import Vapid
from pywebpush import WebPusher
from sqlalchemy import text

from backend.app.api.auth import current, error, mutation
from backend.app.db import engine

router = APIRouter(prefix='/push')
public_key = os.getenv('VAPID_PUBLIC_KEY', '')
private_key = os.getenv('VAPID_PRIVATE_KEY', '')
subject = os.getenv('VAPID_SUBJECT', '')
providers = {'fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com'}


def decode_key(value):
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


class Keys(BaseModel):
    p256dh: str = Field(pattern=r'^[A-Za-z0-9_-]{87}$')
    auth: str = Field(pattern=r'^[A-Za-z0-9_-]{22}$')

    @field_validator('p256dh')
    @classmethod
    def validate_point(cls, value):
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode_key(value))
        except (ValueError, Base64Error) as exc:
            raise ValueError('Некорректный ключ устройства.') from exc
        return value


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2048, pattern=r'^https://[A-Za-z0-9./?&=%_~:+-]+$')
    keys: Keys

    @field_validator('endpoint')
    @classmethod
    def validate_endpoint(cls, value):
        url = urlsplit(value)
        if url.netloc not in providers or not url.path.startswith('/') or url.path == '/':
            raise ValueError('Сервис уведомлений устройства не поддерживается.')
        return value


@router.get('/config')
def config(member=Depends(current)):
    return {'public_key': public_key if public_key and private_key and subject else None}


@router.post('/subscriptions', status_code=201)
def subscribe(body: Subscription, member=Depends(mutation)):
    if not (public_key and private_key and subject):
        error(503, 'push_not_configured', 'Сервер еще не настроен для уведомлений.')
    with engine.begin() as conn:
        row = conn.execute(text("""INSERT INTO push_subscription(id, member_id, endpoint, p256dh, auth)
            VALUES (:id, :member_id, :endpoint, :p256dh, :auth)
            ON CONFLICT(endpoint) DO UPDATE SET member_id=excluded.member_id,
                p256dh=excluded.p256dh, auth=excluded.auth
            RETURNING id"""), body.keys.model_dump() | {
                'id': str(uuid4()), 'member_id': member['id'], 'endpoint': body.endpoint}).scalar_one()
    return {'device_id': row}


@router.delete('/subscriptions/{device_id}', status_code=204)
def unsubscribe(device_id: str, member=Depends(mutation)):
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM push_subscription WHERE id=:id AND member_id=:member'),
                     {'id': device_id, 'member': member['id']})


def deliver(subscription, notification=None):
    endpoint = subscription['endpoint']
    signer = Vapid.from_string(private_key)
    audience = f'https://{urlsplit(endpoint).hostname}'
    headers = signer.sign({'aud': audience, 'sub': subject, 'exp': int(time()) + 3600})
    keys = {name: subscription[name] for name in ('p256dh', 'auth')}
    payload = json.dumps(notification or {
        'title': 'Мел и солнечный дом',
        'body': 'Это тестовое уведомление. Нажми, чтобы открыть "Сегодня".',
        'url': '/today',
        'tag': 'cleaner-test',
    }, ensure_ascii=False).encode()
    encoded = WebPusher({'endpoint': endpoint, 'keys': keys}).encode(payload, 'aes128gcm')
    response = httpx.post(endpoint, content=encoded['body'], headers=headers | {
        'Content-Type': 'application/octet-stream', 'Content-Encoding': 'aes128gcm', 'TTL': '300',
    }, timeout=8, follow_redirects=False)
    return response.status_code


@router.post('/subscriptions/{device_id}/test')
def send_test(device_id: str, member=Depends(mutation)):
    if not (public_key and private_key and subject):
        error(503, 'push_not_configured', 'Сервер еще не настроен для уведомлений.')
    params = {'id': device_id, 'member': member['id'], 'now': int(time())}
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        subscription = conn.execute(text("""SELECT * FROM push_subscription
            WHERE id=:id AND member_id=:member"""), params).mappings().first()
        if not subscription:
            error(404, 'device_not_found', 'Подключи уведомления на этом устройстве еще раз.')
        if subscription['last_test_at'] and params['now'] - subscription['last_test_at'] < 30:
            error(429, 'push_rate', 'Подожди 30 секунд перед следующим тестом.')
        conn.execute(text('UPDATE push_subscription SET last_test_at=:now WHERE id=:id'), params)
    try:
        status = deliver(subscription)
    except httpx.HTTPError:
        error(502, 'push_unavailable', 'Сервис уведомлений сейчас недоступен.')
    if status in (404, 410):
        unsubscribe(device_id, member)
        error(410, 'device_expired', 'Подписка истекла. Подключи уведомления заново.')
    if not 200 <= status < 300:
        error(502, 'push_rejected', 'Сервис уведомлений отклонил тест.')
    return {'status': 'accepted'}

