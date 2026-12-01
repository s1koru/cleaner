from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from starlette.concurrency import run_in_threadpool

from backend.app.api.auth import current, error, mutation
from backend.app.services.cleaning import one, transaction, write

router = APIRouter()
register_heif_opener(thumbnails=False, decode_threads=1)
Moment = Literal['before','after']
LIMIT = 8 * 1024 * 1024


def task(conn, member, identifier, owner_only=False):
    row = one(conn,'SELECT * FROM task_instance WHERE id=:id AND household_id=:home',
              id=identifier,home=member['household_id'])
    if not row or (owner_only and row['member_id']!=member['id']):
        error(404,'task_missing','Дело не найдено.')
    return row


def save_image(raw, member, identifier, moment):
    try:
        with Image.open(BytesIO(raw), formats=['JPEG','PNG','WEBP','HEIF']) as source:
            if source.width * source.height > 25_000_000:
                raise ValueError('Image too large')
            image = ImageOps.exif_transpose(source)
            image.thumbnail((1600,1600))
            output=BytesIO()
            image.convert('RGB').save(output,format='JPEG',quality=84)
    except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError):
        error(422,'photo_invalid','Выбери читаемый снимок JPEG, PNG, WebP или HEIC.')
    with transaction() as conn:
        row=task(conn,member,identifier,True)
        allowed={'active'} if moment=='before' else {'active','completed'}
        if row['status'] not in allowed:
            error(409,'photo_closed','Снимок недоступен для этого состояния дела.')
        write(conn, """INSERT INTO task_photo VALUES(:id,:moment,:image)
            ON CONFLICT(task_id,moment) DO UPDATE SET image=excluded.image""",
            id=identifier,moment=moment,image=output.getvalue())


@router.put('/photos/{identifier}/{moment}', status_code=204)
async def upload(identifier:str,moment:Moment,request:Request,member=Depends(mutation)):
    content=bytearray()
    async for chunk in request.stream():
        if len(content)+len(chunk)>LIMIT:
            error(413,'photo_size','Максимальный размер снимка 8 МБ.')
        content.extend(chunk)
    await run_in_threadpool(save_image,content,member,identifier,moment)


@router.get('/photos/{identifier}/{moment}')
def get(identifier:str,moment:Moment,member=Depends(current)):
    with transaction() as conn:
        task(conn,member,identifier)
        photo=one(conn,'SELECT image FROM task_photo WHERE task_id=:id AND moment=:moment',id=identifier,moment=moment)
        if not photo:
            error(404,'photo_missing','Снимок еще не добавлен.')
    return Response(photo['image'],media_type='image/jpeg',headers={'Cache-Control':'private, no-store'})


@router.delete('/photos/{identifier}/{moment}', status_code=204)
def delete(identifier:str,moment:Moment,member=Depends(mutation)):
    with transaction() as conn:
        task(conn,member,identifier,True)
        write(conn,'DELETE FROM task_photo WHERE task_id=:id AND moment=:moment',id=identifier,moment=moment)
