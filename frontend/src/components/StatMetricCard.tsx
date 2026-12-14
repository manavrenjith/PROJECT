import { useState } from 'react';

export type StatMetricCardProps = {
  id: string;
  label: string;
  value: string;
  hint?: string | null;
  tooltip: string;
};

export default function StatMetricCard({
  id,
  label,
  value,
  hint,
  tooltip,
}: StatMetricCardProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="home-stat-card" data-stat-id={id}>
      <div className="home-stat-top">
        <span className="home-stat-label">{label}</span>
        <div className={`info-tip-wrap ${open ? 'is-open' : ''}`}>
          <button
            type="button"
            className="info-tip-btn"
            aria-label={`About ${label}`}
            aria-expanded={open}
            onClick={() => setOpen((prev) => !prev)}
            onBlur={() => {
              if (open) setOpen(false);
            }}
          >
            <span className="info-tip-circle" aria-hidden="true">i</span>
          </button>
          <span className="info-tip-popover" role="tooltip">
            {tooltip}
          </span>
        </div>
      </div>
      <div className="home-stat-value">{value}</div>
      {hint && <span className="home-stat-hint">{hint}</span>}
    </div>
  );
}
