import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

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
  const trackRef = useRef<HTMLDivElement>(null);
  const btnRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const [hasRightOverflow, setHasRightOverflow] = useState(false);
  const itemRole = role === 'radiogroup' ? 'radio' : 'tab';

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    function updateOverflow() {
      if (!el) return;
      setHasRightOverflow(el.scrollWidth - el.clientWidth - el.scrollLeft > 4);
    }
    updateOverflow();
    el.addEventListener('scroll', updateOverflow, { passive: true });
    window.addEventListener('resize', updateOverflow);
    return () => {
      el.removeEventListener('scroll', updateOverflow);
      window.removeEventListener('resize', updateOverflow);
    };
  }, [options.length]);

  useEffect(() => {
    const activeIdx = options.findIndex((o) => o.value === value);
    const activeBtn = activeIdx >= 0 ? btnRefs.current[activeIdx] : null;
    if (activeBtn && typeof activeBtn.scrollIntoView === 'function') {
      const reduced =
        typeof window !== 'undefined' &&
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      activeBtn.scrollIntoView({
        block: 'nearest',
        inline: 'center',
        behavior: reduced ? 'auto' : 'smooth',
      });
    }
  }, [value, options]);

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
      ref={trackRef}
      className={`ui-segmented ${hasRightOverflow ? 'has-right-fade' : ''} ${className}`.trim()}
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
