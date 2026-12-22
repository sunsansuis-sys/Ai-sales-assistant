import { useEffect, useRef, useState } from 'react'
import api from '../api'

export interface Location {
  box?: number[][]
  whole?: boolean
  start?: number
  end?: number
}

export interface MediaRef extends Location {
  asset_id: string
  modality: 'image' | 'voice'
  segment: number
  revision: number
}

export function position(s: Location, n: number) {
  if (s.whole) return '整段录音 · ' + s.end + ' 秒'
  return s.start == null ? '第 ' + n + ' 行' : '第 ' + n + ' 段 · ' + s.start + '–' + s.end + ' 秒'
}

export default function MediaOriginal({ id, image, location }: {
  id: string; image: boolean; location: Location
}) {
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState('')
  const [error, setError] = useState(false)
  const [size, setSize] = useState('')
  const audio = useRef<HTMLAudioElement>(null)
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    let object = ''
    setError(false)
    setUrl('')
    api.get<Blob>('/admin/media/' + id + '/original', {
      params: { play: true }, responseType: 'blob', signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) {
        object = URL.createObjectURL(data)
        setUrl(object)
      }
    }).catch(() => { if (!controller.signal.aborted) setError(true) })
    return () => { controller.abort(); if (object) URL.revokeObjectURL(object) }
  }, [id, open])
  function seek() {
    if (audio.current?.readyState) audio.current.currentTime = location.start ?? 0
  }
  useEffect(seek, [location.start])
  return <div>
    <button type="button" className="text-sky-300 underline" onClick={() => setOpen(!open)}>
      {open ? '收起原件' : '查看原件（含未脱敏信息）'}
    </button>
    {open && (error ? <p className="text-amber-300">原件暂不可用，请稍后重试</p> : !url ? <p>加载中…</p>
      : image ? <div className="relative mx-auto max-w-lg">
        <img src={url} alt="资料原图" className="w-full" onLoad={({ currentTarget: img }) =>
          setSize('0 0 ' + img.naturalWidth + ' ' + img.naturalHeight)} />
        {size && location.box && <svg className="absolute inset-0 w-full h-full pointer-events-none" viewBox={size}>
          <polygon points={location.box.map(p => p.join(',')).join(' ')} stroke="#ef4444" strokeWidth={2} fill="#facc1533"/>
        </svg>}
      </div> : <audio className="mt-2 w-full" controls src={url} ref={audio} onLoadedMetadata={seek}
        onError={() => setError(true)} />)}
  </div>
}
