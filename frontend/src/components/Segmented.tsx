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
  const [hasLeftOverflow, setHasLeftOverflow] = useState(false);
  const [hasRightOverflow, setHasRightOverflow] = useState(false);
  const itemRole = role === 'radiogroup' ? 'radio' : 'tab';

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    function updateOverflow() {
      if (!el) return;
      setHasLeftOverflow(el.scrollLeft > 4);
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
    const container = trackRef.current;
    const activeIdx = options.findIndex((o) => o.value === value);
    const activeBtn = activeIdx >= 0 ? btnRefs.current[activeIdx] : null;
    if (container && activeBtn) {
      const reduced =
        typeof window !== 'undefined' &&
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      const margin = 16;
      const btnLeft = activeBtn.offsetLeft;
      const btnRight = btnLeft + activeBtn.offsetWidth;
      const viewLeft = container.scrollLeft;
      const viewRight = viewLeft + container.clientWidth;
      let targetLeft: number | null = null;
      if (btnLeft < viewLeft + margin) {
        targetLeft = Math.max(0, btnLeft - margin);
      } else if (btnRight > viewRight - margin) {
        targetLeft = Math.min(
          container.scrollWidth - container.clientWidth,
          btnRight - container.clientWidth + margin
        );
      }
      if (targetLeft !== null && typeof container.scrollTo === 'function') {
        container.scrollTo({
          left: targetLeft,
          behavior: reduced ? 'auto' : 'smooth',
        });
      }
      const syncFade = () => {
        setHasLeftOverflow(container.scrollLeft > 4);
        setHasRightOverflow(container.scrollWidth - container.clientWidth - container.scrollLeft > 4);
      };
      syncFade();
      const timer = setTimeout(syncFade, 260);
      return () => clearTimeout(timer);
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
      className={`ui-segmented${hasLeftOverflow ? ' has-left-fade' : ''}${hasRightOverflow ? ' has-right-fade' : ''}${className ? ` ${className}` : ''}`}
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
