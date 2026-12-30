import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { agentSocketUrl, getAccessKey } from '../api'
import type { ChatItem, Conversation, DocSummary, Extraction, RunSettings, Screenshot, Step } from '../types'

type ConnectionState = 'connecting' | 'open' | 'closed' | 'unauthorized'

const uid = () => Math.random().toString(36).slice(2, 10)

const CHATS_KEY = 'zahyy.chats'
const MAX_CHATS = 30

function loadChats(): Conversation[] {
  try {
    const chats = JSON.parse(localStorage.getItem(CHATS_KEY) ?? '[]')
    return Array.isArray(chats) ? chats : []
  } catch {
    return []
  }
}

/** Saves chats in this browser only. If storage is full, the oldest chats are dropped. */
function saveChats(chats: Conversation[]) {
  let list = chats.slice(0, MAX_CHATS)
  while (list.length) {
    try {
      localStorage.setItem(CHATS_KEY, JSON.stringify(list))
      return
    } catch {
      list = list.slice(0, -1)
    }
  }
  try {
    localStorage.removeItem(CHATS_KEY)
  } catch {
    /* storage unavailable */
  }
}

/** Keeps saved chats small: long tool outputs are trimmed, unanswered prompts are dropped. */
function compact(items: ChatItem[]): ChatItem[] {
  return items.map((item) => ({
    ...item,
    question: undefined,
    approval: item.approval?.answered ? item.approval : undefined,
    steps: item.steps.map((s) =>
      s.observation ? { ...s, observation: { ...s.observation, text: s.observation.text.slice(0, 600) } } : s,
    ),
  }))
}

/** A chat reopened from history cannot still be running. */
function settle(items: ChatItem[]): ChatItem[] {
  return items.map((i) =>
    i.status === 'running' ? { ...i, status: 'stopped', text: i.text || 'This task was interrupted.' } : i,
  )
}

/** User goals paired with the final answers, so the agent remembers a reopened chat. */
function turnsOf(items: ChatItem[]) {
  const turns: { goal: string; answer: string }[] = []
  items.forEach((item, i) => {
    const next = items[i + 1]
    if (item.role === 'user' && next?.role === 'assistant' && next.text) turns.push({ goal: item.text, answer: next.text })
  })
  return turns
}

/** Owns the agent WebSocket, turns its event stream into chat state and keeps chat history. */
export function useAgent(accessKey: string) {
  const [items, setItems] = useState<ChatItem[]>([])
  const [connection, setConnection] = useState<ConnectionState>('connecting')
  const [screenshot, setScreenshot] = useState<Screenshot | null>(null)
  const [history, setHistory] = useState<Screenshot[]>([])
  const [extractions, setExtractions] = useState<Extraction[]>([])
  const [saved, setSaved] = useState<Conversation[]>(loadChats)
  const [chatId, setChatId] = useState<string | null>(null)
  const socket = useRef<WebSocket | null>(null)
  const retry = useRef(0)
  const itemsRef = useRef(items)

  const running = items.some((i) => i.role === 'assistant' && i.status === 'running')

  // The sidebar list: saved chats with the open chat's latest state merged in, newest first.
  const chats = useMemo(() => {
    if (!chatId || !items.length) return saved
    const updatedAt = Math.max(...items.map((i) => i.finishedAt ?? i.startedAt))
    const title = (items.find((i) => i.role === 'user')?.text ?? 'New chat').slice(0, 80)
    const current: Conversation = { id: chatId, title, updatedAt, items: compact(items), extractions }
    return [current, ...saved.filter((c) => c.id !== chatId)].sort((a, b) => b.updatedAt - a.updatedAt)
  }, [saved, chatId, items, extractions])

  useEffect(() => {
    itemsRef.current = items
  }, [items])

  useEffect(() => saveChats(chats), [chats])

  /** Apply a change to the assistant message that is currently running. */
  const updateRunning = useCallback((fn: (item: ChatItem) => ChatItem) => {
    setItems((prev) => {
      const index = prev.findLastIndex((i) => i.role === 'assistant')
      if (index === -1) return prev
      const next = [...prev]
      next[index] = fn(next[index])
      return next
    })
  }, [])

  const upsertStep = useCallback(
    (stepNo: number, patch: Partial<Step>) =>
      updateRunning((item) => {
        const steps = [...item.steps]
        const at = steps.findIndex((s) => s.step === stepNo)
        if (at === -1) steps.push({ step: stepNo, ...patch })
        else steps[at] = { ...steps[at], ...patch }
        return { ...item, steps }
      }),
    [updateRunning],
  )

  const handleEvent = useCallback(
    (event: Record<string, any>) => {
      switch (event.type) {
        case 'thought':
          upsertStep(event.step, { evaluation: event.evaluation, thought: event.thought, plan: event.plan })
          break
        case 'action':
          upsertStep(event.step, { action: { name: event.name, args: event.args } })
          break
        case 'observation':
          upsertStep(event.step, { observation: { ok: event.ok, text: event.text, data: event.data } })
          break
        case 'screenshot': {
          const shot = { image: event.image, url: event.url, title: event.title, step: event.step }
          setScreenshot(shot)
          setHistory((prev) => [...prev.slice(-29), shot])
          break
        }
        case 'data':
          setExtractions((prev) => [...prev, event as unknown as Extraction])
          break
        case 'ask_user':
          updateRunning((item) => ({ ...item, question: event.question }))
          break
        case 'approval_request':
          updateRunning((item) => ({ ...item, approval: { description: event.description } }))
          break
        case 'error':
          updateRunning((item) =>
            item.status === 'running'
              ? { ...item, notices: [...item.notices, { kind: 'error', text: event.message }] }
              : item,
          )
          break
        case 'final':
          updateRunning((item) =>
            item.status === 'running'
              ? {
                  ...item,
                  text: event.answer,
                  status: event.stopped ? 'stopped' : event.failed ? 'failed' : 'done',
                  question: undefined,
                  approval: item.approval && !item.approval.answered ? undefined : item.approval,
                  finishedAt: Date.now(),
                }
              : item,
          )
          break
      }
    },
    [updateRunning, upsertStep],
  )

  useEffect(() => {
    let closedByUs = false
    let timer: number | undefined

    const connect = () => {
      setConnection('connecting')
      const ws = new WebSocket(agentSocketUrl())
      socket.current = ws
      ws.onopen = () => {
        retry.current = 0
        const key = getAccessKey()
        if (key) ws.send(JSON.stringify({ type: 'auth', key }))
        setConnection('open')
        // A new connection starts with empty memory; give it the open chat back.
        const turns = turnsOf(itemsRef.current)
        if (turns.length) ws.send(JSON.stringify({ type: 'restore', turns }))
      }
      ws.onmessage = (message) => handleEvent(JSON.parse(message.data))
      ws.onclose = (event) => {
        if (closedByUs) return
        if (event.code === 4401) {
          setConnection('unauthorized')
          return
        }
        setConnection('closed')
        // A dropped connection ends any run in progress on the server side.
        setItems((prev) =>
          prev.map((i) =>
            i.status === 'running' ? { ...i, status: 'failed', text: i.text || 'Connection lost. Please try again.' } : i,
          ),
        )
        timer = window.setTimeout(connect, Math.min(10000, 1000 * 2 ** retry.current++))
      }
    }
    connect()
    return () => {
      closedByUs = true
      window.clearTimeout(timer)
      socket.current?.close()
    }
  }, [accessKey, handleEvent])

  const send = (payload: object) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(payload))
  }

  const sendTask = (text: string, settings: RunSettings, docs: DocSummary[]) => {
    const now = Date.now()
    if (!chatId) setChatId(uid())
    setItems((prev) => [
      ...prev,
      { id: uid(), role: 'user', text, docs, steps: [], notices: [], status: 'done', startedAt: now },
      { id: uid(), role: 'assistant', text: '', steps: [], notices: [], status: 'running', startedAt: now },
    ])
    send({
      type: 'task',
      text,
      options: { max_steps: settings.maxSteps, require_approval: settings.requireApproval, doc_ids: docs.map((d) => d.id) },
    })
  }

  const reply = (text: string) => {
    updateRunning((item) => ({
      ...item,
      question: undefined,
      notices: [...item.notices, { kind: 'info', text: `You answered: ${text}` }],
    }))
    send({ type: 'reply', text })
  }

  const approve = (approved: boolean) => {
    updateRunning((item) => (item.approval ? { ...item, approval: { ...item.approval, answered: true, approved } } : item))
    send({ type: 'approval', approved })
  }

  const stop = () => send({ type: 'stop' })

  const clearView = (next: ChatItem[] = [], nextExtractions: Extraction[] = []) => {
    setItems(next)
    setExtractions(nextExtractions)
    setScreenshot(null)
    setHistory([])
  }

  /** Works at any time: stops a running task (or a pending question) and starts fresh. */
  const newChat = () => {
    send({ type: 'reset' })
    setSaved(chats.map((c) => (c.id === chatId ? { ...c, items: settle(c.items) } : c)))
    setChatId(null)
    clearView()
  }

  const openChat = (id: string) => {
    const chat = chats.find((c) => c.id === id)
    if (!chat || id === chatId) return
    const restored = settle(chat.items)
    send({ type: 'restore', turns: turnsOf(restored) })
    setSaved(chats.map((c) => (c.id === chatId ? { ...c, items: settle(c.items) } : c)))
    setChatId(id)
    clearView(restored, chat.extractions ?? [])
  }

  const deleteChat = (id: string) => {
    if (id === chatId) {
      send({ type: 'reset' })
      setChatId(null)
      clearView()
    }
    setSaved(chats.filter((c) => c.id !== id))
  }

  return {
    items, connection, running, screenshot, history, extractions, chats, chatId,
    sendTask, reply, approve, stop, newChat, openChat, deleteChat, setScreenshot,
  }
}
