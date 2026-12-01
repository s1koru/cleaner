from time import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from backend.app.api.auth import current, error, mutation
from backend.app.api.cleaning import command
from backend.app.services.cleaning import home_date, one, skipped_day, today_view, transaction, write

router = APIRouter()


class Swap(BaseModel):
    mine: str
    theirs: str
    mine_version: int
    theirs_version: int


class SwapDecision(BaseModel):
    action: Literal['accept','decline']


class TemplateSettings(BaseModel):
    version: int = Field(ge=1)
    minutes: int = Field(ge=1,le=25)
    cadence: Literal['daily','weekly','fortnight','stove','extra']


class Adjustment(BaseModel):
    seconds: int = Field(ge=1,le=86400)


def eligible(conn, home, task_id, day):
    return one(conn, """SELECT t.* FROM task_instance t JOIN task_template p ON p.code=t.template_code
        WHERE t.id=:id AND t.household_id=:home AND t.plan_date=:day AND t.status='planned'
        AND p.cadence<>'retired' AND NOT EXISTS (SELECT 1 FROM time_interval i WHERE i.task_id=t.id)""",
        id=task_id,home=home,day=day)


@router.post('/swaps')
def offer(body:Swap,request:Request,key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'),
          member=Depends(mutation)):
    def apply(conn):
        day=home_date(member).isoformat()
        owner,home=member['id'],member['household_id']
        mine,theirs=(eligible(conn,home,task,day) for task in (body.mine,body.theirs))
        if (not mine or not theirs or mine['member_id']!=owner or theirs['member_id'] in (None,owner)
                or mine['version']!=body.mine_version or theirs['version']!=body.theirs_version
                or skipped_day(conn,owner,day) or skipped_day(conn,theirs['member_id'],day)):
            error(409,'swap_changed','Назначения изменились. Обнови план.')
        if one(conn,"""SELECT 1 FROM task_swap WHERE household_id=:home AND day=:day AND status='pending'
                       AND mine=:mine AND theirs=:theirs AND mine_version=:mv AND theirs_version=:tv""",
               home=home,day=day,mine=body.mine,theirs=body.theirs,mv=body.mine_version,tv=body.theirs_version):
            error(409,'swap_pending','Предложение уже отправлено.')
        write(conn, """INSERT INTO task_swap(id,household_id,proposer,partner,mine,theirs,mine_version,theirs_version,day)
            VALUES(:id,:home,:owner,:partner,:mine,:theirs,:mine_version,:theirs_version,:day)""",
            id=str(uuid4()),home=home,owner=owner,partner=theirs['member_id'],day=day,**body.model_dump())
        return today_view(conn,member)
    return command(request,member,body,key,apply)


@router.post('/swaps/{identifier}')
def resolve(identifier:str,body:SwapDecision,request:Request,
            key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'),member=Depends(mutation)):
    def apply(conn):
        owner,home=member['id'],member['household_id']
        day=home_date(member).isoformat()
        row=one(conn,"SELECT * FROM task_swap WHERE id=:id AND household_id=:home AND day=:day AND status='pending'",
                id=identifier,home=home,day=day)
        if not row or (owner != row['partner'] and (body.action!='decline' or owner!=row['proposer'])):
            error(404,'swap_missing','Предложение недоступно.')
        if body.action=='accept':
            for key,person in (('mine','proposer'),('theirs','partner')):
                task=eligible(conn,home,row[key],day)
                if (not task or task['member_id']!=row[person] or task['version']!=row[key+'_version']
                        or skipped_day(conn,row[person],day)):
                    error(409,'swap_changed','Дело уже изменилось. Отклони это предложение.')
            write(conn, "UPDATE task_instance SET member_id=CASE WHEN id=:mine THEN :partner ELSE :proposer END,version=version+1 WHERE id IN (:mine,:theirs)",
                  **{key:row[key] for key in ('mine','theirs','partner','proposer')})
        write(conn,'UPDATE task_swap SET status=:status WHERE id=:id',id=identifier,
              status='accepted' if body.action=='accept' else 'declined')
        return today_view(conn,member)
    return command(request,member,body,key,apply)


@router.patch('/templates/{code}')
def settings(code:str,body:TemplateSettings,member=Depends(mutation)):
    with transaction() as conn:
        item=one(conn,"SELECT * FROM task_template WHERE code=:code AND cadence<>'retired'",code=code)
        if not item or item['version']!=body.version:
            error(409,'outdated','Шаблон изменился. Обнови список.')
        if (item['cadence']=='extra') != (body.cadence=='extra') or (body.cadence=='stove' and code!='stove'):
            error(422,'cadence','Выбери доступную периодичность.')
        write(conn,'UPDATE task_template SET minutes=:minutes,cadence=:cadence,version=version+1 WHERE code=:code',
              code=code,minutes=body.minutes,cadence=body.cadence)
    return {'version':body.version+1}


@router.post('/timer/{identifier}/shorten')
def shorten(identifier:str,body:Adjustment,request:Request,
            key:str=Header(min_length=8,max_length=80,alias='Idempotency-Key'),member=Depends(mutation)):
    def apply(conn):
        row=one(conn,"""SELECT i.*,s.status FROM time_interval i JOIN cleaning_session s ON s.id=i.session_id
            WHERE i.id=:id AND s.member_id=:owner AND i.discarded=0""",id=identifier,owner=member['id'])
        now=int(time())
        if not row or row['ended_at'] is None or body.seconds>row['ended_at']-row['started_at']:
            error(409,'timer_interval','Сначала поставь таймер на паузу. Проверь длину интервала.')
        end=row['ended_at']-body.seconds
        write(conn,'UPDATE time_interval SET ended_at=:end WHERE id=:id',end=end,id=identifier)
        write(conn,'INSERT INTO timer_adjustment VALUES(:key,:id,:old,:end,:now)',
              key=str(uuid4()),id=identifier,old=row['ended_at'],end=end,now=now)
        return today_view(conn,member)
    return command(request,member,body,key,apply)
