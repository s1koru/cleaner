import { TaskPhotos } from './TaskPhotos'
import React, { useEffect, useState } from 'react'
import { api, type Profile } from '../api'
import type { Plan, Session, Task } from '../cleaningStorage'
import { useCleaningDraft } from './useCleaningDraft'
import { TodayCompetition } from './Competition'
import { Companion } from './Companion'
import type { MelMood } from './melLines'

const statusText = { planned: 'В плане', active: 'В процессе', completed: 'Готово', already_clean: 'Уже чисто' }
const ordered = new Set(['kitchen-floor', 'hall-floor', 'bath-floor', 'room-floor', 'laundry'])

function Timer({ session }: { session: Session }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    setNow(Date.now())
    if (!session.running_since) return
    const id = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(id)
  }, [session.running_since])
  const seconds = session.elapsed + (session.running_since ? Math.max(0, Math.floor(now / 1000) - session.running_since) : 0)
  const time = [Math.floor(seconds / 60), seconds % 60].map(value => String(value).padStart(2, '0')).join(':')
  return <p className="timer" aria-label={session.status === 'paused' ? 'Таймер на паузе' : 'Активное время'}>{time}</p>
}

export function CleaningToday({ user }: { user: Profile }) {
  const { draft, plan, busy, online, message, result, setResult, enqueue, change, sync, discardConflict } = useCleaningDraft(user)
  const [selected, setSelected] = useState<string | null>(null)
  const [choosing, setChoosing] = useState(false)
  const onlineOnly = busy || !online || !user.csrf_token || draft.queue.length > 0
  if (!plan) return <section className="card">
    <p role={message || !online ? 'alert' : 'status'}>{message || (online ? 'Загружаем план…' : 'План пока не сохранен на этом устройстве.')}</p>
    {(message || !online) && <button onClick={sync}>Повторить</button>}
  </section>

  const current = plan.session?.task
  const session = plan.session
  const mine = plan.tasks.filter(task => task.member_id === user.id || task.member_id === null)
  const partner = plan.tasks.filter(task => task.member_id && task.member_id !== user.id)
  const pending = plan.paid_skip ? [] : mine.filter(task => task.status === 'planned')
  const recommendation = pending.find(task => task.id === (selected || plan.recommended)) || pending[0]
  async function onlineAction(task: Task, action: 'start' | 'skip-clean') {
    if (await change('/tasks/' + task.id + '/' + action, { expected_version: task.version })) {
      setChoosing(false)
      setSelected(null)
    }
  }
  const sessionAction = (action: 'pause' | 'resume' | 'finish') => {
    if (session) return enqueue(action, '/sessions/' + session.id + '/' + action)
  }
  const waitingForLaundry = current?.template_code === 'laundry' && current.steps.length === 3 &&
    session?.status === 'paused' && current.checked.includes(1) && !current.checked.includes(2)
  const editingDisabled = busy || Boolean(draft.conflict)
  const mood: MelMood = !online ? 'offline' : plan.paid_skip ? 'rest' :
    result?.finished_tasks || (session?.finished_tasks && !current) ? 'done' :
      waitingForLaundry ? 'washed' : session?.status === 'paused' ? 'paused' :
      current ? 'cleaning' : recommendation?.template_code === 'dishes' ? 'dishes' : recommendation ? 'ready' : 'clear'

  return <>
    <div className="plan-header">
      <p>{user.display_name}</p><p>{plan.balance} очк.</p>
    </div>
    {plan.streak && <p className="hint">Серия: {plan.streak.days} дн. · Заморозки: {plan.streak.freezes}</p>}
    <Companion mood={mood} compact={Boolean(current)} cushion={Boolean(plan.mel_cushion)} />
    {message && <p className="error" role="alert">{message}</p>}
    {!online && <p className="hint" role="status">Без сети. Можно продолжить начатое дело.</p>}
    {draft.conflict ? <section className="card" aria-label="Изменения на устройстве">
      <p role="alert">{draft.conflict} Неотправленные действия сохранены на устройстве.</p>
      <button className="secondary" onClick={discardConflict}>Удалить эти изменения</button>
    </section> : draft.queue.length > 0 && <p className="hint" role="status">
      Ожидает отправки: {draft.queue.length}. Баллы появятся после подтверждения.
    </p>}
    {result && <section className="card">
      <h2>Уборка закончена</h2>
      <p>Готово дел: {result.finished_tasks}. Активное время: {Math.floor(result.elapsed / 60)} мин {result.elapsed % 60} сек. За дела: +{result.points} очк.</p>
      {result.finished_tasks > 0 && user.partner_name && <p className="hint">Партнер может оценить эту уборку.</p>}
      <button className="secondary" onClick={() => setResult(null)}>К плану</button>
    </section>}
    {current && session ? <section className="card">
      <p className="hint">{current.zone} · {current.minutes} мин</p>
      <h2>{current.title}</h2>
      <Timer session={session} />
      <details><summary>Фото до и после</summary>
        <TaskPhotos key={current.id} id={current.id} user={user} editable active/>
      </details>
      <ul className="checklist">{current.steps.map((step, index) => <li key={index}>
        <label>
          <input type="checkbox" checked={current.checked.includes(index)}
            disabled={editingDisabled || (waitingForLaundry && index === 2) ||
              (ordered.has(current.template_code) && (index > current.checked.length || current.checked.includes(index + 1)))}
            onChange={event => {
              const checked = event.target.checked ? [...current.checked, index] : current.checked.filter(item => item !== index)
              void enqueue('steps', '/tasks/' + current.id + '/steps', checked)
            }} />
          {step}
        </label>
      </li>)}</ul>
      <button disabled={editingDisabled || current.checked.length !== current.steps.length}
        onClick={() => enqueue('complete', '/tasks/' + current.id + '/complete')}>
        Дело готово
      </button>
      <button className="secondary" disabled={editingDisabled} onClick={() => sessionAction(session.status === 'paused' ? 'resume' : 'pause')}>
        {waitingForLaundry ? 'Стирка закончилась' : session.status === 'paused' ? 'Продолжить' : 'Пауза'}
      </button>
      <button className="text-button" disabled={onlineOnly} onClick={() => onlineAction(current, 'skip-clean')}>Уже чисто</button>
    </section> : <>
      {recommendation ? <section className="card">
        <h2>{recommendation.template_code === 'dishes' && !selected
          ? 'Есть 5 минут? Давай освободим раковину' : recommendation.title}</h2>
        <p>{recommendation.zone} · {recommendation.minutes} мин · +{recommendation.minutes} очк.</p>
        <button disabled={onlineOnly} onClick={() => onlineAction(recommendation, 'start')}>Начать</button>
        {pending.length > 1 && <button className="secondary" onClick={() => setChoosing(!choosing)} disabled={busy}>
          {choosing ? 'Скрыть список' : 'Выбрать другое'}
        </button>}
        <button className="text-button" disabled={onlineOnly} onClick={() => onlineAction(recommendation, 'skip-clean')}>Уже чисто</button>
        {choosing && <ul className="task-list">{pending.map(task => <li key={task.id}>
          <button className="secondary" onClick={() => { setSelected(task.id); setChoosing(false) }}>
            {task.title} · {task.minutes} мин
          </button>
        </li>)}</ul>}
      </section> : plan.paid_skip ? <section className="card"><h2>Сегодня отдыхаешь</h2>
        <p>Пропуск оформлен. Серия сохранится.</p>
      </section> : <section className="card"><h2>План на сегодня закрыт</h2><p>Все доступные тебе дела проверены.</p>
        {plan.can_special && <button disabled={onlineOnly} onClick={() => change('/special', { day: plan.date })}>
          Открыть особое поручение
        </button>}
      </section>}
    </>}
    {plan.adjustable && plan.adjustable.seconds >= 60 && <form className="card" onSubmit={event => {
      event.preventDefault()
      const minutes = Number(new FormData(event.currentTarget).get('minutes'))
      void change('/timer/' + plan.adjustable!.id + '/shorten', { seconds: minutes * 60 })
    }}>
      {plan.adjustable.seconds >= 3600 && <p>Один интервал длился больше часа. Проверь время.</p>}
      <label>Убрать минуты из последнего интервала<input name="minutes" type="number" min={1}
        max={Math.floor(plan.adjustable.seconds / 60)} required/></label>
      <button className="secondary" disabled={onlineOnly}>Скорректировать время</button>
    </form>}
    {user.partner_name && <SwapPanel user={user} mine={pending.filter(task => task.member_id === user.id)}
      theirs={partner.filter(task => task.status === 'planned')} offers={plan.swaps || []}
      disabled={onlineOnly || Boolean(plan.paid_skip)} change={change}/>}
    {session && <button className="secondary finish" disabled={editingDisabled} onClick={() => sessionAction('finish')}>Закончить уборку</button>}
    {plan.can_skip_today && Boolean(pending.length) && <button className="secondary finish"
      disabled={onlineOnly || plan.balance < (plan.skip_cost ?? 30)} onClick={() => {
        if (window.confirm('Пропустить уборку сегодня за ' + plan.skip_cost + ' баллов? Серия сохранится.')) {
          void change('/today/skip', { expected_date: plan.date })
        }
      }}>Пропустить день за {plan.skip_cost} баллов</button>}
    <section aria-labelledby="my-tasks">
      <h2 id="my-tasks">{user.partner_name ? 'Мои дела' : 'Доступные дела'}</h2>
      <TaskList tasks={mine} user={user} transfer={user.partner_name && !plan.paid_skip && plan.transfer_cost !== undefined ? {
        cost: plan.transfer_cost, enabled: !onlineOnly && plan.balance >= plan.transfer_cost,
        owner: user.id, apply: (task) => {
          if (window.confirm('Передать партнеру дело "' + task.title + '" за ' + plan.transfer_cost + ' баллов?')) {
            void change('/tasks/' + task.id + '/transfer', { expected_version: task.version })
          }
        },
      } : undefined} />
    </section>
    {partner.length > 0 && <details className="card"><summary>Дела партнера</summary><TaskList tasks={partner} user={user} /></details>}
    <TodayCompetition user={user} disabled={onlineOnly} resting={Boolean(plan.paid_skip)} change={change}
      showJoint={new Date(plan.date + 'T00:00:00Z').getUTCDay() === 0 || location.hash === '#joint'} />
    {!user.partner_name && <p className="hint">Можно убираться одному. Второго участника можно пригласить в <a href="/settings">настройках</a>.</p>}
  </>
}

function TaskList({ tasks, transfer, user }: {
  tasks: Task[], user: Profile, transfer?: { cost: number, enabled: boolean, owner: string, apply: (task: Task) => void }
}) {
  return tasks.length ? <ul className="task-list">{tasks.map(task => <li key={task.id}>
    <span>{task.title}<small>{task.zone} · {task.minutes} мин</small></span>
    <small className="task-status">{statusText[task.status]}</small>
    {task.status === 'completed' && <details><summary>Фото</summary>
      <TaskPhotos id={task.id} user={user} editable={task.member_id === user.id}/>
    </details>}
    {transfer && task.status === 'planned' && task.member_id === transfer.owner && <button
      className="secondary" disabled={!transfer.enabled} onClick={() => transfer.apply(task)}>
      Передать за {transfer.cost} баллов
    </button>}
  </li>)}</ul> : <p className="hint">Пока здесь пусто.</p>
}

function SwapPanel({ user, mine, theirs, offers, disabled, change }: {
  user: Profile, mine: Task[], theirs: Task[], offers: NonNullable<Plan['swaps']>, disabled: boolean,
  change: (path: string, body: Record<string, unknown>) => Promise<boolean>,
}) {
  if (!offers.length && (!mine.length || !theirs.length)) return null
  return <details className="card">
    <summary>Обмен делами{offers.length ? ' · ' + offers.length : ''}</summary>
    {offers.map(offer => {
      const sent = user.id === offer.proposer
      return <section key={offer.id}>
        <p>{sent ? 'Ты предложил(а): ' : 'Партнер предложил: '}{offer.mine} ↔ {offer.theirs}</p>
        {!sent && <button className="secondary" disabled={disabled}
          onClick={() => change('/swaps/' + offer.id, { action: 'accept' })}>Принять</button>}
        <button className="text-button" disabled={disabled}
          onClick={() => change('/swaps/' + offer.id, { action: 'decline' })}>
          {sent ? 'Отозвать' : 'Отклонить'}
        </button>
      </section>
    })}
    {!!mine.length && !!theirs.length && <form onSubmit={event => {
      event.preventDefault()
      const form = new FormData(event.currentTarget)
      const own = mine.find(task => task.id === form.get('mine'))
      const other = theirs.find(task => task.id === form.get('theirs'))
      if (own && other) void change('/swaps', { mine: own.id, theirs: other.id,
        mine_version: own.version, theirs_version: other.version })
    }}>
      <label>Твое дело<select name="mine">{mine.map(task => <option key={task.id} value={task.id}>{task.title}</option>)}</select></label>
      <label>Дело партнера<select name="theirs">{theirs.map(task => <option key={task.id} value={task.id}>{task.title}</option>)}</select></label>
      <button className="secondary" disabled={disabled}>Предложить обмен</button>
    </form>}
  </details>
}

type Template = { version: number, code: string, zone_code: string, title: string, minutes: number, cadence: string, steps: string[] }
const cadenceNames: Record<string, string> = {
  daily: 'ежедневно', weekly: 'раз в неделю', fortnight: 'раз в две недели',
  stove: 'два раза в неделю: пн и чт', extra: 'по желанию',
}

export function ZoneCatalog({ zones, icons, user }: { user: Profile, zones: { id: string, code: string, name: string }[], icons: Record<string, string> }) {
  const [catalog, setCatalog] = useState<Template[]>([])
  const [failed, setFailed] = useState(false)
  const [editing, setEditing] = useState('')
  const [status, setStatus] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => {
    api<Template[]>('/templates').then(setCatalog).catch(() => setFailed(true))
  }, [])
  return <>
    {failed && <p role="alert">Не удалось загрузить шаблоны дел.</p>}
    {status && <p role="status">{status}</p>}
    <ul className="zones">{zones.map(zone => <li className="card" key={zone.id}>
      <details>
        <summary><span className="zone-icon" aria-hidden="true">{icons[zone.code]}</span>{zone.name}</summary>
        <ul className="task-list">{catalog.filter(task => task.zone_code === zone.code).map(task => <li key={task.code}>
          <span>{task.title}<small>{cadenceNames[task.cadence]}</small></span>
          <small>{task.minutes} мин</small>
          {user.csrf_token && <button className="text-button" onClick={() => setEditing(editing === task.code ? '' : task.code)}>
            {editing === task.code ? 'Закрыть' : 'Изменить'}
          </button>}
          {editing === task.code && <form onSubmit={async event => {
            event.preventDefault()
            const values = new FormData(event.currentTarget)
            setSaving(true); setStatus('')
            try {
              await api('/templates/' + task.code, { method: 'PATCH', csrf: user.csrf_token,
                body: { version: task.version, minutes: Number(values.get('minutes')), cadence: values.get('cadence') } })
              setCatalog(await api<Template[]>('/templates'))
              setEditing('')
              setStatus('Новые условия применятся к следующим экземплярам дела.')
            } catch { setStatus('Не удалось сохранить. Обнови каталог и попробуй снова.') }
            finally { setSaving(false) }
          }}>
            <label>Минуты<input name="minutes" type="number" min={1} max={25} defaultValue={task.minutes} required/></label>
            <label>Периодичность<select name="cadence" defaultValue={task.cadence}>
              {(task.cadence === 'extra' ? ['extra'] : task.code === 'stove' ? ['daily','stove','weekly','fortnight']
                : ['daily','weekly','fortnight']).map(code => <option key={code} value={code}>{cadenceNames[code]}</option>)}
            </select></label>
            <button disabled={saving}>Сохранить</button>
          </form>}
        </li>)}</ul>
      </details>
    </li>)}</ul>
  </>
}

