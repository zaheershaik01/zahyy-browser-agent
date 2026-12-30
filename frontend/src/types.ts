export interface Health {
  status: string
  app: string
  auth_required: boolean
  max_steps: number
}

export interface SearchResult {
  title: string
  url: string
  snippet: string
}

export interface CaptchaReading {
  source: string
  raw: string
  answer?: string
  error?: string
}

export interface CaptchaResult {
  kind: 'arithmetic' | 'alphanumeric'
  answer: string
  confident: boolean
  expression?: string | null
  readings: CaptchaReading[]
}

export interface Extraction {
  kind: 'extract'
  url: string
  instruction: string
  items: Record<string, unknown>[]
  summary: string
}

export type ObservationData =
  | { kind: 'search'; results: SearchResult[] }
  | ({ kind: 'captcha'; captcha_kind: CaptchaResult['kind'] } & Omit<CaptchaResult, 'kind'>)
  | Extraction
  | null

export interface Step {
  step: number
  evaluation?: string
  thought?: string
  plan?: string[]
  action?: { name: string; args: Record<string, unknown> }
  observation?: { ok: boolean; text: string; data: ObservationData }
}

export interface Notice {
  kind: 'error' | 'info'
  text: string
}

export interface ChatItem {
  id: string
  role: 'user' | 'assistant'
  text: string
  docs?: DocSummary[]
  steps: Step[]
  notices: Notice[]
  status: 'running' | 'done' | 'stopped' | 'failed'
  question?: string
  approval?: { description: string; answered?: boolean; approved?: boolean }
  startedAt: number
  finishedAt?: number
}

export interface Screenshot {
  image: string
  url: string
  title: string
  step: number
}

export interface DocPage {
  number: number
  method: 'text-layer' | 'ocr'
  text: string
  confidence: number | null
}

export interface DocSummary {
  id: string
  name: string
  pages: DocPage[]
  characters: number
  fields: Record<string, unknown> | null
}

export interface RunSettings {
  maxSteps: number
  requireApproval: boolean
}

/** A past chat, saved only in this browser. */
export interface Conversation {
  id: string
  title: string
  updatedAt: number
  items: ChatItem[]
  extractions: Extraction[]
}
