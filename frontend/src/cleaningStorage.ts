import type { Profile } from './api'

export type Task = {
  id: string
  title: string
  zone: string
  template_code: string
  minutes: number
  checked: number[]
  steps: string[]
  status: 'planned' | 'active' | 'completed' | 'already_clean'
  assignee: string | null
  member_id: string | null
  version: number
}

export type Session = {
  id: string
  status: 'active' | 'paused' | 'finished'
  version: number
  elapsed: number
  finished_tasks: number
  points: number
  running_since: number | null
  task: Task | null
}

export type Plan = {
  swaps?: { id: string, proposer: string, mine: string, theirs: string }[]
  adjustable?: { id: string, seconds: number } | null
  mel_cushion?: boolean
  can_special?: boolean
  date: string
  balance: number
  recommended: string | null
  session: Session | null
  tasks: Task[]
  streak?: { days: number, freezes: number, history: { date: string, state: string }[] }
  paid_skip?: boolean
  can_skip_today?: boolean
  skip_cost?: number
  transfer_cost?: number
  result?: Session
}

type Action = 'steps' | 'complete' | 'pause' | 'resume' | 'finish'
export type CleaningCommand = {
  id: string
  sessionId: string
  previousId: string | null
  endpoint: string
  action: Action
  body: { expected_version: number, occurred_at: number, checked?: number[] }
}

export type CleaningDraft = {
  plan: Plan | null
  queue: CleaningCommand[]
  conflict?: string
}

export const emptyDraft: CleaningDraft = { plan: null, queue: [] }
let connection: Promise<IDBDatabase> | undefined

function database() {
  if (!connection) connection = new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('cleaner-device', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('state')
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
  return connection
}

async function access<T>(key: string, update?: (value: T | undefined) => T | undefined) {
  const db = await database()
  return new Promise<T | undefined>((resolve, reject) => {
    const transaction = db.transaction('state', update ? 'readwrite' : 'readonly')
    const store = transaction.objectStore('state')
    const request = store.get(key)
    let value: T | undefined
    request.onsuccess = () => {
      value = request.result
      if (update) {
        value = update(value)
        if (value === undefined) store.delete(key)
        else store.put(value, key)
      }
    }
    transaction.oncomplete = () => resolve(value)
    transaction.onabort = () => reject(transaction.error)
  })
}

export const readDraft = async (owner: string) =>
  await access<CleaningDraft>('draft:' + owner) || emptyDraft

export const updateDraft = async (owner: string, update: (draft: CleaningDraft) => CleaningDraft) =>
  await access<CleaningDraft>('draft:' + owner, value => update(value || emptyDraft)) || emptyDraft

export const removeDraft = (owner: string) => access<CleaningDraft>('draft:' + owner, () => undefined)
export const readDeviceProfile = () => access<Profile>('profile')
export const saveDeviceProfile = (profile?: Profile) =>
  access<Profile>('profile', () => profile ? { ...profile, csrf_token: '' } : undefined)

function stopTimer(session: Session, at: number) {
  return {
    elapsed: session.elapsed + (session.running_since === null ? 0 : Math.max(0, at - session.running_since)),
    running_since: null,
  }
}

export function projectDraft(draft: CleaningDraft) {
  const plan = draft.plan
  if (!plan || draft.conflict || !draft.queue.length) return plan
  let { session, tasks } = plan
  for (const command of draft.queue) {
    if (!session || session.id !== command.sessionId) break
    const at = command.body.occurred_at
    let task = session.task
    switch (command.action) {
      case 'steps':
        if (task) {
          const checked = command.body.checked || []
          if (task.template_code === 'laundry' && task.steps.length === 3 &&
              checked.includes(1) && !task.checked.includes(1)) {
            session = { ...session, ...stopTimer(session, at), status: 'paused', version: session.version + 1 }
          }
          task = { ...task, checked, version: task.version + 1 }
        }
        break
      case 'pause':
        session = { ...session, ...stopTimer(session, at), status: 'paused', version: session.version + 1 }
        break
      case 'resume':
        session = { ...session, status: 'active', running_since: at, version: session.version + 1 }
        break
      case 'complete':
        if (task) task = { ...task, status: 'completed', version: task.version + 1 }
        session = { ...session, ...stopTimer(session, at), status: 'active', version: session.version + 1 }
        break
      case 'finish':
        if (task) task = { ...task, status: 'planned', version: task.version + 1 }
        session = null
        break
    }
    const updatedTask = task
    if (updatedTask) tasks = tasks.map(item => item.id === updatedTask.id ? updatedTask : item)
    if (session) session = { ...session, task: task?.status === 'active' ? task : null }
  }
  return { ...plan, tasks, session }
}

export function isAlreadyApplied(command: CleaningCommand, plan: Plan, owner: string) {
  const session = plan.session
  const nextVersion = command.body.expected_version + 1
  if (session?.id !== command.sessionId) return false
  const task = session.task
  switch (command.action) {
    case 'steps':
      return Boolean(task && task.id === command.endpoint.split('/')[2] && task.version === nextVersion &&
        [...task.checked].sort().join() === [...(command.body.checked || [])].sort().join())
    case 'complete':
      return plan.tasks.some(task => task.id === command.endpoint.split('/')[2] &&
        task.member_id === owner && task.version === nextVersion && task.status === 'completed')
    case 'pause':
      return session.version === nextVersion && session.status === 'paused'
    case 'resume':
      return session.version === nextVersion && session.status === 'active'
    case 'finish':
      return false
  }
}
