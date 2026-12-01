import assert from 'node:assert/strict'
import test from 'node:test'
import { isAlreadyApplied, projectDraft } from '../frontend/src/cleaningStorage.ts'

const task = { id: 'task-1', member_id: 'first', status: 'active', version: 2, checked: [], steps: ['Шаг'] }
const plan = {
  balance: 0,
  tasks: [task],
  session: { id: 'session-1', status: 'active', version: 1, elapsed: 0, running_since: 100, task },
}

function command(action, version, at, checked) {
  const resource = checked || action === 'complete' ? 'tasks/task-1' : 'sessions/session-1'
  return { sessionId: 'session-1', action, endpoint: `/${resource}/${action}`,
    body: { expected_version: version, occurred_at: at, checked } }
}

test('offline steps, pause and completion are projected without awarding points', () => {
  const queue = [command('steps', 2, 104, [0]), command('pause', 1, 110), command('resume', 2, 125)]
  const projected = projectDraft({ plan, queue })
  assert.equal(projected.session.version, 3)
  assert.equal(projected.session.running_since, 125)
  assert.equal(projected.session.elapsed, 10)
  assert.deepEqual(projected.session.task.checked, [0])

  queue.push(command('complete', 3, 140))
  const completed = projectDraft({ plan, queue })
  assert.equal(completed.session.elapsed, 25)
  assert.equal(completed.session.version, 4)
  assert.equal(completed.tasks[0].status, 'completed')
  assert.equal(completed.session.task, null)
  assert.equal(completed.balance, 0)
  assert.deepEqual(plan.tasks[0].checked, [])

  queue.push(command('finish', 4, 145))
  assert.equal(projectDraft({ plan, queue }).session, null)
  assert.equal(projectDraft({ plan, queue, conflict: 'outdated' }), plan)
})

test('a newer or different checklist is never accepted as the queued update', () => {
  const update = command('steps', 2, 104, [0])
  const matched = projectDraft({ plan, queue: [update] })
  assert.equal(isAlreadyApplied(update, matched, 'first'), true)
  assert.equal(isAlreadyApplied(update, plan, 'first'), false)
  assert.equal(isAlreadyApplied(update, { ...matched, session: { ...matched.session, task: null } }, 'first'), false)
})
