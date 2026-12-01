import React, { useEffect, useState } from 'react'
import { api, ApiError, type Profile } from '../api'

export function PushSettings({ user, registration }: { user: Profile, registration: ServiceWorkerRegistration | null }) {
  const [key, setKey] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [device, setDevice] = useState<string | null>(null)
  const [isSubscribed, setIsSubscribed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const supported = 'Notification' in window && 'PushManager' in window && 'serviceWorker' in navigator

  useEffect(() => {
    api<{ public_key: string | null }>('/push/config').then(config => {
      setKey(config.public_key)
      setLoaded(true)
    }).catch(() => setMessage('Не удалось проверить настройки сервера.'))
  }, [user.id])

  useEffect(() => {
    registration?.pushManager?.getSubscription().then(subscription => {
      setIsSubscribed(Boolean(subscription))
    }).catch(() => setMessage('Не удалось проверить подписку устройства.'))
  }, [registration])

  async function connect() {
    if (!registration || !key) return
    setBusy(true)
    setMessage('')
    try {
      const permission = await Notification.requestPermission()
      if (permission !== 'granted') {
        setMessage('Разрешение не выдано. Его можно изменить в настройках устройства.')
        return
      }
      const encoded = key.replace(/-/g, '+').replace(/_/g, '/')
      const applicationServerKey = Uint8Array.from(atob(encoded.padEnd(Math.ceil(encoded.length / 4) * 4, '=')),
        char => char.charCodeAt(0))
      let subscription = await registration.pushManager.getSubscription()
      if (subscription) {
        const oldKey = new Uint8Array(subscription.options.applicationServerKey || new ArrayBuffer(0))
        if (oldKey.length && (oldKey.length !== applicationServerKey.length ||
            oldKey.some((value, index) => value !== applicationServerKey[index]))) {
          await subscription.unsubscribe()
          subscription = null
          setIsSubscribed(false)
        }
      }
      subscription ??= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey })
      setIsSubscribed(true)
      const data = await register(subscription)
      setDevice(data.device_id)
      setMessage('Уведомления подключены.')
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : 'Устройство не смогло подключить уведомления.')
    } finally {
      setBusy(false)
    }
  }

  function register(subscription: PushSubscription) {
    return api<{ device_id: string }>('/push/subscriptions', {
      method: 'POST', body: subscription.toJSON(), csrf: user.csrf_token,
    })
  }

  async function test() {
    setBusy(true)
    setMessage('')
    try {
      const subscription = await registration?.pushManager.getSubscription()
      if (!subscription) {
        setIsSubscribed(false)
        setDevice(null)
        setMessage('Сначала подключи уведомления.')
        return
      }
      const id = device || (await register(subscription)).device_id
      setDevice(id)
      await api('/push/subscriptions/' + id + '/test', { method: 'POST', csrf: user.csrf_token })
      setMessage('Сервис уведомлений принял тест. Проверь уведомления на устройстве.')
    } catch (error) {
      if (error instanceof ApiError && error.code === 'device_expired') {
        try {
          const expired = await registration?.pushManager.getSubscription()
          await expired?.unsubscribe()
          setIsSubscribed(false)
          setDevice(null)
        } catch {
          setMessage('Истекшую подписку не удалось сбросить. Обнови страницу.')
          return
        }
      }
      setMessage(error instanceof ApiError ? error.message : 'Не удалось отправить тест.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="card" aria-labelledby="push-heading">
    <h2 id="push-heading">Уведомления на этом устройстве</h2>
    {!supported && <p>На iPhone открой сайт в Safari и добавь его на экран "Домой".</p>}
    {supported && loaded && !key && <p>Для отправки уведомлений нужно настроить сервер.</p>}
    {supported && key && <>
      <button type="button" disabled={busy || !registration} onClick={connect}>
        {isSubscribed ? 'Обновить подписку' : 'Подключить уведомления'}
      </button>
      {isSubscribed && <button className="secondary" type="button" disabled={busy} onClick={test}>Отправить тест</button>}
    </>}
    <p role="status">{message}</p>
  </section>
}

