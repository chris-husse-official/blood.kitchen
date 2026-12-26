import './Switch.css'

interface Props<T extends string> {
  options: { value: T, label: string }[]
  value: T
  onChange: (value: T) => void
}

/** Switches between a few views of the same thing. */
export function Switch<T extends string>({ options, value, onChange }: Props<T>) {
  return (
    <div className="switch" role="group">
      {options.map(option => (
        <button key={option.value} type="button" aria-pressed={option.value === value} onClick={() => onChange(option.value)}>
          {option.label}
        </button>
      ))}
    </div>
  )
}
