import { CircleAlert, ClipboardPaste, Link, RotateCw, X } from 'lucide-react'

export default function UrlInput({ ref, value, onChange, onPaste, onPasteClick, error, onRetry }) {
  return (
    <div>
      <div
        className={`flex h-16 items-center rounded-2xl border bg-surface pr-2 pl-5 transition focus-within:border-accent-text focus-within:ring-4 focus-within:ring-accent/15 ${
          error ? 'border-danger' : 'border-line hover:border-muted/60'
        }`}
      >
        <Link size={20} className="shrink-0 text-muted" aria-hidden="true" />
        <input
          ref={ref}
          type="text"
          inputMode="url"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck="false"
          autoFocus
          aria-label="YouTube or TikTok link"
          aria-invalid={Boolean(error)}
          aria-describedby={error ? 'url-error' : undefined}
          placeholder="YouTube or TikTok link"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onPaste={onPaste}
          className="h-full min-w-0 flex-1 bg-transparent px-3 text-base outline-none placeholder:text-muted sm:text-lg"
        />
        {value ? (
          <button type="button" className="btn-icon" aria-label="Clear link" onClick={() => onChange('')}>
            <X size={20} />
          </button>
        ) : (
          <button
            type="button"
            onClick={onPasteClick}
            className="flex h-12 items-center gap-2 rounded-xl bg-raised px-4 text-sm font-medium transition hover:bg-line"
          >
            <ClipboardPaste size={18} aria-hidden="true" />
            Paste
          </button>
        )}
      </div>
      <div id="url-error" role="alert">
        {error && (
          <p className="mt-3 flex animate-enter items-start gap-2 px-1 text-sm text-danger">
            <CircleAlert size={18} className="mt-px shrink-0" aria-hidden="true" />
            <span>{error}</span>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="ml-auto flex shrink-0 items-center gap-1.5 rounded font-medium underline-offset-4 hover:underline"
              >
                <RotateCw size={14} aria-hidden="true" />
                Try again
              </button>
            )}
          </p>
        )}
      </div>
    </div>
  )
}
