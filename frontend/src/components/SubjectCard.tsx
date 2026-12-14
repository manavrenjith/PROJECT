import type { CSSProperties } from 'react';
import { Link } from 'react-router-dom';

export interface SubjectCardData {
  id: string;
  code: string;
  name: string;
  status?: string;
  topicsStudied?: number;
  topicsCovered?: number;
  topicsTotal?: number;
  topicCoverage?: number;
  masteryPercentage?: number;
  tasksCompleted?: number;
  quizzesCompleted?: number;
  averageQuizPercentage?: number | null;
  weak?: boolean;
  documentCount?: number;
  nextTopic?: string;
}

export default function SubjectCard({
  subject,
}: {
  subject: SubjectCardData;
}) {
  const hasTotal = typeof subject.topicsTotal === 'number' && subject.topicsTotal > 0;
  const rawCovered = subject.topicsCovered ?? subject.topicsStudied;
  const hasTopicRatio = hasTotal && typeof rawCovered === 'number';
  const completed = hasTopicRatio
    ? Math.min(subject.topicsTotal!, Math.max(0, rawCovered!))
    : null;
  const pct = hasTopicRatio
    ? Math.round((completed! / subject.topicsTotal!) * 100)
    : typeof subject.topicCoverage === 'number'
    ? Math.round(subject.topicCoverage)
    : null;

  return (
    <Link
      to={`/subjects/${subject.id}`}
      className="subject-paper-card"
      onMouseEnter={() => import('../pages/SubjectDetails')}
      onFocus={() => import('../pages/SubjectDetails')}
    >
      <span className="subject-paper-code">{subject.code}</span>
      <h3 className="subject-paper-name">{subject.name}</h3>

      {pct !== null && (
        <div className="home-subject-bar-track" aria-hidden="true">
          <div
            className="home-subject-bar-fill"
            style={{ '--bar-width': `${pct}%` } as CSSProperties}
          />
        </div>
      )}

      <div className="subject-paper-meta">
        {hasTopicRatio ? (
          <span>
            {completed}/{subject.topicsTotal} topics · {pct}%
          </span>
        ) : pct !== null ? (
          <span>{pct}%</span>
        ) : (
          <span>No topics tracked yet</span>
        )}
      </div>

      {subject.nextTopic && (
        <p className="subject-paper-next">Next: {subject.nextTopic}</p>
      )}
    </Link>
  );
}
