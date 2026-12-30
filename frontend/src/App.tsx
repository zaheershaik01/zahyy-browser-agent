import { KeyRound, Menu, MessageSquare, Monitor, SquarePen, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, getAccessKey, setAccessKey } from './api'
import { AgentView } from './components/AgentView'
import { useAgent } from './hooks/useAgent'
import type { Conversation, Health } from './types'

function AccessGate({ onUnlock }: { onUnlock: (key: string) => void }) {
  const [key, setKey] = useState('')
  const [error, setError] = useState('')
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setAccessKey(key)
    try {
      await api.checkKey()
      onUnlock(key)
    } catch {
      setError('That access key is not valid.')
    }
  }
  return (
    <div className="gate">
      <div className="card">
        <div className="gate-icon">
          <KeyRound size={24} />
        </div>
        <h2 style={{ margin: 0 }}>Zahyy is protected</h2>
        <form onSubmit={submit}>
          <input className="input" type="password" placeholder="Access key" value={key} onChange={(e) => setKey(e.target.value)} autoFocus />
          {error && <span className="error-text">{error}</span>}
          <button className="btn primary" disabled={!key}>
            Unlock
          </button>
        </form>
      </div>
    </div>
  )
}

/** Groups chats the way people think about them: Today, Yesterday, Earlier. */
function groupChats(chats: Conversation[]): [string, Conversation[]][] {
  const startOfToday = new Date().setHours(0, 0, 0, 0)
  const groups: Record<string, Conversation[]> = { Today: [], Yesterday: [], Earlier: [] }
  for (const chat of chats) {
    const key = chat.updatedAt >= startOfToday ? 'Today' : chat.updatedAt >= startOfToday - 86400000 ? 'Yesterday' : 'Earlier'
    groups[key].push(chat)
  }
  return Object.entries(groups).filter(([, list]) => list.length > 0)
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [backendError, setBackendError] = useState('')
  const [accessKey, setKey] = useState(getAccessKey())
  const [locked, setLocked] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [showLive, setShowLive] = useState(false)
  const agent = useAgent(accessKey)

  useEffect(() => {
    const load = () =>
      api
        .health()
        .then((h) => {
          setHealth(h)
          setBackendError('')
        })
        .catch((e: Error) => {
          setHealth(null)
          setBackendError(e.message)
        })
    load()
    const timer = window.setInterval(load, 5000)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!health?.auth_required) return
    api.checkKey().then(
      () => setLocked(false),
      () => setLocked(true),
    )
  }, [health?.auth_required, accessKey])

  if (locked || agent.connection === 'unauthorized') {
    return (
      <AccessGate
        onUnlock={(key) => {
          setKey(key)
          setLocked(false)
        }}
      />
    )
  }

  const pick = (action: () => void) => {
    action()
    setMenuOpen(false)
  }

  return (
    <div className="app">
      <div className="mobile-bar">
        <button className="btn ghost icon-btn" onClick={() => setMenuOpen(true)} aria-label="Menu">
          <Menu size={18} />
        </button>
        <img className="head-logo" src="/logo.png" alt="" />
        <b>Zahyy</b>
        <span className="spacer" />
        <button className={`btn ghost sm mobile-live ${showLive ? 'pressed' : ''}`} onClick={() => setShowLive(!showLive)} title="Live browser">
          <Monitor size={15} /> Live
        </button>
        <button className="btn ghost icon-btn" onClick={() => {
          agent.newChat()
          setShowLive(false)
        }} aria-label="New chat" title="New chat">
          <SquarePen size={18} />
        </button>
      </div>
      {menuOpen && <div className="backdrop" onClick={() => setMenuOpen(false)} />}
      <aside className={`sidebar ${menuOpen ? 'open' : ''}`}>
        <div className="brand">
          <img className="brand-logo" src="/logo.png" alt="Zahyy logo" />
          <div className="brand-name">Zahyy</div>
        </div>
        <button className="btn new-chat" onClick={() => pick(agent.newChat)}>
          <SquarePen size={16} /> New chat
        </button>
        <div className="history">
          {groupChats(agent.chats).map(([label, list]) => (
            <div key={label}>
              <div className="nav-label">{label}</div>
              {list.map((chat) => (
                <div key={chat.id} className={`history-item ${chat.id === agent.chatId ? 'active' : ''}`}>
                  <button className="history-open" onClick={() => pick(() => agent.openChat(chat.id))} title={chat.title}>
                    <MessageSquare size={14} />
                    <span>{chat.title}</span>
                    {chat.id === agent.chatId && agent.running && <span className="dot warn" />}
                  </button>
                  <button className="history-delete" onClick={() => agent.deleteChat(chat.id)} aria-label="Delete chat" title="Delete chat">
                    <Trash2 size={13} />
                  </button>
                </div>
              ))}
            </div>
          ))}
        </div>
      </aside>
      <main className="main" onClick={() => menuOpen && setMenuOpen(false)}>
        {backendError && (
          <div className="backend-banner" role="alert">
            <b>Can’t reach the Zahyy server.</b> Reconnecting…
          </div>
        )}
        <AgentView agent={agent} health={health} showLive={showLive} onShowLive={setShowLive} />
      </main>
    </div>
  )
}
