import React, { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, type Profile } from '../api'
import { useCleaningDraft } from './useCleaningDraft'

type ReviewedSession = {
  id: string, date: string, display_name: string, tasks: string[], base: number,
  rating: number | null, comment: string | null, bonus_delta: number | null,
}
type Competition = {
  pending: ReviewedSession[], mine: ReviewedSession[], personal_open: boolean,
  joint: { id: string, participants: { member_id: string, display_name: string, status: string }[] } | null,
}
type Submit = (endpoint: string, body: Record<string, unknown>) => Promise<boolean>
type WeeklyMember = {
  id: string, display_name: string, active_seconds: number, days: number, tasks: number,
  base: number, bonus: number, earned: number, spent: number, refunded: number, balance: number,
}
type WeekSummary = {
  start: string, end: string, current: boolean, members: WeeklyMember[], active_seconds: number,
  joint_results: { id: string, date: string, active_seconds: number,
    members: Pick<WeeklyMember, 'id' | 'display_name' | 'active_seconds'>[] }[],
}

const labelDate = new Intl.DateTimeFormat('ru-RU', { day: 'numeric', month: 'long', timeZone: 'UTC' })
const formatDate = (date: string) => labelDate.format(new Date(date + 'T00:00:00Z'))
const formatTime = (seconds: number) => new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 }).format(seconds / 60)

function useCompetition(owner: string) {
  const [data, setData] = useState<Competition | null>(null)
  const [updated, setUpdated] = useState(0)
  useEffect(() => {
    let live = true
    let inFlight = false
    async function refresh() {
      if (inFlight || document.hidden) return
      inFlight = true
      try {
        const next = await api<Competition>('/competition')
        if (live) setData(next)
      } catch {
        // Keep the last successful snapshot during a temporary outage.
      } finally {
        inFlight = false
      }
    }
    void refresh()
    const timer = window.setInterval(refresh, 5000)
    window.addEventListener('online', refresh)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      live = false
      window.clearInterval(timer)
      window.removeEventListener('online', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [owner, updated])
  return { data, invalidate: () => setUpdated(value => value + 1) }
}

function JointControls({ user, data, disabled, submit }: {
  user: Profile, data: Competition, disabled: boolean, submit: Submit,
}) {
  const joint = data.joint
  const me = joint?.participants.find(person => person.member_id === user.id)
  const caption = joint ? 'Совместная уборка' : 'Уборка вместе'

  function join() {
    if (data.personal_open && !window.confirm('Продолжить личную уборку вместе? Выполненные дела останутся в личной сессии.')) return
    void submit(joint ? '/joint-sessions/' + joint.id + '/join' : '/joint-sessions',
      { attach_current: data.personal_open })
  }

  return <section className="card">
    <h2>{caption}</h2>
    {joint && <ul className="task-list">{joint.participants.map(person => <li key={person.member_id}>
      <span>{person.display_name}</span>
      <small>{person.status === 'finished' ? 'Закончил(а)' :
        person.status === 'paused' ? 'На паузе' : 'Участвует'}</small>
    </li>)}</ul>}
    {!me && <button className="secondary" type="button" disabled={disabled} onClick={join}>
      {joint ? 'Присоединиться' : 'Начать вместе'}
    </button>}
    {me && joint && <button className="secondary" type="button" disabled={disabled} onClick={() => {
      if (window.confirm('Закончить общую уборку для обоих? Незаконченные дела вернутся в план.')) {
        void submit('/joint-sessions/' + joint.id + '/finish', { confirmed: true })
      }
    }}>Закончить для дома</button>}
  </section>
}

function ReviewCard({ session, disabled, submit }: { session: ReviewedSession, disabled: boolean, submit: Submit }) {
  const [rating, setRating] = useState<number | null>(null)
  const [comment, setComment] = useState('')
  function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (rating) void submit('/sessions/' + session.id + '/review', { rating, comment })
  }
  return <section className="card">
    <h2>Как прошла уборка?</h2>
    <p>{session.display_name} · {formatDate(session.date)}</p>
    <ul className="checklist">{session.tasks.map((task, index) => <li key={index}>{task}</li>)}</ul>
    <form onSubmit={send}>
      <fieldset disabled={disabled}>
        <legend>Оценка от 1 до 5</legend>
        <div className="rating-options">{[1, 2, 3, 4, 5].map(value => <label key={value}>
          <input type="radio" name={'rating-' + session.id} checked={rating === value}
            onChange={() => setRating(value)} />{value}
        </label>)}</div>
        <p className="hint">1 — осталось доделать. 5 — все готово.</p>
      </fieldset>
      <label>Комментарий по желанию<textarea rows={2} maxLength={300} value={comment}
        disabled={disabled} onChange={event => setComment(event.target.value)} /></label>
      <button type="submit" disabled={disabled || rating === null}>Отправить оценку</button>
    </form>
  </section>
}

export function TodayCompetition({ user, disabled, resting, change, showJoint }: {
  user: Profile, disabled: boolean, resting: boolean, change: Submit, showJoint: boolean,
}) {
  const { data, invalidate } = useCompetition(user.id)
  if (!data || !user.partner_name) return null
  const submit: Submit = async (endpoint, body) => {
    const done = await change(endpoint, body)
    invalidate()
    return done
  }
  return <>
    {(showJoint || data.joint) && <JointControls user={user} data={data} disabled={disabled || resting} submit={submit} />}
    {data.pending.map(session => <ReviewCard key={session.id} session={session} disabled={disabled} submit={submit} />)}
    {data.mine.length > 0 && <details className="card">
      <summary>Оценки моей уборки</summary>
      <ul className="task-list">{data.mine.map(session => <li key={session.id}><span>
        {formatDate(session.date)} · За дела +{session.base}
        <small>{session.rating === null ? 'Партнер еще не оценил уборку' :
          'Оценка ' + session.rating + ' из 5 · Добавлено ' + session.bonus_delta + ' очк.'}</small>
        {session.comment && <small>{session.comment}</small>}
      </span></li>)}</ul>
    </details>}
  </>
}

export function Week({ user }: { user: Profile }) {
  const { data, invalidate } = useCompetition(user.id)
  const { plan, draft, busy, online, message, change } = useCleaningDraft(user)
  const [selected, setSelected] = useState<string | null>(null)
  const [week, setWeek] = useState<WeekSummary | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let live = true
    let inFlight = false
    async function refresh() {
      if (inFlight) return
      inFlight = true
      try {
        const next = await api<WeekSummary>('/weeks' + (selected ? '?start=' + selected : ''))
        if (live) { setWeek(next); setError('') }
      } catch (error) {
        if (live) setError(error instanceof ApiError ? error.message : 'Неделя недоступна. Проверь подключение.')
      } finally {
        inFlight = false
        if (live) setLoading(false)
      }
    }
    void refresh()
    const timer = window.setInterval(() => { if (!document.hidden) void refresh() }, 5000)
    return () => { live = false; window.clearInterval(timer) }
  }, [selected, retry, user.id])

  function move(days: number) {
    if (!week) return
    const date = new Date(week.start + 'T00:00:00Z')
    date.setUTCDate(date.getUTCDate() + days)
    setLoading(true)
    setSelected(date.toISOString().slice(0, 10))
  }

  return <>
    {error && <section className="card"><p role="alert">{error}</p>
      <button onClick={() => setRetry(retry + 1)}>Повторить</button></section>}
    {loading && <p role="status">Обновляем неделю…</p>}
    {message && <p role="alert">{message}</p>}
    {user.partner_name && data && <JointControls user={user} data={data}
      disabled={busy || !online || !user.csrf_token || !plan || Boolean(plan.paid_skip) || draft.queue.length > 0}
      submit={async (endpoint, body) => {
        const done = await change(endpoint, body)
        invalidate()
        if (done) setRetry(value => value + 1)
        return done
      }} />}
    {week && <>
      <section className="card">
        <h2>{formatDate(week.start)} — {formatDate(week.end)}</h2>
        <div className="week-navigation">
          <button className="secondary" disabled={loading} onClick={() => move(-7)}>Предыдущая</button>
          <button className="secondary" disabled={loading || week.current} onClick={() => move(7)}>Следующая</button>
        </div>
        <p>Всего: {formatTime(week.active_seconds)} человеко-мин.</p>
      </section>
      {week.members.map(person => <section className="card" key={person.id}>
        <h2>{person.display_name}</h2>
        <p>{formatTime(person.active_seconds)} активных мин. · {person.days} дн. · {person.tasks} дел</p>
        <p>Заработано {person.earned} очк. · Потрачено {person.spent} очк.{person.refunded > 0 && ' · Возвращено ' + person.refunded}</p>
        <p className="hint">За дела {person.base} · За оценки {person.bonus} · Текущий баланс {person.balance}</p>
      </section>)}
      {week.joint_results.map(event => <section className="card" key={event.id}>
        <h2>Совместная уборка · {formatDate(event.date)}</h2>
        <p>{formatTime(event.active_seconds)} человеко-мин. за эту неделю</p>
        <ul className="task-list">{event.members.map(person => <li key={person.id}>
          <span>{person.display_name}</span><small>{formatTime(person.active_seconds)} мин.</small>
        </li>)}</ul>
      </section>)}
    </>}
    {data?.joint && <a href="/today#joint">Перейти к делам</a>}
  </>
}
