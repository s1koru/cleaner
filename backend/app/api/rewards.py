from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from backend.app.api.auth import current, error, mutation
from backend.app.api.cleaning import command
from backend.app.services.cleaning import all_rows, home_date, one, points_balance, transaction, write

router = APIRouter()
VIRTUAL = [('postcard','Солнечная открытка','gift',15), ('cup','Чашка с лапкой','gift',25),
           ('cushion','Подушка для Мела','mel',40)]
REAL = {'date':'Свидание','wish':'Хотелка'}
CHAPTERS = {'window':('Луч на кухне','Мел нашел на чистой кухне солнечное пятно. Здесь можно согреть лапы.'),
            'sofa':('Место на диване','На свободном диване хватило места и для Мела, и для его клубка.'),
            'pantry':('Коробка с рисунком','На полке Мел нашел свой старый рисунок. На нем был тот самый подоконник.')}


class Version(BaseModel):
    version: int = Field(ge=1, strict=True)


class Terms(Version):
    title: str = Field(min_length=1, max_length=80)
    points: int = Field(ge=1, le=100000, strict=True)
    ceiling: int | None = Field(default=None, ge=1, le=1000000, strict=True)


class Purchase(Version):
    code: str


class Decision(BaseModel):
    action: Literal['open','fulfill','cancel']


def catalog(conn, member):
    home, owner = member['household_id'], member['id']
    items = [dict(code=code,title=title,kind=kind,points=points,version=1,approvals=[],ceiling=None)
             for code,title,kind,points in VIRTUAL]
    for code,title in REAL.items():
        write(conn, """INSERT INTO reward_terms(household_id,code,title) VALUES(:home,:code,:title)
            ON CONFLICT DO NOTHING""", home=home, code=code, title=title)
        row = dict(one(conn, """SELECT code,title,points,ceiling,version FROM reward_terms
            WHERE household_id=:home AND code=:code""", home=home,code=code))
        approvals = all_rows(conn, """SELECT member_id FROM reward_approval
            WHERE household_id=:home AND code=:code AND version=:version""", home=home,code=code,version=row['version'])
        items.append(row | {'kind':'promise','approvals':[item['member_id'] for item in approvals]})
    history = all_rows(conn, """SELECT r.*, m.display_name AS sender FROM redemption r JOIN member m ON m.id=r.buyer_id
        WHERE r.household_id=:home AND (r.buyer_id=:owner OR r.recipient_id=:owner OR r.kind IN ('mel','promise'))
        ORDER BY r.rowid DESC""", home=home,owner=owner)
    chapters = all_rows(conn, """SELECT c.code,m.display_name FROM home_chapter c JOIN member m ON m.id=c.member_id
        WHERE c.household_id=:home ORDER BY c.rowid""", home=home)
    return {'balance':points_balance(conn,owner),'rewards':items,'history':[dict(row) for row in history],
            'chapters':[dict(row) | dict(zip(('title','story'),CHAPTERS[row['code']])) for row in chapters]}


def select_reward(conn, member, code, version):
    item = next((row for row in catalog(conn, member)['rewards'] if row['code']==code),None)
    if not item:
        error(404,'reward_missing','Награда не найдена.')
    if item['version']!=version:
        error(409,'outdated','Условия изменились. Проверь новую версию.')
    return item


@router.get('/rewards')
def list_rewards(member=Depends(current)):
    with transaction() as conn:
        return catalog(conn,member)


@router.patch('/rewards/{code}')
def edit(code:str, body:Terms, request:Request,
         key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        select_reward(conn,member,code,body.version)
        if code not in REAL or not body.title.strip() or (code=='wish' and body.ceiling is None):
            error(422,'reward_terms','Укажи название, баллы и денежный лимит для хотелки.')
        write(conn, """UPDATE reward_terms SET title=:title,points=:points,ceiling=:ceiling,version=version+1
            WHERE household_id=:home AND code=:code""", title=body.title.strip(),points=body.points,
            ceiling=body.ceiling,home=member['household_id'],code=code)
        return catalog(conn,member)
    return command(request,member,body,key,apply)


@router.post('/rewards/{code}/approve')
def approve(code:str, body:Version, request:Request,
            key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        item=select_reward(conn,member,code,body.version)
        if code not in REAL or not item['points']:
            error(409,'reward_terms','Сначала заполни условия.')
        write(conn, """INSERT INTO reward_approval VALUES(:home,:code,:owner,:version)
            ON CONFLICT(household_id,code,member_id) DO UPDATE SET version=excluded.version""",
            home=member['household_id'],code=code,owner=member['id'],version=body.version)
        return catalog(conn,member)
    return command(request,member,body,key,apply)


@router.post('/redemptions')
def buy(body:Purchase, request:Request,
        key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        owner,home=member['id'],member['household_id']
        item=select_reward(conn,member,body.code,body.version)
        kind=item['kind']
        partner=one(conn,'SELECT id FROM member WHERE household_id=:home AND id<>:owner',home=home,owner=owner)
        if kind!='mel' and not partner:
            error(409,'partner_missing','Для подарка нужен партнер.')
        if kind=='promise' and (not item['points'] or len(item['approvals'])!=2):
            error(409,'approval_required','Оба участника должны подтвердить условия.')
        if kind=='mel' and one(conn,"SELECT 1 FROM redemption WHERE household_id=:home AND code=:code AND kind='mel'",
                               home=home,code=body.code):
            error(409,'already_awarded','У Мела уже есть эта награда.')
        if points_balance(conn,owner)<item['points']:
            error(409,'insufficient_points','Не хватает баллов.')
        write(conn, """INSERT INTO redemption(id,household_id,code,title,kind,buyer_id,recipient_id,points,
            ceiling,terms_version,bought_day,status)
            VALUES(:id,:home,:code,:title,:kind,:buyer,:recipient,:points,:ceiling,:version,:day,:status)""",
            id=str(uuid4()),home=home,code=body.code,title=item['title'],kind=kind,buyer=owner,
            recipient=partner['id'] if kind=='gift' else owner,points=item['points'],ceiling=item['ceiling'],
            version=body.version,day=home_date(member).isoformat(),
            status={'gift':'sealed','mel':'awarded','promise':'pending'}[kind])
        return catalog(conn,member)
    return command(request,member,body,key,apply)


@router.post('/redemptions/{id}')
def decide(id:str, body:Decision, request:Request,
           key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        owner=member['id']
        item=one(conn,'SELECT * FROM redemption WHERE id=:id AND household_id=:home',id=id,home=member['household_id'])
        if not item:
            error(404,'redemption_missing','Покупка не найдена.')
        refund=None
        if body.action=='open' and item['status']=='sealed' and item['recipient_id']==owner:
            status='opened'
        elif body.action=='fulfill' and item['status']=='pending' and item['buyer_id']!=owner:
            status='fulfilled'
        elif body.action=='cancel' and item['status']=='pending':
            status,refund='cancelled',home_date(member).isoformat()
        else:
            error(409,'redemption_unavailable','Действие больше недоступно.')
        write(conn,'UPDATE redemption SET status=:status,refunded_day=:refund WHERE id=:id',
              id=id,status=status,refund=refund)
        return catalog(conn,member)
    return command(request,member,body,key,apply)
