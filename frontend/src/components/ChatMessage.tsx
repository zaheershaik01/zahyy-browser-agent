import { AlertTriangle, Check, Copy, Download, FileText, Info, MessageSquare, ShieldCheck, X, Zap } from 'lucide-react'
import { useState } from 'react'
import type { ChatItem } from '../types'
import { download, duration, markdownTables, toCsv } from '../utils'
import { Markdown } from './Markdown'
import { StepTimeline } from './StepTimeline'

interface Props {
  item: ChatItem
  onApprove: (approved: boolean) => void
}

export function ChatMessage({ item, onApprove }: Props) {
  const [copied, setCopied] = useState(false)

  if (item.role === 'user') {
    return (
      <div className="msg user">
        {item.docs && item.docs.length > 0 && (
          <div className="msg-docs">
            {item.docs.map((d) => (
              <span key={d.id} className="badge accent">
                <FileText size={12} /> {d.name}
              </span>
            ))}
          </div>
        )}
        <div className="bubble">{item.text}</div>
      </div>
    )
  }

  const running = item.status === 'running'
  const lastStep = item.steps[item.steps.length - 1]

  const copy = async () => {
    await navigator.clipboard.writeText(item.text)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  return (
    <div className="msg assistant">
      <img className="avatar" src="/logo.png" alt="Zahyy" />
      <div className="assistant-body">
        <StepTimeline steps={item.steps} running={running} />

        {item.notices.map((n, i) => (
          <div key={i} className={`notice ${n.kind}`}>
            {n.kind === 'error' ? <AlertTriangle size={15} /> : <Info size={15} />}
            <span>{n.text}</span>
          </div>
        ))}

        {item.question && (
          <div className="hitl">
            <div className="hitl-title">
              <MessageSquare size={16} /> The agent needs your input
            </div>
            <div>{item.question}</div>
          </div>
        )}

        {item.approval && (
          <div className="hitl">
            <div className="hitl-title">
              <ShieldCheck size={16} /> Approval required
            </div>
            <div>{item.approval.description}</div>
            {item.approval.answered ? (
              <span className={`badge ${item.approval.approved ? 'success' : 'danger'}`}>
                {item.approval.approved ? 'Approved' : 'Declined'}
              </span>
            ) : (
              <div className="hitl-actions">
                <button className="btn success sm" onClick={() => onApprove(true)}>
                  <Check size={14} /> Approve
                </button>
                <button className="btn danger sm" onClick={() => onApprove(false)}>
                  <X size={14} /> Decline
                </button>
              </div>
            )}
          </div>
        )}

        {running && !item.question && !(item.approval && !item.approval.answered) && (
          <div className="thinking">
            <span className="spin" style={{ display: 'inline-flex' }}>
              <Zap size={14} color="var(--accent)" />
            </span>
            <span className="shimmer">{lastStep?.action ? 'Observing the result…' : 'Thinking…'}</span>
          </div>
        )}

        {!running && item.text && (
          <>
            <div className={`answer ${item.status === 'failed' ? 'failed' : ''}`}>
              <Markdown text={item.text} />
            </div>
            <div className="answer-meta">
              <span className={`badge ${item.status === 'done' ? 'success' : item.status === 'failed' ? 'danger' : 'warning'}`}>
                {item.status === 'done' ? 'Completed' : item.status === 'failed' ? 'Failed' : 'Stopped'}
              </span>
              {item.finishedAt && <span>{duration(item.finishedAt - item.startedAt)}</span>}
              {markdownTables(item.text).map((rows, i) => (
                <button
                  key={i}
                  className="btn ghost sm"
                  onClick={() => download(`zahyy-table-${i + 1}.csv`, toCsv(rows), 'text/csv')}
                  title="Download this table as CSV"
                  style={i === 0 ? { marginLeft: 'auto' } : undefined}
                >
                  <Download size={13} /> CSV{markdownTables(item.text).length > 1 ? ` ${i + 1}` : ''}
                </button>
              ))}
              <button className="btn ghost sm" onClick={copy} style={markdownTables(item.text).length ? undefined : { marginLeft: 'auto' }}>
                {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
