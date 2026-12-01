import React, { useEffect, useRef, useState } from 'react'
import { loadMel } from './melModel'
import { melLines, type MelMood } from './melLines'

type Pose = 'idle' | 'pet' | 'play' | 'cheer'
const defaultYaw = -.13

function MelViewer({ pose, play, onPet, cushion, video }: { pose: Pose, play: number, onPet: () => void, cushion: boolean, video: MediaStream | null }) {
  const recording = useRef<HTMLVideoElement | null>(null)
  useEffect(() => {
    if (recording.current) recording.current.srcObject = video
  }, [video])
  const canvas = useRef<HTMLCanvasElement | null>(null)
  const yaw = useRef(defaultYaw)
  const action = useRef({ pose, started: 0 })
  const drag = useRef<{ x: number, yaw: number } | null>(null)
  const dragged = useRef(false)
  const [available, setAvailable] = useState(false)
  useEffect(() => {
    action.current = { pose, started: performance.now() }
  }, [pose, play])

  useEffect(() => {
    const element = canvas.current
    if (!element) return
    const controller = new AbortController()
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    let player: Awaited<ReturnType<typeof loadMel>> | undefined
    let visible = true
    let frame = 0
    let last = -100
    let drawn = ''
    function animate(now: number) {
      frame = 0
      if (!player || document.hidden || !visible) return
      if (now - last >= 40) {
        const { pose, started } = action.current
        const elapsed = now - started
        const progress = reduced.matches ? (elapsed < 850 ? .5 : 1) : Math.min(1, elapsed / 850)
        const phase = now % 5500
        const blink = reduced.matches || phase > 145 ? 1 : .09 + .91 * Math.abs(phase - 72.5) / 72.5
        const visualPose = progress >= 1 ? 'idle' : pose
        const visualProgress = visualPose === 'idle' ? 0 : progress
        const key = [yaw.current, visualPose, visualProgress, blink, element.clientWidth, element.clientHeight].join(':')
        if (drawn !== key) {
          player.draw({ yaw: yaw.current, pose: visualPose, progress: visualProgress, blink })
          drawn = key
        }
        last = now
      }
      frame = requestAnimationFrame(animate)
    }
    function wake() {
      if (player && !frame && visible && !document.hidden) frame = requestAnimationFrame(animate)
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      wake()
    })
    observer.observe(element.parentElement || element)
    document.addEventListener('visibilitychange', wake)
    const lost = () => {
      setAvailable(false)
      cancelAnimationFrame(frame)
      player?.destroy()
      player = undefined
    }
    element.addEventListener('webglcontextlost', lost)
    void loadMel(element, controller.signal).then(model => {
      if (controller.signal.aborted) { model.destroy(); return }
      player = model
      player.draw({ yaw: yaw.current, pose: 'idle', progress: 0, blink: 1 })
      setAvailable(true)
      wake()
    }).catch(() => {})
    return () => {
      controller.abort()
      cancelAnimationFrame(frame)
      observer.disconnect()
      document.removeEventListener('visibilitychange', wake)
      element.removeEventListener('webglcontextlost', lost)
      player?.destroy()
    }
  }, [])

  return <button className="mel-viewer" type="button" aria-label="Погладить Мела"
    onPointerDown={event => {
      dragged.current = false
      if (available) drag.current = { x: event.clientX, yaw: yaw.current }
    }}
    onPointerMove={event => {
      const start = drag.current
      if (!start) return
      const distance = event.clientX - start.x
      if (Math.abs(distance) > 7 && !dragged.current) {
        dragged.current = true
        event.currentTarget.setPointerCapture(event.pointerId)
      }
      if (dragged.current) yaw.current = start.yaw + distance * .021
    }}
    onPointerUp={() => { drag.current = null }}
    onPointerLeave={() => { if (!dragged.current) drag.current = null }}
    onPointerCancel={() => { drag.current = null }}
    onKeyDown={event => {
      if (!available || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return
      event.preventDefault()
      yaw.current += event.key === 'ArrowLeft' ? -.32 : .32
    }}
    onClick={event => {
      if (!dragged.current || event.detail === 0) onPet()
      dragged.current = false
    }}>
    {video ? <video className="mel-camera" ref={recording} autoPlay muted playsInline aria-hidden="true" /> :
      <span className="mel-window" aria-hidden="true"><i /></span>}
    {cushion && !video && <span className="mel-cushion" aria-hidden="true" />}
    <span className="mel-shadow" aria-hidden="true" />
    {!available && <img className="mel-fallback" src="/mel.svg" alt="" />}
    <canvas ref={canvas} className={available ? 'mel-canvas visible' : 'mel-canvas'} aria-hidden="true"
      data-model={available ? '3d' : 'fallback'} />
  </button>
}

export function Companion({ mood, compact, cushion }: { mood: MelMood, compact: boolean, cushion: boolean }) {
  const [reply, setReply] = useState<{ mood: MelMood, text: string } | null>(null)
  const [motion, setMotion] = useState<{ pose: Pose, number: number }>({ pose: 'idle', number: 0 })
  const [video, setVideo] = useState<MediaStream | null>(null)
  const [cameraError, setCameraError] = useState('')
  const [cameraPending, setCameraPending] = useState(false)
  const stream = useRef<MediaStream | null>(null)
  const generation = useRef(0)
  function stopCamera() {
    generation.current++
    stream.current?.getTracks().forEach(track => track.stop())
    stream.current = null
  }
  useEffect(() => {
    function suspend() {
      if (!document.hidden) return
      stopCamera()
      setVideo(null)
      setCameraPending(false)
    }
    document.addEventListener('visibilitychange', suspend)
    window.addEventListener('pagehide', stopCamera)
    return () => {
      document.removeEventListener('visibilitychange', suspend)
      window.removeEventListener('pagehide', stopCamera)
      stopCamera()
    }
  }, [])

  async function turnOnCamera() {
    const attempt = ++generation.current
    setCameraError('')
    setCameraPending(true)
    try {
      const feed = await navigator.mediaDevices.getUserMedia({video: {facingMode: {ideal: 'environment'}}, audio: false})
      if (attempt !== generation.current) {
        feed.getTracks().forEach(track => track.stop())
        return
      }
      stream.current = feed
      setVideo(feed)
    } catch {
      if (attempt === generation.current) setCameraError('Камера недоступна. Можно играть с обычным фоном.')
    } finally {
      if (attempt === generation.current) setCameraPending(false)
    }
  }

  const [rolls, setRolls] = useState<number | null>(null)
  const indexes = useRef<Partial<Record<MelMood | 'pet', number>>>({})
  const prompts = melLines[mood]
  const line = reply?.mood === mood ? reply.text : prompts[0]
  useEffect(() => {
    if (mood === 'done') setMotion(previous => ({ pose: 'cheer', number: previous.number + 1 }))
  }, [mood])

  function react(pose: Pose) {
    setMotion(previous => ({ pose, number: previous.number + 1 }))
  }

  function say(kind: MelMood | 'pet') {
    const collection = melLines[kind]
    const index = ((indexes.current[kind] ?? (kind === 'pet' ? -1 : 0)) + 1) % collection.length
    indexes.current[kind] = index
    setReply({ mood, text: collection[index] })
  }

  function roll() {
    if (rolls === null || rolls >= 3) return
    setRolls(rolls + 1)
    react(rolls === 2 ? 'cheer' : 'play')
  }

  const gameLine = rolls === 0 ? 'Покати клубок ко мне.' :
    rolls === 1 ? 'Поймал! Еще разок?' : rolls === 2 ? 'Теперь одной лапой.' : 'Три броска! Устроим клубку передышку?'
  return <section className={'companion' + (compact ? ' compact' : '')} aria-label="Мел">
    <MelViewer pose={motion.pose} play={motion.number} cushion={cushion} video={video} onPet={() => { say('pet'); react('pet') }} />
    <div className="mel-content">
      <p className="mel-name">Мел</p>
      <p className="mel-line" aria-live="polite">{rolls === null ? line : gameLine}</p>
      {rolls === null ? <div className="mel-actions">
        <button className="secondary" onClick={() => { say(mood); react('pet') }}>Поговорить</button>
        <button className="secondary" onClick={() => setRolls(0)}>Поиграть</button>
      </div> : <div className="mel-game">
        {cameraError && <p role="status">{cameraError}</p>}
        {navigator.mediaDevices && <button className="text-button" disabled={cameraPending} onClick={() => {
          if (video) { stopCamera(); setVideo(null) } else void turnOnCamera()
        }}>{video ? 'Выключить камеру' : 'Включить видеофон'}</button>}
        <div className={'mel-game-lane rolls-' + rolls} aria-hidden="true"><span>✦</span></div>
        <div className="mel-actions">
          <button className="secondary" disabled={rolls === 3} onClick={roll}>Покатить клубок</button>
          <button className="secondary" onClick={() => { stopCamera(); setVideo(null); setCameraError(''); setCameraPending(false); setRolls(null) }}>Закончить</button>
        </div>
      </div>}
    </div>
  </section>
}
