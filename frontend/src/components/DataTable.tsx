import { formatValue } from '../utils'

export function DataTable({ rows }: { rows: Record<string, unknown>[] }) {
  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))]
  if (!rows.length) return <p className="muted">No rows.</p>
  return (
    <div className="table-wrap">
      <table className="data">
        <thead>
          <tr>
            <th>#</th>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              <td className="muted">{i + 1}</td>
              {columns.map((c) => {
                const text = formatValue(row[c])
                return (
                  <td key={c}>
                    {/^https?:\/\//.test(text) ? (
                      <a href={text} target="_blank" rel="noreferrer noopener">
                        {text}
                      </a>
                    ) : (
                      text
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
