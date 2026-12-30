import { Database, FileText, Monitor, RotateCcw, Scale, Search } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { LucideIcon } from 'lucide-react'
import type { useAgent } from '../hooks/useAgent'
import type { Health, RunSettings } from '../types'
import { ChatMessage } from './ChatMessage'
import { Composer } from './Composer'
import { LivePanel } from './LivePanel'

type Agent = ReturnType<typeof useAgent>

/** Picking a feature fills the message box with a ready-to-run demo prompt. */
const FEATURES: { icon: LucideIcon; title: string; prompt: string; attach?: boolean }[] = [
  {
    icon: Search,
    title: 'Live web research',
    prompt: 'What are the most important AI announcements from the last 7 days? Give a short summary with sources.',
  },
  {
    icon: Database,
    title: 'Web scraping',
    prompt: 'Go to https://news.ycombinator.com and extract the top 15 stories with title, points, author and link.',
  },
  {
    icon: FileText,
    title: 'Upload Document',
    prompt: 'List every important field in the attached document (names, dates, IDs, amounts) as a table.',
    attach: true,
  },
  {
    icon: Scale,
    title: 'Compare products',
    prompt:
      'Compare the latest Apple iPhone and Google Pixel flagship phones: current prices in India (₹) and key specs from reliable sources. Present a table.',
  },
]

/** Follows the clock: morning 5–12, afternoon 12–17, evening 17–22, otherwise a plain hello. */
function greeting(hour: number): string {
  return hour >= 5 && hour < 12 ? 'Good morning' : hour >= 12 && hour < 17 ? 'Good afternoon' : hour >= 17 && hour < 22 ? 'Good evening' : 'Hello'
}

/** The current hour, refreshed every minute so the greeting changes while the page stays open. */
function useHour(): number {
  const [hour, setHour] = useState(() => new Date().getHours())
  useEffect(() => {
    const timer = window.setInterval(() => setHour(new Date().getHours()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  return hour
}

interface Props {
  agent: Agent
  health: Health | null
  /** Small screens show either the chat or the live browser; the top bar switches between them. */
  showLive: boolean
  onShowLive: (show: boolean) => void
}

export function AgentView({ agent, health, showLive, onShowLive }: Props) {
  const [settings, setSettings] = useState<RunSettings>({ maxSteps: 25, requireApproval: true })
  const [draft, setDraft] = useState('')
  const hour = useHour()
  const scroller = useRef<HTMLDivElement>(null)
  const last = agent.items[agent.items.length - 1]
  const asking = last?.role === 'assistant' && last.status === 'running' ? last.question : undefined
  const limit = health?.max_steps ?? 30
  const welcome = agent.items.length === 0

  const composer = (
    <Composer
      hero={welcome}
      running={agent.running}
      asking={asking}
      connected={agent.connection === 'open'}
      settings={settings}
      maxStepsLimit={limit}
      draft={draft}
      onDraft={setDraft}
      onSettings={setSettings}
      onSend={(text, docs) => agent.sendTask(text, settings, docs)}
      onReply={agent.reply}
      onStop={agent.stop}
    />
  )

  useEffect(() => {
    if (agent.items.length) scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' })
  }, [agent.items])

  return (
    <div className={`workspace ${showLive ? 'show-live' : ''}`}>
      <section className="chat">
        <div className="chat-head">
          <img className="head-logo" src="/logo.png" alt="" />
          <h2>Autonomous Browser Agent</h2>
          <span className="spacer" />
          <button className="btn ghost sm mobile-live" onClick={() => onShowLive(true)} title="Show live browser">
            <Monitor size={14} /> Live
          </button>
          {agent.items.length > 0 && (
            <button className="btn ghost sm" onClick={agent.newChat} title="Start a new chat">
              <RotateCcw size={14} /> New chat
            </button>
          )}
        </div>
        <div className={`messages ${welcome ? 'welcome' : ''}`} ref={scroller}>
          {agent.items.length === 0 ? (
            <div className="empty">
              <h1 className="hero-greeting">
                {greeting(hour)}, <span className="nowrap gradient-text">Curious Mind!</span>
              </h1>
              <p className="hero-ask">What can I do for you today?</p>
              {composer}
              <div className="examples">
                {FEATURES.map((f) => {
                  const Icon = f.icon
                  return (
                    <button
                      key={f.title}
                      className="example"
                      onClick={() => {
                        setDraft(f.prompt)
                        if (f.attach) document.querySelector<HTMLInputElement>('#attach-input')?.click()
                        else document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()
                      }}
                    >
                      <Icon size={15} />
                      {f.title}
                    </button>
                  )
                })}
              </div>
            </div>
          ) : (
            agent.items.map((item) => <ChatMessage key={item.id} item={item} onApprove={agent.approve} />)
          )}
        </div>
        {!welcome && composer}
      </section>
      <LivePanel
        screenshot={agent.screenshot}
        history={agent.history}
        extractions={agent.extractions}
        running={agent.running}
        onPick={agent.setScreenshot}
        onBack={() => onShowLive(false)}
      />
    </div>
  )
}
