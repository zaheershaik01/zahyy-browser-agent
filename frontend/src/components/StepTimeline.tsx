import {
  ArrowLeft, Brain, Calculator, Check, ChevronDown, ChevronRight, Database, FileText, Globe, Keyboard,
  ListChecks, LoaderCircle, MessageSquare, MousePointerClick, ScrollText, Search, SquareCheck, X,
} from 'lucide-react'
import { useState } from 'react'
import type { LucideIcon } from 'lucide-react'
import type { Step } from '../types'
import { hostOf } from '../utils'

const ACTION_META: Record<string, { icon: LucideIcon; label: string }> = {
  web_search: { icon: Search, label: 'Searched the web' },
  navigate: { icon: Globe, label: 'Opened page' },
  click: { icon: MousePointerClick, label: 'Clicked' },
  type: { icon: Keyboard, label: 'Typed' },
  select: { icon: ListChecks, label: 'Selected option' },
  check: { icon: SquareCheck, label: 'Toggled checkbox' },
  fill_form: { icon: ListChecks, label: 'Filled form' },
  solve_captcha: { icon: Calculator, label: 'Solved CAPTCHA' },
  scroll: { icon: ScrollText, label: 'Scrolled' },
  press_key: { icon: Keyboard, label: 'Pressed key' },
  go_back: { icon: ArrowLeft, label: 'Went back' },
  extract: { icon: Database, label: 'Extracted data' },
  read_document: { icon: FileText, label: 'Read document' },
  ask_user: { icon: MessageSquare, label: 'Asked you' },
}

function summarize(step: Step): string {
  const args = step.action?.args ?? {}
  switch (step.action?.name) {
    case 'web_search':
      return `“${args.query}”`
    case 'navigate':
      return hostOf(String(args.url ?? ''))
    case 'type':
      return `“${String(args.text ?? '').slice(0, 40)}” → [${args.id}]`
    case 'select':
      return `“${args.option}” in [${args.id}]`
    case 'fill_form':
      return `${Array.isArray(args.fields) ? args.fields.length : 0} fields`
    case 'click':
    case 'check':
      return `[${args.id}]`
    case 'extract':
      return String(args.instruction ?? '').slice(0, 60)
    case 'press_key':
      return String(args.key ?? '')
    case 'scroll':
      return String(args.direction ?? 'down')
    default:
      return ''
  }
}

function StepRow({ step, live }: { step: Step; live: boolean }) {
  const meta = step.action ? ACTION_META[step.action.name] ?? { icon: Brain, label: step.action.name } : null
  const Icon = meta?.icon ?? Brain
  const state = step.observation ? (step.observation.ok ? 'ok' : 'fail') : live ? 'run' : ''
  const data = step.observation?.data
  return (
    <div className="step">
      <div className={`step-icon ${state}`}>
        {state === 'run' ? <LoaderCircle size={14} className="spin" /> : <Icon size={14} />}
      </div>
      <div style={{ minWidth: 0 }}>
        <div className="step-title">
          <span>{meta ? meta.label : 'Thinking'}</span>
          {meta && summarize(step) && <code>{summarize(step)}</code>}
          {state === 'ok' && <Check size={13} color="var(--success)" />}
          {state === 'fail' && <X size={13} color="var(--danger)" />}
        </div>
        {step.thought && <div className="step-thought">{step.thought}</div>}
        {step.plan && step.plan.length > 0 && !step.observation && live && (
          <ol className="step-plan">
            {step.plan.slice(0, 5).map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ol>
        )}
        {data?.kind === 'search' ? (
          <div className="search-results">
            {data.results.slice(0, 4).map((r) => (
              <a key={r.url} className="search-result" href={r.url} target="_blank" rel="noreferrer noopener">
                <b>{r.title}</b>
                <span>{hostOf(r.url)}</span>
              </a>
            ))}
          </div>
        ) : data?.kind === 'captcha' ? (
          <div className="step-obs">
            {`${data.captcha_kind}: ${data.expression ? `${data.expression} = ` : ''}${data.answer}  ·  ${data.confident ? 'readings agree' : 'low confidence'}`}
          </div>
        ) : (
          step.observation && <div className={`step-obs ${step.observation.ok ? '' : 'fail'}`}>{step.observation.text}</div>
        )}
      </div>
    </div>
  )
}

export function StepTimeline({ steps, running }: { steps: Step[]; running: boolean }) {
  const [open, setOpen] = useState(true)
  if (!steps.length) return null
  const actions = steps.filter((s) => s.action).length
  return (
    <div className="steps">
      <button className="steps-toggle" onClick={() => setOpen(!open)}>
        {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
        <Brain size={15} />
        <span>{running ? 'Working…' : 'Agent trace'}</span>
        <span className="count badge">
          {actions} action{actions === 1 ? '' : 's'}
        </span>
      </button>
      {open && (
        <div className="steps-list">
          {steps.map((s, i) => (
            <StepRow key={s.step} step={s} live={running && i === steps.length - 1} />
          ))}
        </div>
      )}
    </div>
  )
}
