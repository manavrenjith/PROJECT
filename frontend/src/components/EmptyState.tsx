import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from './Icons';

interface EmptyStateProps {
  icon?: string;
  title: string;
  description: string;
  actionText?: string;
  onAction?: () => void;
  actionTo?: string;
  children?: ReactNode;
}

export default function EmptyState({
  icon = 'book',
  title,
  description,
  actionText,
  onAction,
  actionTo,
  children,
}: EmptyStateProps) {
  return (
    <div className="empty-state-box">
      <div className="empty-state-icon">
        <Icon name={icon} size={28} />
      </div>
      <h3>{title}</h3>
      <p>{description}</p>
      {actionTo && actionText && (
        <Link to={actionTo} className="primary-btn" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span>{actionText}</span>
          <span>→</span>
        </Link>
      )}
      {!actionTo && onAction && actionText && (
        <button className="primary-btn" onClick={onAction} style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <span>{actionText}</span>
        </button>
      )}
      {children}
    </div>
  );
}
