import React, { useEffect, useState } from 'react'
import { apiRequest, type Profile } from '../api'

export function TaskPhotos({ id, user, editable, active = false }: {
  id: string, user: Profile, editable: boolean, active?: boolean,
}) {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const [images, setImages] = useState<Record<string, string>>({})
  const [split, setSplit] = useState(50)
  function path(moment: string) { return '/photos/' + encodeURIComponent(id) + '/' + moment }
  useEffect(() => {
    const stop = new AbortController()
    const urls: string[] = []
    void Promise.all(['before','after'].map(async moment => {
      const response = await apiRequest(path(moment), { signal: stop.signal })
      if (!response.ok) return null
      const blob = await response.blob()
      if (stop.signal.aborted) return null
      const url = URL.createObjectURL(blob)
      urls.push(url)
      return [moment, url]
    })).then(entries => {
      if (!stop.signal.aborted) setImages(Object.fromEntries(entries.filter(Boolean) as string[][]))
    }).catch(() => {})
    return () => { stop.abort(); urls.forEach(url => URL.revokeObjectURL(url)) }
  }, [id, reload])

  async function change(moment:string, file?: File) {
    if (file && file.size > 8 * 1024 * 1024) { setMessage('Максимальный размер снимка 8 МБ.'); return }
    setBusy(true)
    setMessage('')
    try {
      const response = await apiRequest(path(moment), { method: file ? 'PUT' : 'DELETE', body: file,
        headers: { 'X-CSRF-Token': user.csrf_token } })
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}))
        setMessage(detail.message || 'Не удалось сохранить изменение.')
      } else setReload(value => value + 1)
    } catch { setMessage('Для снимков нужно подключение.') }
    finally { setBusy(false) }
  }
  return <div className="task-photos">
    {message && <p role="alert">{message}</p>}
    {images.before && images.after && <div>
      <div className="photo-comparison">
        <img src={images.before} alt="До уборки"/>
        <img src={images.after} alt="После уборки" style={{ clipPath: 'inset(0 0 0 ' + split + '%)' }}/>
      </div>
      <label>Сравнение до и после<input type="range" min={0} max={100} value={split} onChange={event => setSplit(Number(event.target.value))}/></label>
      <div className="mel-actions">
        <button className="secondary" onClick={() => setSplit(100)}>Показать до</button>
        <button className="secondary" onClick={() => setSplit(0)}>Показать после</button>
      </div>
    </div>}
    {['before','after'].map(moment => {
      const label = moment === 'before' ? 'До' : 'После'
      return <div key={moment}>
        {!(images.before && images.after) && images[moment] && <img src={images[moment]} alt={label + ' уборки'}/>}
        {editable && (active || moment === 'after') && <label>Фото "{label}"
          <input type="file" accept="image/*,.heic,.heif" capture="environment" disabled={busy || !user.csrf_token}
            onChange={event => {
              const file = event.target.files?.[0]
              event.target.value = ''
              if (file) void change(moment,file)
            }}/></label>}
        {editable && images[moment] && <button className="text-button" disabled={busy} onClick={() => {
          if (window.confirm('Удалить фото "' + label + '"?')) void change(moment)
        }}>Удалить фото "{label}"</button>}
      </div>
    })}
  </div>
}
