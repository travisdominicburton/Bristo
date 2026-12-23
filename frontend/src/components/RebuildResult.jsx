import { TriangleAlert } from 'lucide-react'
import { formatDuration } from '../lib/format.js'
import { describeStem, stemName } from '../lib/rebuild.js'

export default function RebuildResult({ summary }) {
  const facts = [
    ['Tempo', `${summary.bpm} BPM`],
    ['Key', summary.key],
    ['Length', `${summary.bars} bars, ${formatDuration(summary.duration)}`],
  ]
  return (
    <div className="space-y-6">
      {summary.engine === 'basic' && (
        <p className="flex items-start gap-2 rounded-xl bg-raised p-4 text-sm">
          <TriangleAlert size={18} className="mt-px shrink-0 text-danger" aria-hidden="true" />
          Demucs isn't installed, so the stems will bleed into each other. Install it with
          requirements-rebuild.txt for a much cleaner split.
        </p>
      )}
      <dl className="flex flex-wrap gap-x-10 gap-y-4">
        {facts.map(([name, value]) => (
          <div key={name}>
            <dt className="text-sm text-muted">{name}</dt>
            <dd className="mt-0.5 text-lg font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <div>
        <h2 className="text-sm font-medium text-muted">
          {summary.stems.length} stems and {summary.samples} sampler sounds
        </h2>
        <ul className="mt-2 divide-y divide-line">
          {summary.stems.map((stem) => {
            const { warn, text } = describeStem(stem)
            return (
              <li key={stem.name} className="flex items-baseline justify-between gap-4 py-2.5">
                <span className="font-medium">{stemName(stem.name)}</span>
                <span className={`text-right text-sm ${warn ? 'text-danger' : 'text-muted tabular-nums'}`}>{text}</span>
              </li>
            )
          })}
        </ul>
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium text-muted hover:text-text">
          What to listen for
        </summary>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-muted">
          {summary.limits.map((limit) => <li key={limit}>{limit}</li>)}
        </ul>
      </details>
    </div>
  )
}
