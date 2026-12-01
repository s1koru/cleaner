import { useEffect, useRef, useState } from 'react'
import { api, ApiError, type Profile } from '../api'
import {
  emptyDraft, isAlreadyApplied, projectDraft, readDraft, updateDraft,
  type CleaningCommand, type Plan,
} from '../cleaningStorage'

export function useCleaningDraft(user: Profile) {
  const [draft, setDraft] = useState(emptyDraft)
  const [busy, setBusy] = useState(false)
  const [online, setOnline] = useState(navigator.onLine)
  const [message, setMessage] = useState('')
  const [result, setResult] = useState<Plan['result']>(null)
  const syncing = useRef(false)
  const directChange = useRef(false)
  const saving = useRef(false)
  const revision = useRef(0)
  const lastCommand = useRef<{ signature: string, key: string } | null>(null)
  const active = useRef(false)

  function show(next: typeof draft) {
    if (active.current) setDraft(next)
  }

  async function savePlan(plan: Plan, expectedRevision = revision.current) {
    const { result: completed, ...snapshot } = plan
    show(await updateDraft(user.id, current => revision.current !== expectedRevision || (current.queue.length && !current.conflict)
      ? current : { ...current, plan: snapshot }))
    if (active.current && completed) setResult(completed)
  }

  async function sync() {
    if (syncing.current || directChange.current || !active.current) return
    syncing.current = true
    const expectedRevision = revision.current
    try {
      let current = await readDraft(user.id)
      show(current)
      if (!navigator.onLine) return
      let profile = user
      if (!profile.csrf_token) {
        profile = await api<Profile>('/me')
        if (profile.id !== user.id) {
          setMessage('В браузере открыт другой профиль. Войди снова, чтобы отправить свои изменения.')
          return
        }
      }
      while (active.current && !directChange.current && current.queue.length && !current.conflict) {
        const command = current.queue[0]
        try {
          const { result: completed, ...plan } = await api<Plan>(command.endpoint, {
            method: 'POST', csrf: profile.csrf_token, body: command.body, idempotencyKey: command.id,
          })
          current = await updateDraft(user.id, latest => latest.queue[0]?.id === command.id
            ? { plan, queue: latest.queue.slice(1) } : latest)
          show(current)
          if (active.current && completed) setResult(completed)
        } catch (error) {
          if (!(error instanceof ApiError)) throw error
          if (![403, 404, 409, 422].includes(error.status) || error.code === 'origin' || error.code === 'csrf') throw error
          const plan = await api<Plan>('/today')
          const matched = error.code === 'outdated' && isAlreadyApplied(command, plan, user.id)
          current = await updateDraft(user.id, latest => latest.queue[0]?.id !== command.id ? latest
            : matched ? { plan, queue: latest.queue.slice(1) }
            : { ...latest, plan, conflict: error.message })
          show(current)
        }
      }
      if (!active.current || directChange.current) return
      await savePlan(await api<Plan>('/today'), expectedRevision)
      setOnline(true)
    } catch (error) {
      if (!active.current) return
      if (error instanceof ApiError && error.status === 401) {
        setMessage('Войди снова, чтобы отправить изменения.')
      } else if (error instanceof ApiError) {
        setMessage(error.message)
      } else {
        setOnline(false)
      }
    } finally {
      syncing.current = false
    }
  }

  useEffect(() => {
    active.current = true
    void sync()
    const poll = () => { if (!document.hidden) void sync() }
    const onlineChanged = () => { setOnline(navigator.onLine); poll() }
    const timer = window.setInterval(poll, 5000)
    document.addEventListener('visibilitychange', poll)
    window.addEventListener('online', onlineChanged)
    window.addEventListener('offline', onlineChanged)
    return () => {
      active.current = false
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', poll)
      window.removeEventListener('online', onlineChanged)
      window.removeEventListener('offline', onlineChanged)
    }
  }, [user.id, user.csrf_token])

  async function enqueue(action: CleaningCommand['action'], endpoint: string, checked?: number[]) {
    if (saving.current || directChange.current) return
    saving.current = true
    setBusy(true)
    setMessage('')
    try {
      show(await updateDraft(user.id, current => {
        const session = projectDraft(current)?.session
        if (!session || current.conflict) return current
        const task = session.task
        const isTaskAction = action === 'steps' || action === 'complete'
        const expected = isTaskAction ? task?.version : session.version
        const target = isTaskAction ? task?.id : session.id
        if (!expected || endpoint.split('/')[2] !== target) return current
        if ((action === 'pause' && (session.status !== 'active' || !task)) ||
            (action === 'resume' && (session.status !== 'paused' || !task))) return current
        const previous = current.queue.at(-1)
        const command: CleaningCommand = {
          id: crypto.randomUUID(), sessionId: session.id, previousId: previous?.id || null, endpoint, action,
          body: { expected_version: expected, occurred_at: Math.floor(Date.now() / 1000), checked },
        }
        return { ...current, queue: [...current.queue, command] }
      }))
    } catch {
      setMessage('Не удалось сохранить действие на устройстве. Попробуй еще раз.')
    } finally {
      saving.current = false
      setBusy(false)
      void sync()
    }
  }

  async function change(endpoint: string, body: Record<string, unknown>) {
    if (directChange.current || saving.current || !online || !user.csrf_token) return false
    directChange.current = true
    revision.current++
    setBusy(true)
    setMessage('')
    const signature = endpoint + JSON.stringify(body)
    if (lastCommand.current?.signature !== signature) lastCommand.current = { signature, key: crypto.randomUUID() }
    try {
      if ((await readDraft(user.id)).queue.length) return false
      const next = await api<Plan>(endpoint, {
        method: 'POST', body, csrf: user.csrf_token, idempotencyKey: lastCommand.current.key,
      })
      await savePlan(next)
      lastCommand.current = null
      return true
    } catch (error) {
      if (error instanceof ApiError && error.status < 500) lastCommand.current = null
      setMessage(error instanceof ApiError ? error.message : 'Связь пропала. Повтори действие после восстановления сети.')
      return false
    } finally {
      directChange.current = false
      setBusy(false)
      void sync()
    }
  }

  async function discardConflict() {
    try {
      show(await updateDraft(user.id, current => current.conflict ? { plan: current.plan, queue: [] } : current))
      void sync()
    } catch {
      setMessage('Не удалось удалить изменения с устройства.')
    }
  }

  return { draft, plan: projectDraft(draft), busy, online, message, result, setResult, enqueue, change,
    sync, discardConflict }
}
