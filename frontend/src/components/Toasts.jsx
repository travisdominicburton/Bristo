import { useEffect } from 'react'
import { CircleAlert, CircleCheck, X } from 'lucide-react'

function Toast({ toast, onDismiss }) {
  useEffect(() => {
    const timer = setTimeout(() => onDismiss(toast.id), 6000)
    return () => clearTimeout(timer)
  }, [toast.id, onDismiss])

  const Icon = toast.kind === 'error' ? CircleAlert : CircleCheck
  return (
    <div className="pointer-events-auto flex w-full max-w-sm animate-enter items-center gap-3 rounded-xl border border-line bg-raised py-1.5 pr-1.5 pl-4 shadow-lg shadow-black/20">
      <Icon
        size={20}
        aria-hidden="true"
        className={`shrink-0 ${toast.kind === 'error' ? 'text-danger' : 'text-accent-text'}`}
      />
      <p className="flex-1 py-2 text-sm">{toast.message}</p>
      <button type="button" className="btn-icon hover:bg-line" aria-label="Dismiss" onClick={() => onDismiss(toast.id)}>
        <X size={18} />
      </button>
    </div>
  )
}

export default function Toasts({ toasts, onDismiss }) {
  return (
    <div
      role="status"
      className="pointer-events-none fixed inset-x-4 bottom-4 z-10 flex flex-col items-center gap-2 sm:right-6 sm:bottom-6 sm:left-auto sm:w-sm"
    >
      {toasts.map((toast) => <Toast key={toast.id} toast={toast} onDismiss={onDismiss} />)}
    </div>
  )
}
