/** Turn a list of objects into CSV, using the union of keys as columns. */
export function toCsv(rows: Record<string, unknown>[]): string {
  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))]
  const cell = (value: unknown) => {
    let text = value === null || value === undefined ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value)
    // Scraped text starting with = + - @ would run as a formula in Excel (CSV injection).
    if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  return [columns.join(','), ...rows.map((r) => columns.map((c) => cell(r[c])).join(','))].join('\n')
}

/** Find GitHub-style Markdown tables in text and return them as row objects. */
export function markdownTables(text: string): Record<string, string>[][] {
  const tables: Record<string, string>[][] = []
  const lines = text.split('\n')
  const cells = (line: string) =>
    line
      .trim()
      .replace(/^\||\|$/g, '')
      .split('|')
      .map((c) => c.trim().replace(/\[([^\]]*)\]\(([^)]*)\)/g, '$2').replace(/\*\*/g, ''))
  for (let i = 0; i < lines.length - 1; i++) {
    if (!lines[i].includes('|') || !/^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) continue
    const header = cells(lines[i])
    const rows: Record<string, string>[] = []
    let j = i + 2
    for (; j < lines.length && lines[j].includes('|'); j++) {
      const values = cells(lines[j])
      rows.push(Object.fromEntries(header.map((h, k) => [h || `col${k + 1}`, values[k] ?? ''])))
    }
    if (rows.length) tables.push(rows)
    i = j
  }
  return tables
}

export function download(filename: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

export function duration(ms: number): string {
  const s = Math.round(ms / 1000)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}
