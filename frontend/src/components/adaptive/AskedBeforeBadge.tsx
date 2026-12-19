import Chip from '../Chip';
import { Icon } from '../Icons';

export interface AskedBeforeBadgeProps {
  appearedCount?: number | null;
  totalPapersCount?: number | null;
}

export default function AskedBeforeBadge({
  appearedCount,
  totalPapersCount,
}: AskedBeforeBadgeProps) {
  if (
    typeof appearedCount !== 'number' ||
    typeof totalPapersCount !== 'number' ||
    !Number.isFinite(appearedCount) ||
    !Number.isFinite(totalPapersCount) ||
    appearedCount < 0 ||
    totalPapersCount <= 0
  ) {
    return null;
  }

  return (
    <Chip className="asked-before-chip" data-testid="asked-before-badge">
      <Icon name="clock" size={13} />
      <span>
        This type of question appeared in {appearedCount} of {totalPapersCount} past papers
      </span>
    </Chip>
  );
}
