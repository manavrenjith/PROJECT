import { useRef, type KeyboardEvent } from 'react';

export type SegmentedOption<T extends string = string> = {
  value: T;
  label: string;
};

export default function Segmented<T extends string = string>({
  options,
  value,
  onChange,
  ariaLabel,
  role = 'tablist',
  className = '',
}: {
  options: Array<SegmentedOption<T>>;
  value: T;
  onChange: (val: T) => void;
  ariaLabel: string;
  role?: 'tablist' | 'radiogroup';
  className?: string;
}) {
  const btnRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const itemRole = role === 'radiogroup' ? 'radio' : 'tab';

  function handleKeyDown(e: KeyboardEvent<HTMLButtonElement>, idx: number) {
    let nextIdx: number | null = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') {
      nextIdx = (idx + 1) % options.length;
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') {
      nextIdx = (idx - 1 + options.length) % options.length;
    } else if (e.key === 'Home') {
      nextIdx = 0;
    } else if (e.key === 'End') {
      nextIdx = options.length - 1;
    }
    if (nextIdx !== null) {
      e.preventDefault();
      onChange(options[nextIdx].value);
      btnRefs.current[nextIdx]?.focus();
    }
  }

  return (
    <div
      className={`ui-segmented ${className}`.trim()}
      role={role}
      aria-label={ariaLabel}
    >
      {options.map((opt, idx) => {
        const active = opt.value === value;
        const checkedProps =
          itemRole === 'radio'
            ? { 'aria-checked': active }
            : { 'aria-selected': active };
        return (
          <button
            key={opt.value}
            ref={(el) => {
              btnRefs.current[idx] = el;
            }}
            type="button"
            role={itemRole}
            {...checkedProps}
            tabIndex={active ? 0 : -1}
            className={`ui-segmented-item ${active ? 'is-active' : ''}`}
            onClick={() => onChange(opt.value)}
            onKeyDown={(e) => handleKeyDown(e, idx)}
          >
            <span className="ui-segmented-pill">{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
}
