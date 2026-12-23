import { CircleAlert } from 'lucide-react'
import { MAX_LINKS } from '../lib/links.js'

export default function LinkList({ ref, value, onChange, count, problems }) {
  return (
    <div>
      <textarea
        ref={ref}
        rows={6}
        autoComplete="off"
        autoCapitalize="off"
        spellCheck="false"
        autoFocus
        aria-label="YouTube or TikTok links, one per line"
        aria-invalid={problems.length > 0}
        aria-describedby="list-status"
        placeholder={'One YouTube or TikTok link per line'}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`block w-full resize-y rounded-2xl border bg-surface px-5 py-4 text-base outline-none transition placeholder:text-muted focus:border-accent-text focus:ring-4 focus:ring-accent/15 ${
          problems.length ? 'border-danger' : 'border-line hover:border-muted/60'
        }`}
      />
      <div id="list-status" role="status" className="mt-3 space-y-1.5 px-1 text-sm">
        {problems.map(({ text, error }) => (
          <p key={text + error} className="flex items-start gap-2 text-danger">
            <CircleAlert size={18} className="mt-px shrink-0" aria-hidden="true" />
            <span className="min-w-0 break-words">{text && <b className="font-medium">{text.slice(0, 80)}: </b>}{error}</span>
          </p>
        ))}
        <p className="text-muted">
          {count === 0 ? `Up to ${MAX_LINKS} links.` : `${count} ${count === 1 ? 'video' : 'videos'}, up to ${MAX_LINKS}.`}
        </p>
      </div>
    </div>
  )
}
