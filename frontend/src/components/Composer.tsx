import { ArrowUp, FileText, LoaderCircle, Paperclip, Settings2, Square, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { DocSummary, RunSettings } from '../types'

interface Props {
  running: boolean
  asking: string | undefined
  connected: boolean
  settings: RunSettings
  maxStepsLimit: number
  draft: string
  onDraft: (text: string) => void
  onSettings: (s: RunSettings) => void
  onSend: (text: string, docs: DocSummary[]) => void
  onReply: (text: string) => void
  onStop: () => void
  /** Centred on the welcome screen: the settings popover opens downwards. */
  hero?: boolean
}

export function Composer(props: Props) {
  const { running, asking, connected, settings, draft, onDraft } = props
  const [docs, setDocs] = useState<DocSummary[]>([])
  const [uploading, setUploading] = useState<string[]>([])
  const [uploadError, setUploadError] = useState('')
  const [showSettings, setShowSettings] = useState(false)
  const textarea = useRef<HTMLTextAreaElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const settingsRef = useRef<HTMLDivElement>(null)

  // The settings popover closes on an outside click or Escape, like any menu.
  useEffect(() => {
    if (!showSettings) return
    const onDown = (e: MouseEvent) => {
      if (!settingsRef.current?.contains(e.target as Node)) setShowSettings(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setShowSettings(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [showSettings])

  useEffect(() => {
    const el = textarea.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [draft])

  useEffect(() => {
    if (asking) textarea.current?.focus()
  }, [asking])

  const canSend = connected && draft.trim().length > 0 && (asking ? true : !running) && uploading.length === 0

  const submit = () => {
    if (!canSend) return
    if (asking) props.onReply(draft.trim())
    else {
      props.onSend(draft.trim(), docs)
      setDocs([])
    }
    setUploadError('')
    onDraft('')
  }

  const upload = async (files: FileList | null) => {
    if (!files) return
    setUploadError('')
    for (const file of Array.from(files)) {
      setUploading((u) => [...u, file.name])
      try {
        const doc = await api.uploadDocument(file)
        setDocs((d) => [...d, doc])
      } catch (e) {
        setUploadError(`${file.name}: ${(e as Error).message}`)
      } finally {
        setUploading((u) => u.filter((n) => n !== file.name))
      }
    }
  }

  return (
    <div className={`composer ${props.hero ? 'hero' : ''}`}>
      {(docs.length > 0 || uploading.length > 0) && (
        <div className="chips">
          {docs.map((d) => (
            <span key={d.id} className="chip" title={`${d.pages.length} page(s), ${d.characters} characters read`}>
              <FileText size={13} />
              <span>{d.name}</span>
              <button onClick={() => setDocs(docs.filter((x) => x.id !== d.id))} aria-label="Remove">
                <X size={12} />
              </button>
            </span>
          ))}
          {uploading.map((n) => (
            <span key={n} className="chip">
              <LoaderCircle size={13} className="spin" />
              <span>Reading {n}…</span>
            </span>
          ))}
        </div>
      )}
      {uploadError && <div className="error-text" style={{ marginBottom: 8 }}>{uploadError}</div>}
      <div className={`composer-box ${asking ? 'asking' : ''}`}>
        <textarea
          ref={textarea}
          rows={1}
          value={draft}
          placeholder={
            asking ? 'Answer the agent’s question…' : running ? 'The agent is working… (you can stop it)' : 'Ask Zahyy anything…'
          }
          onChange={(e) => onDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
        />
        <div className="composer-row">
          <input
            ref={fileInput}
            id="attach-input"
            type="file"
            hidden
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff"
            onChange={(e) => {
              upload(e.target.files)
              e.target.value = ''
            }}
          />
          <button className="btn ghost icon-btn" title="Attach PDF or image (OCR)" onClick={() => fileInput.current?.click()}>
            <Paperclip size={17} />
          </button>
          <div ref={settingsRef} style={{ position: 'relative' }}>
            <button
              className={`btn ghost icon-btn ${showSettings ? 'pressed' : ''}`}
              title="Agent settings"
              aria-expanded={showSettings}
              onClick={() => setShowSettings(!showSettings)}
            >
              <Settings2 size={17} />
            </button>
            {showSettings && (
              <div className="popover" role="dialog" aria-label="Agent settings">
                <div className="popover-head">
                  <b>Agent settings</b>
                  <button className="btn ghost icon-btn sm-icon" onClick={() => setShowSettings(false)} aria-label="Close settings" title="Close">
                    <X size={15} />
                  </button>
                </div>
                <label>
                  <div className="row">
                    <span>Max steps</span>
                    <span className="badge accent">{settings.maxSteps}</span>
                  </div>
                  <input
                    type="range"
                    min={3}
                    max={props.maxStepsLimit}
                    value={settings.maxSteps}
                    onChange={(e) => props.onSettings({ ...settings, maxSteps: Number(e.target.value) })}
                  />
                </label>
                <div className="row">
                  <label style={{ flex: 1 }}>Ask before submitting</label>
                  <button
                    className={`switch ${settings.requireApproval ? 'on' : ''}`}
                    onClick={() => props.onSettings({ ...settings, requireApproval: !settings.requireApproval })}
                    aria-label="Toggle approval"
                  />
                </div>
              </div>
            )}
          </div>
          <span className="spacer" />
          {running && !asking ? (
            <button className="btn danger send-btn" onClick={props.onStop} title="Stop the agent">
              <Square size={15} fill="currentColor" />
            </button>
          ) : (
            <button className="btn primary send-btn" onClick={submit} disabled={!canSend} title="Send">
              <ArrowUp size={18} />
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
