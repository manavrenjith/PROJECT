import { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import SubjectCard, { type SubjectCardData } from '../components/SubjectCard';
import { api, apiCache } from '../services/api';
import {
  isDevDemoMode,
  getDevDemoData,
  isDevDemoEmptyState,
  isDevDemoLoadingState,
  isDevDemoErrorState,
} from '../mocks/demoDashboard';
import type { SubjectProgressItem, AcademicSubject } from '../types';

const SEMESTER_OPTIONS = [
  'S1 CSE',
  'S2 CSE',
  'S3 CSE',
  'S4 CSE',
  'S5 CSE',
  'S6 CSE',
  'S7 CSE',
  'S8 CSE',
];

function formatSemesterNumber(semester: string): string {
  const match = (semester || '').match(/(\d+)/);
  return match ? `Semester ${match[1]}` : semester || 'Semester 7';
}

export default function Subjects() {
  const { semester, setSemester } = useApp();
  const demoLoading = import.meta.env.DEV && isDevDemoLoadingState();
  const demoError = import.meta.env.DEV && isDevDemoErrorState();
  const demoEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const demoData = useMemo(
    () => (import.meta.env.DEV && isDevDemoMode() ? getDevDemoData() : null),
    []
  );

  const parts = (semester || 'S7 CSE').split(' ');
  const semFilter = parts[0] || 'S7';
  const branchFilter = parts[1] || 'CSE';
  const queryKey = `?branch=${branchFilter}&semester=${semFilter}`;
  const initialCache = apiCache.peek<{ items: AcademicSubject[]; total: number }>(
    `academic_subjects_${queryKey}`
  );

  const [subjects, setSubjects] = useState<SubjectCardData[]>(() => {
    if (demoLoading || demoError || demoEmpty) return [];
    if (demoData) {
      return demoData.subjects.map((s) => ({
        id: s.subject_id,
        code: s.subject_code,
        name: s.subject_name,
        status: s.status,
        topicsStudied: s.topics_studied,
        topicsCovered: s.topics_covered,
        topicsTotal: s.topics_total,
        topicCoverage: s.topic_coverage,
        masteryPercentage: s.mastery_percentage,
        nextTopic: demoData.nextTopicBySubjectId[s.subject_id],
      }));
    }
    if (!initialCache?.items) return [];
    return initialCache.items.map((s) => ({
      id: s.id,
      code: s.code,
      name: s.name,
      status: 'AVAILABLE',
      documentCount: s.document_count,
    }));
  });
  const [loading, setLoading] = useState(demoLoading || (!demoError && !demoEmpty && !demoData && !initialCache));
  const [error, setError] = useState<string | null>(
    demoError ? "Couldn't load subjects." : null
  );

  useEffect(() => {
    if (demoLoading) {
      setLoading(true);
      setError(null);
      return;
    }
    if (demoError) {
      setLoading(false);
      setError("Couldn't load subjects.");
      return;
    }
    if (demoEmpty) {
      setSubjects([]);
      setLoading(false);
      setError(null);
      return;
    }
    if (demoData) {
      setSubjects(
        demoData.subjects.map((s) => ({
          id: s.subject_id,
          code: s.subject_code,
          name: s.subject_name,
          status: s.status,
          topicsStudied: s.topics_studied,
          topicsCovered: s.topics_covered,
          topicsTotal: s.topics_total,
          topicCoverage: s.topic_coverage,
          masteryPercentage: s.mastery_percentage,
          nextTopic: demoData.nextTopicBySubjectId[s.subject_id],
        }))
      );
      setLoading(false);
      setError(null);
      return;
    }
    loadSubjects();
  }, [semester, demoData]);

  async function loadSubjects() {
    if (!apiCache.peek(`academic_subjects_${queryKey}`)) {
      setLoading(true);
    }
    setError(null);
    try {
      const acadRes = await api.academic.getSubjects({
        semester: semFilter,
        branch: branchFilter,
      });
      const academicList = acadRes?.items || [];

      const seenIds = new Set<string>();
      const seenAcademicKeys = new Set<string>();
      const initialCards: SubjectCardData[] = [];

      for (const s of academicList) {
        const academicKey = `${(s.branch || '').toUpperCase()}-${(s.semester || '').toUpperCase()}-${s.code.trim().toUpperCase()}`;
        if (seenIds.has(s.id) || seenAcademicKeys.has(academicKey)) {
          continue;
        }
        seenIds.add(s.id);
        seenAcademicKeys.add(academicKey);

        initialCards.push({
          id: s.id,
          code: s.code,
          name: s.name,
          status: 'AVAILABLE',
          documentCount: s.document_count,
        });
      }

      setSubjects(initialCards);
      setLoading(false);

      api.progress
        .subjects()
        .then((progRes) => {
          if (!progRes?.items) return;
          const progressMap = new Map<string, SubjectProgressItem>();
          for (const item of progRes.items) {
            progressMap.set(item.subject_id, item);
            progressMap.set(item.subject_code, item);
          }

          setSubjects((prev) =>
            prev.map((card) => {
              const prog = progressMap.get(card.id) || progressMap.get(card.code);
              if (!prog) return card;
              return {
                ...card,
                status: prog.status || card.status,
                topicsStudied: prog.topics_studied,
                topicsCovered: prog.topics_covered,
                topicsTotal: prog.topics_total,
                topicCoverage: prog.topic_coverage,
                masteryPercentage: prog.mastery_percentage,
                tasksCompleted: prog.tasks_completed,
                quizzesCompleted: prog.quizzes_completed,
                averageQuizPercentage: prog.average_quiz_percentage,
                weak: (prog.weak_topic_count ?? 0) > 0,
              };
            })
          );
        })
        .catch(() => {
          // Optional metadata error is non-fatal
        });
    } catch (err: any) {
      setError(err?.message || "Can't reach the KTU AI server. Check your connection.");
      setLoading(false);
    }
  }

  const options = SEMESTER_OPTIONS.includes(semester)
    ? SEMESTER_OPTIONS
    : [semester, ...SEMESTER_OPTIONS];

  return (
    <div className="home-page">
      <header className="subjects-page-header">
        <div>
          <span className="home-eyebrow">Subjects</span>
          <h1>{formatSemesterNumber(semester)}</h1>
        </div>
        <select
          className="subjects-semester-select"
          aria-label="Select semester"
          value={semester}
          onChange={(e) => setSemester(e.target.value)}
        >
          {options.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      </header>

      {error && (
        <div className="home-error-banner" role="alert">
          <div className="home-error-msg">
            <Icon name="alert" size={18} />
            <span>{error}</span>
          </div>
          <button type="button" className="outline-btn" onClick={loadSubjects}>
            Try again
          </button>
        </div>
      )}

      {loading ? (
        <div className="subjects-paper-grid">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="subject-paper-card">
              <div className="skeleton-block" style={{ width: 64, height: 12 }} />
              <div className="skeleton-block" style={{ width: '75%', height: 22 }} />
              <div className="skeleton-block" style={{ width: '100%', height: 6 }} />
              <div className="skeleton-block" style={{ width: 120, height: 13 }} />
            </div>
          ))}
        </div>
      ) : subjects.length > 0 ? (
        <div className="subjects-paper-grid">
          {subjects.map((s) => (
            <SubjectCard key={s.id} subject={s} />
          ))}
        </div>
      ) : (
        <div className="home-empty-box">
          <p>No subjects are listed for {semester} yet.</p>
          <Link to="/settings" className="outline-btn">
            Change semester
          </Link>
        </div>
      )}
    </div>
  );
}
