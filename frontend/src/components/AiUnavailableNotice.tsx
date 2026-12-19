import { Icon } from './Icons';

export interface AiUnavailableNoticeProps {
  message?: string;
  onTryAgain: () => void;
  retrying?: boolean;
}

export default function AiUnavailableNotice({
  message = 'AI service is temporarily unavailable. Please try again.',
  onTryAgain,
  retrying = false,
}: AiUnavailableNoticeProps) {
  return (
    <div className="ai-unavailable-notice" role="alert" data-testid="ai-unavailable-notice">
      <div className="ai-unavailable-copy">
        <Icon name="alert" size={18} />
        <span>{message}</span>
      </div>
      <button
        type="button"
        className="outline-btn ai-unavailable-retry"
        onClick={onTryAgain}
        disabled={retrying}
      >
        {retrying ? 'Trying again...' : 'Try again'}
      </button>
    </div>
  );
}
