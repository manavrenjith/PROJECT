import type { CSSProperties } from 'react';
import { Link } from 'react-router-dom';
import type { SubjectProgressItem } from '../types';

export default function SubjectProgressRow({ subject }: { subject: SubjectProgressItem }) {
  const hasTotal = typeof subject.topics_total === 'number' && subject.topics_total > 0;
  const rawCovered = subject.topics_covered ?? subject.topics_studied;
  const hasTopicRatio = hasTotal && typeof rawCovered === 'number';
  const completed = hasTopicRatio
    ? Math.min(subject.topics_total!, Math.max(0, rawCovered!))
    : null;
  const pct = hasTopicRatio
    ? Math.round((completed! / subject.topics_total!) * 100)
    : typeof subject.topic_coverage === 'number'
    ? Math.round(subject.topic_coverage)
    : null;

  return (
    <Link to={`/subjects/${subject.subject_id}`} className="home-subject-row">
      <div className="home-subject-info">
        <span className="home-subject-name">{subject.subject_name}</span>
        <span className="home-subject-code">{subject.subject_code}</span>
      </div>
      {pct !== null ? (
        <div className="home-subject-bar-track" aria-hidden="true">
          <div
            className="home-subject-bar-fill"
            style={{ '--bar-width': `${pct}%` } as CSSProperties}
          />
        </div>
      ) : (
        <div aria-hidden="true" />
      )}
      {hasTopicRatio ? (
        <span className="home-subject-topics">
          {completed}/{subject.topics_total} topics
        </span>
      ) : (
        <span className="home-subject-topics" aria-hidden="true" />
      )}
      <span className="home-subject-pct">{pct !== null ? `${pct}%` : '—'}</span>
    </Link>
  );
}
