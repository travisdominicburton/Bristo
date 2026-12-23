const MODES = [
  { mode: 'convert', href: '#convert', label: 'Convert' },
  { mode: 'rebuild', href: '#rebuild', label: 'Rebuild a beat' },
]

export default function ModeTabs({ mode }) {
  return (
    <nav aria-label="Tools" className="flex gap-1">
      {MODES.map((item) => (
        <a
          key={item.mode}
          href={item.href}
          aria-current={item.mode === mode ? 'page' : undefined}
          className="grid h-11 place-items-center rounded-lg px-3 text-sm font-medium text-muted transition hover:text-text aria-[current]:bg-raised aria-[current]:text-text sm:px-4"
        >
          {item.label}
        </a>
      ))}
    </nav>
  )
}
