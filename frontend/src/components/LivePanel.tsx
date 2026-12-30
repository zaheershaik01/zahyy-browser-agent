import { ArrowLeft, Braces, Database, Download, Globe, Lock, Monitor } from 'lucide-react'
import { useState } from 'react'
import type { Extraction, Screenshot } from '../types'
import { download, hostOf, toCsv } from '../utils'
import { DataTable } from './DataTable'

interface Props {
  screenshot: Screenshot | null
  history: Screenshot[]
  extractions: Extraction[]
  running: boolean
  onPick: (shot: Screenshot) => void
  onBack: () => void
}

export function LivePanel({ screenshot, history, extractions, running, onPick, onBack }: Props) {
  const [tab, setTab] = useState<'browser' | 'data'>('browser')
  const pages = new Set(history.map((h) => h.url)).size

  return (
    <section className="live">
      <div className="tabs">
        <button className="tab mobile-live" onClick={onBack}>
          <ArrowLeft size={15} /> Chat
        </button>
        <button className={`tab ${tab === 'browser' ? 'active' : ''}`} onClick={() => setTab('browser')}>
          <Monitor size={15} /> Live browser
        </button>
        <button className={`tab ${tab === 'data' ? 'active' : ''}`} onClick={() => setTab('data')}>
          <Database size={15} /> Extracted data {extractions.length > 0 && <span className="badge accent">{extractions.length}</span>}
        </button>
      </div>
      <div className="live-body">
        {tab === 'browser' ? (
          <>
            <div className="browser-frame">
              <div className="browser-bar">
                <div className="traffic">
                  <i /> <i /> <i />
                </div>
                <div className="url">
                  {screenshot ? <Lock size={12} /> : <Globe size={12} />}
                  <span>{screenshot?.url ?? 'about:blank'}</span>
                </div>
              </div>
              <div className="screen">
                {screenshot ? (
                  <>
                    {/* A blurred copy fills the frame around the screenshot, like a video letterbox. */}
                    <img className="screen-bg" src={`data:image/jpeg;base64,${screenshot.image}`} alt="" aria-hidden="true" />
                    <img src={`data:image/jpeg;base64,${screenshot.image}`} alt={screenshot.title || 'Browser screenshot'} />
                  </>
                ) : (
                  <div className="screen-empty">
                    <Monitor size={34} />
                    <b>No page open yet</b>
                  </div>
                )}
                {running && screenshot && (
                  <span className="live-badge">
                    <i /> LIVE · step {screenshot.step}
                  </span>
                )}
              </div>
            </div>
            {history.length > 1 && (
              <div className="filmstrip">
                {history.map((shot, i) => (
                  <button
                    key={i}
                    className={shot === screenshot ? 'active' : ''}
                    onClick={() => onPick(shot)}
                    title={shot.url}
                  >
                    <img src={`data:image/jpeg;base64,${shot.image}`} alt="" />
                    <span>#{shot.step}</span>
                  </button>
                ))}
              </div>
            )}
            <div className="stats">
              <div className="stat">
                <small>Current site</small>
                <b>{screenshot ? hostOf(screenshot.url) : '—'}</b>
              </div>
              <div className="stat">
                <small>Pages visited</small>
                <b>{pages}</b>
              </div>
            </div>
          </>
        ) : extractions.length === 0 ? (
          <div className="empty-panel">
            <Database size={36} />
            <b>No data extracted yet</b>
          </div>
        ) : (
          [...extractions].reverse().map((ex, i) => (
            <div key={i} className="data-block">
              <div className="data-head">
                <h3>{ex.instruction}</h3>
                <span className="badge">{ex.items.length} rows</span>
                <span className="badge">{hostOf(ex.url)}</span>
                <span className="spacer" />
                <button className="btn sm" onClick={() => download('zahyy-data.csv', toCsv(ex.items), 'text/csv')}>
                  <Download size={13} /> CSV
                </button>
                <button
                  className="btn sm"
                  onClick={() => download('zahyy-data.json', JSON.stringify(ex.items, null, 2), 'application/json')}
                >
                  <Braces size={13} /> JSON
                </button>
              </div>
              {ex.summary && <p className="muted" style={{ margin: '0 0 8px', fontSize: 13 }}>{ex.summary}</p>}
              <DataTable rows={ex.items} />
            </div>
          ))
        )}
      </div>
    </section>
  )
}
