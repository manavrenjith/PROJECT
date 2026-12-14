import { Icon } from './Icons';

export default function ErrorState({
  thing,
  message,
  onRetry,
}: {
  thing?: string;
  message?: string;
  onRetry?: () => void;
}) {
  const text = message || `Couldn't load ${thing || 'this section'}.`;
  return (
    <div className="ui-error-state" role="alert">
      <div className="ui-error-state-row">
        <Icon name="alert" size={18} />
        <span>{text}</span>
      </div>
      {onRetry && (
        <button type="button" className="outline-btn" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  );
}
