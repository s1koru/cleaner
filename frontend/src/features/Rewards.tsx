import React, { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type Profile } from '../api'

type Reward = { code: string, title: string, kind: string, version: number, points: number | null,
  ceiling: number | null, approvals: string[] }
type Gift = { id: string, code: string, title: string, kind: string, status: string, points: number,
  ceiling: number | null, buyer_id: string, recipient_id: string, sender: string }
type Catalog = { balance: number, rewards: Reward[], history: Gift[],
  chapters: { code: string, title: string, story: string, display_name: string }[] }
type Body = Record<string, string | number | null>
const statuses: Record<string, string> = { sealed: 'Запечатан', opened: 'Открыт', awarded: 'Подарок в доме',
  pending: 'Ждет исполнения', fulfilled: 'Исполнено', cancelled: 'Баллы возвращены' }

export function Rewards({ user }: { user: Profile }) {
  const [data, setData] = useState<Catalog | null>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [opened, setOpened] = useState('')
  const [retry, setRetry] = useState<{ path: string, method: string, body: Body } | null>(null)
  const pending = useRef<{ signature: string, key: string } | null>(null)
  const loading = useRef(false)
  const revision = useRef(0)
  async function refresh() {
    if (loading.current) return
    const before = revision.current
    loading.current = true
    try {
      const next = await api<Catalog>('/rewards')
      if (before === revision.current) setData(next)
    } catch (error) {
      if (!data) setMessage(error instanceof ApiError ? error.message : 'Каталог недоступен.')
    } finally { loading.current = false }
  }
  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => { if (!document.hidden) void refresh() }, 5000)
    return () => clearInterval(timer)
  }, [data === null])
  async function submit(path: string, body: Body, method = 'POST') {
    revision.current++
    setBusy(true)
    setMessage('')
    const signature = JSON.stringify([path, method, body])
    if (pending.current && pending.current.signature !== signature) {
      setBusy(false)
      setMessage('Сначала повтори последнее действие, чтобы уточнить его результат.')
      return false
    }
    const key = pending.current?.key || crypto.randomUUID()
    pending.current = { signature, key }
    setRetry({ path, method, body })
    try {
      setData(await api<Catalog>(path, { method, body, csrf: user.csrf_token, idempotencyKey: key }))
      pending.current = null
      setRetry(null)
      return true
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) {
        pending.current = null
        setRetry(null)
      }
      setMessage(error instanceof ApiError ? error.message : 'Связь прервалась. Повтори действие.')
      if (!pending.current) void refresh()
      return false
    } finally {
      revision.current++
      setBusy(false)
    }
  }

  function edit(event: FormEvent<HTMLFormElement>, item: Reward) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const ceiling = fields.get('ceiling')
    void submit('/rewards/' + item.code, { title: String(fields.get('title')),
      points: Number(fields.get('points')), ceiling: ceiling ? Number(ceiling) : null, version: item.version }, 'PATCH')
  }

  return <>
    {message && <p role="alert">{message}</p>}
    {retry && <button className="secondary" disabled={busy} onClick={() => submit(retry.path, retry.body, retry.method)}>Повторить отправку</button>}
    {!data ? <button onClick={refresh}>Загрузить каталог</button> : <>
      <p>Доступно {data.balance} баллов</p>
      {data.rewards.map(item => {
        const agreed = item.approvals.includes(user.id)
        const awarded = item.kind === 'mel' && data.history.some(gift => gift.code === item.code)
        const ready = item.kind !== 'promise' || item.approvals.length === 2
        return <section className="card" key={item.code}>
          <h2>{item.title}</h2>
          {item.points ? <p>{item.points} баллов{item.ceiling ? ' · До ' + item.ceiling + ' ₽' : ''}</p> : <p>Условия еще не заданы</p>}
          {item.kind === 'promise' && <>
            <details>
              <summary>Условия награды</summary>
              <form key={item.version} onSubmit={event => edit(event, item)}>
                <label>Название<input name="title" defaultValue={item.title} required maxLength={80}/></label>
                <label>Цена в баллах<input type="number" name="points" defaultValue={item.points ?? ''} required min={1} max={100000}/></label>
                <label>Лимит в рублях<input type="number" name="ceiling" defaultValue={item.ceiling ?? ''} required={item.code === 'wish'} min={1} max={1000000}/></label>
                <button disabled={busy}>Сохранить условия</button>
              </form>
            </details>
            <p>Согласовано {item.approvals.length} из 2</p>
            <button className="secondary" disabled={busy || agreed || !item.points}
              onClick={() => submit('/rewards/' + item.code + '/approve', { version: item.version })}>
              {agreed ? 'Условия подтверждены' : 'Подтвердить условия'}
            </button>
          </>}
          <button className="secondary"
            disabled={busy || awarded || !ready || !item.points || data.balance < item.points || (item.kind !== 'mel' && !user.partner_name)}
            onClick={() => {
              if (window.confirm('Потратить ' + item.points + ' баллов на "' + item.title + '"?')) {
                void submit('/redemptions', { code: item.code, version: item.version })
              }
            }}>
            {awarded ? 'У Мела уже есть подушка' : item.kind === 'gift' ? 'Подарить партнеру' : 'Получить за баллы'}
          </button>
        </section>
      })}
      <h2>Подарки и обещания</h2>
      {data.history.length === 0 && <p className="hint">Подарков пока нет.</p>}
      {data.history.map(gift => {
        const canOpen = gift.status === 'sealed' && gift.recipient_id === user.id
        const title = canOpen ? 'Подарок от ' + gift.sender : gift.title
        return <section className={'card' + (opened === gift.id ? ' reward-opened' : '')} key={gift.id}>
          <h3>{title}</h3>
          <p>{statuses[gift.status]} · {gift.points} баллов{gift.ceiling ? ' · До ' + gift.ceiling + ' ₽' : ''}</p>
          {gift.kind === 'mel' && <p>Подарил(а) {gift.sender}</p>}
          {canOpen && <button disabled={busy} onClick={async () => {
            if (await submit('/redemptions/' + gift.id, { action: 'open' })) setOpened(gift.id)
          }}>Открыть подарок</button>}
          {gift.status === 'pending' && <>
            {gift.buyer_id !== user.id && <button className="secondary" disabled={busy}
              onClick={() => submit('/redemptions/' + gift.id, { action: 'fulfill' })}>Отметить исполнение</button>}
            <button className="secondary" disabled={busy} onClick={() => {
              if (window.confirm('Отменить обещание и вернуть баллы?')) void submit('/redemptions/' + gift.id, { action: 'cancel' })
            }}>Отменить с возвратом</button>
          </>}
        </section>
      })}
      <h2>Альбом Мела</h2>
      {!data.chapters.length && <p className="hint">Главы открываются после уборки кухни, комнаты и кладовой.</p>}
      {data.chapters.map(chapter => <details className="card" key={chapter.code}>
        <summary>{chapter.title}</summary><p>{chapter.story}</p><p className="hint">Открыл(а) {chapter.display_name}</p>
      </details>)}
    </>}
  </>
}
