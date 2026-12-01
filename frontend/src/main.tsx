import { Rewards } from './features/Rewards'
import React, { useEffect, useState, type FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiError, isIosApp, serverOrigin, type Profile, type Zone } from './api'
import { PushSettings } from './features/PushSettings'
import { CleaningToday, ZoneCatalog } from './features/Cleaning'
import { Week } from './features/Competition'
import { readDeviceProfile, readDraft, removeDraft, saveDeviceProfile } from './cleaningStorage'
import './style.css'

const zoneIcons: Record<string, string> = { kitchen: '🍽', hallway: '🚪', bathroom: '🪞', room: '🛋', pantry: '🧺' }
const pages = [{ url: '/today', name: 'Сегодня' }, { url: '/home', name: 'Дом' },
  { url: '/week', name: 'Неделя' }, { url: '/rewards', name: 'Награды' }, { url: '/settings', name: 'Настройки' }]
const path = location.pathname === '/' ? '/today' : location.pathname

function WindowScene() {
  return <div className="scene" aria-hidden="true">
    <div className="window"><div className="sun" /></div>
    <div className="plant"><i /><i /><i /><b /></div>
    <img src="/mel.svg" alt="" />
    <div className="sill" />
  </div>
}

function Login({ onLogin }: { onLogin: (user: Profile) => void }) {
  const [joining, setJoining] = useState(location.hash.startsWith('#join='))
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const body = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setMessage('')
    try {
      const user = await api<Profile>(joining ? '/join' : '/login', { method: 'POST', body })
      if (location.hash.startsWith('#join=')) history.replaceState(null, '', location.pathname)
      onLogin(user)
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : 'Не удалось подключиться к дому. Попробуй еще раз.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="card login" aria-labelledby="login-title">
    <h2 id="login-title">{joining ? 'Войти по приглашению' : 'Войти в дом'}</h2>
    <form key={String(joining)} onSubmit={submit}>
      {joining && <>
        <label>Код приглашения<input name="code" required maxLength={32} spellCheck={false}
          autoCapitalize="none" defaultValue={location.hash.startsWith('#join=') ? location.hash.slice(6, 38) : ''} /></label>
        <label>Твое имя<input name="display_name" required maxLength={48} autoComplete="nickname" /></label>
      </>}
      <label>Логин<input name="login" autoComplete="username" autoCapitalize="none" spellCheck={false}
        minLength={3} maxLength={64} required /></label>
      <label>Пароль<input name="password" type="password" autoComplete={joining ? 'new-password' : 'current-password'}
        minLength={10} maxLength={128} required /></label>
      {joining && <p className="hint">Пароль должен содержать не менее 10 символов.</p>}
      {message && <p role="alert">{message}</p>}
      <button disabled={busy} type="submit">{joining ? 'Присоединиться' : 'Войти'}</button>
    </form>
    <button className="text-button" type="button" disabled={busy} onClick={() => { setJoining(!joining); setMessage('') }}>
      {joining ? 'У меня уже есть профиль' : 'У меня есть приглашение'}
    </button>
  </section>
}

function App() {
  const [user, setUser] = useState<Profile | null>(null)
  const [loading, setLoading] = useState(true)
  const [message, setMessage] = useState('')
  const [invite, setInvite] = useState('')
  const [zones, setZones] = useState<Zone[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [registration, setRegistration] = useState<ServiceWorkerRegistration | null>(null)

  function acceptProfile(profile: Profile) {
    setUser(profile)
    void saveDeviceProfile(profile).catch(() => {})
  }

  async function loadProfile() {
    setLoading(true)
    setMessage('')
    try {
      acceptProfile(await api<Profile>('/me'))
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        setUser(null)
        await saveDeviceProfile().catch(() => {})
      } else {
        const cached = await readDeviceProfile().catch(() => undefined)
        if (cached) setUser(cached)
        else setMessage('Дом сейчас недоступен. Проверь подключение и попробуй снова.')
      }
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void loadProfile() }, [])
  useEffect(() => {
    if (!user || user.csrf_token) return
    let mounted = true
    const reconnect = () => {
      if (!navigator.onLine || document.hidden) return
      void api<Profile>('/me').then(profile => {
        if (mounted) acceptProfile(profile)
      }).catch(error => {
        if (mounted && error instanceof ApiError && error.status === 401) {
          setUser(null)
          void saveDeviceProfile().catch(() => {})
        }
      })
    }
    const timer = window.setInterval(reconnect, 5000)
    window.addEventListener('online', reconnect)
    document.addEventListener('visibilitychange', reconnect)
    return () => {
      mounted = false
      window.clearInterval(timer)
      window.removeEventListener('online', reconnect)
      document.removeEventListener('visibilitychange', reconnect)
    }
  }, [user?.id, user?.csrf_token])
  useEffect(() => {
    if (isIosApp || !('serviceWorker' in navigator)) return
    navigator.serviceWorker.register('/sw.js')
      .then(() => navigator.serviceWorker.ready)
      .then(setRegistration)
      .catch(() => {})
  }, [])
  useEffect(() => {
    if (!user || path !== '/home') return
    api<Zone[]>('/zones').then(setZones).catch(() => setMessage('Не удалось загрузить зоны дома.'))
  }, [user?.id])

  async function createInvite() {
    if (!user) return
    setBusy(true)
    setMessage('')
    try {
      const result = await api<{ code: string }>('/invites', { method: 'POST', csrf: user.csrf_token })
      setInvite(serverOrigin + '/today#join=' + result.code)
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : 'Не удалось создать приглашение.')
    } finally {
      setBusy(false)
    }
  }

  async function logout() {
    if (!user) return
    setBusy(true)
    setMessage('')
    try {
      const draft = await readDraft(user.id).catch(() => null)
      if (draft?.queue.length && !window.confirm(
        'Не отправлено действий: ' + draft.queue.length + '. Выйти и удалить их с устройства?',
      )) return
      await api('/logout', { method: 'POST', csrf: user.csrf_token })
      await Promise.allSettled([removeDraft(user.id), saveDeviceProfile()])
      setUser(null)
      setInvite('')
      setZones(null)
    } catch {
      setMessage('Не удалось выйти из дома. Попробуй еще раз.')
    } finally {
      setBusy(false)
    }
  }

  if (loading) return <main aria-busy="true"><p role="status">Открываем дом…</p></main>
  if (!user) return <main className="entry">
    <h1>Мел и солнечный дом</h1>
    <WindowScene />
    {message ? <section className="card"><p role="alert">{message}</p><button onClick={loadProfile}>Повторить</button></section>
      : <Login onLogin={acceptProfile} />}
  </main>

  return <>
    <main>
      <header className="page-header">
        <p>{user.home_name}</p>
        <h1>{pages.find(page => page.url === path)?.name || 'Сегодня'}</h1>
      </header>
      {path === '/today' && <CleaningToday key={user.id} user={user} />}
      {path === '/rewards' && <Rewards key={user.id} user={user} />}
      {path === '/week' && <Week key={user.id} user={user} />}
      {path === '/home' && <section aria-labelledby="zones-title">
        <h2 id="zones-title">Зоны дома</h2>
        {!zones && !message && <p role="status">Загружаем зоны…</p>}
        {zones && <ZoneCatalog zones={zones} icons={zoneIcons} user={user} />}
      </section>}
      {path === '/settings' && <>
        <section className="card">
          <h2>Участники дома</h2>
          <p>{user.display_name}{user.partner_name ? ' и ' + user.partner_name : ' · Второе место свободно'}</p>
          {user.slot === 1 && !user.partner_name && <>
            <button disabled={busy || !user.csrf_token} onClick={createInvite}>{invite ? 'Создать новую ссылку' : 'Создать приглашение'}</button>
            {invite && <>
              <p>Ссылка действует 24 часа. Передай ее второму участнику.</p>
              <input aria-label="Ссылка приглашения" readOnly value={invite} onFocus={event => event.target.select()} />
            </>}
          </>}
        </section>
        {!isIosApp && <PushSettings key={user.id} user={user} registration={registration} />}
        <button className="secondary" disabled={busy || !user.csrf_token} onClick={logout}>Выйти из профиля</button>
        <p className="hint">Версия 0.6.0</p>
      </>}
      {message && <p className="error" role="alert">{message}</p>}
    </main>
    <nav aria-label="Разделы приложения">{pages.map(page =>
      <a key={page.url} href={page.url} aria-current={path === page.url ? 'page' : undefined}>{page.name}</a>
    )}</nav>
  </>
}

createRoot(document.getElementById('root')!).render(<App />)

