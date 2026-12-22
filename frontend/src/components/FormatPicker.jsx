import { FORMATS } from '../lib/format.js'

function Segmented({ legend, name, options, value, onChange }) {
  const index = options.findIndex((o) => o.value === value)
  return (
    <fieldset className="min-w-0 flex-1">
      <legend className="mb-2 text-sm font-medium text-muted">{legend}</legend>
      <div className="relative flex h-12 rounded-xl bg-raised p-1">
        <div
          aria-hidden="true"
          className="absolute inset-y-1 left-1 rounded-lg bg-text transition-transform duration-200 ease-out"
          style={{
            width: `calc((100% - 0.5rem) / ${options.length})`,
            transform: `translateX(${index * 100}%)`,
          }}
        />
        {options.map((option) => (
          <label
            key={option.value}
            className={`relative grid flex-1 cursor-pointer place-items-center rounded-lg text-sm font-medium transition-colors has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent-text ${
              option.value === value ? 'text-bg' : 'text-muted hover:text-text'
            }`}
          >
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={option.value === value}
              onChange={() => onChange(option.value)}
              className="sr-only"
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}

export default function FormatPicker({ format, quality, onFormat, onQuality }) {
  const { qualities, unit } = FORMATS[format]
  return (
    <div className="flex gap-4 max-sm:flex-col">
      <Segmented
        legend="Format"
        name="format"
        value={format}
        onChange={onFormat}
        options={Object.entries(FORMATS).map(([value, f]) => ({ value, label: f.label }))}
      />
      <Segmented
        legend={format === 'mp3' ? 'Bitrate' : 'Resolution'}
        name="quality"
        value={quality}
        onChange={onQuality}
        options={qualities.map((value) => ({ value, label: `${value}${unit}` }))}
      />
    </div>
  )
}
