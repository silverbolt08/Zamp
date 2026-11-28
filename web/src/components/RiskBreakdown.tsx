import type { CheckResult, Decision } from '../api/types'
import { plainText } from '../lib/runText'

function points(n: number) {
  return Number.isInteger(n) ? String(n) : n.toFixed(1)
}

/** Where the risk score came from: each contributing check and its points, as the rules listed them. */
export function RiskBreakdown({ decision, checks }: { decision: Decision; checks: Record<string, CheckResult> }) {
  return (
    <section aria-labelledby="risk-title">
      <h2 id="risk-title" className="text-xl font-bold">
        Risk score
      </h2>
      {decision.risk_breakdown.length === 0 ? (
        <p className="mt-2 text-ink-muted">
          No risk points: nothing raised a concern. Total risk score{' '}
          <span className="font-semibold text-ink tabular-nums">{decision.risk_score}</span>.
        </p>
      ) : (
        <table className="mt-3 w-full max-w-2xl border-collapse text-left">
          <caption className="sr-only">Checks that added risk points, and the total</caption>
          <thead>
            <tr className="border-b-2 border-line-strong text-sm text-ink-muted">
              <th scope="col" className="py-2 pr-4 font-semibold">
                What added risk
              </th>
              <th scope="col" className="py-2 text-right font-semibold">
                Points
              </th>
            </tr>
          </thead>
          <tbody>
            {decision.risk_breakdown.map(([id, pts]) => (
              <tr key={id} className="border-b border-line">
                <td className="py-2 pr-4">{checks[id] ? plainText(checks[id].summary) : id}</td>
                <td className="py-2 text-right tabular-nums">{points(pts)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" className="py-2 pr-4 font-bold">
                Total risk score
              </th>
              <td className="py-2 text-right text-lg font-bold tabular-nums">{decision.risk_score}</td>
            </tr>
          </tfoot>
        </table>
      )}
    </section>
  )
}
