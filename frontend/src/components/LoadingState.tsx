import Page from './Page';
import Skeleton from './Skeleton';

interface LoadingStateProps {
  message?: string;
  subtext?: string;
}

export default function LoadingState({ message = 'Loading...' }: LoadingStateProps) {
  return (
    <Page>
      <div className="ui-loading-skeletons" aria-busy="true" aria-label={message}>
        <Skeleton width={160} height={14} />
        <Skeleton width={280} height={32} />
        <div className="ui-loading-card">
          <Skeleton width="100%" height={20} />
          <Skeleton width="85%" height={16} />
          <Skeleton width="65%" height={16} />
        </div>
      </div>
    </Page>
  );
}
