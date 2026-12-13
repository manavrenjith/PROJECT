import type { ReactNode } from 'react';

export default function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  children,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const rightSlot = actions ?? children;
  return (
    <header className="ui-page-header">
      <div className="ui-page-header-main">
        {eyebrow && <span className="ui-page-eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        {description && <p className="ui-page-desc">{description}</p>}
      </div>
      {rightSlot && <div className="ui-page-header-actions">{rightSlot}</div>}
    </header>
  );
}
