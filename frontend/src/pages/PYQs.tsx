import { useState, useEffect, useMemo } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import Breadcrumb from '../components/Breadcrumb';
import Chip from '../components/Chip';
import LoadingState from '../components/LoadingState';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import { api } from '../services/api';
import { isDevDemoEmptyState } from '../mocks/demoDashboard';
import type { AcademicDocument, AcademicSubject } from '../types';
import {
  parsePaperMetadata,
  computeYearRange,
  computeExamAvailabilityText,
  type ParsedPaper,
} from './pyqUtils';

interface SubjectWithPYQ {
  id: string;
  code: string;
  name: string;
  semester: string;
  branch?: string;
  papers: ParsedPaper[];
  paperCount: number;
  yearRange: string;
  availabilityText: string;
  codeBadge: string;
}

export default function PYQs() {
  const navigate = useNavigate();
  const { semester: userSemester } = useApp();

  const demoEmpty = import.meta.env.DEV && isDevDemoEmptyState();
  const [loading, setLoading] = useState(!demoEmpty);
  const [error, setError] = useState<string | null>(null);
  const [subjectsWithPyqs, setSubjectsWithPyqs] = useState<SubjectWithPYQ[]>([]);
  const [allPapers, setAllPapers] = useState<ParsedPaper[]>([]);
  const [search, setSearch] = useState('');
  const [isNarrowSearch, setIsNarrowSearch] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 640 : false
  );

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 639px)');
    const onChange = (e: MediaQueryListEvent) => setIsNarrowSearch(e.matches);
    setIsNarrowSearch(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    if (demoEmpty) {
      setLoading(false);
      setAllPapers([]);
      setSubjectsWithPyqs([]);
      return;
    }
    loadData();
  }, [demoEmpty]);

  async function loadData() {
    setLoading(true);
    setError(null);
    try {
      // 1. Fetch PYQ documents and student subjects concurrently
      const [docsRes, subsRes] = await Promise.all([
        api.academic.getDocuments({ document_type: 'pyq' }),
        api.academic.getSubjects().catch(() => ({ items: [], total: 0 })),
      ]);
      const rawDocs: AcademicDocument[] = docsRes.items || [];
      const parsedDocs = rawDocs.map(parsePaperMetadata);
      setAllPapers(parsedDocs);

      const loadedSubjects: AcademicSubject[] = subsRes.items || [];

      // 3. Collect subjects that have PYQs but might not be in loadedSubjects
      const subjectMap = new Map<string, { id: string; code: string; name: string; semester: string; branch?: string }>();

      for (const s of loadedSubjects) {
        subjectMap.set(s.id, {
          id: s.id,
          code: s.code,
          name: s.name,
          semester: s.semester,
          branch: s.branch,
        });
      }

      // Group papers by subject_id
      const papersBySubject = new Map<string, ParsedPaper[]>();
      const missingSubjectIds = new Set<string>();

      for (const p of parsedDocs) {
        if (!papersBySubject.has(p.subject_id)) {
          papersBySubject.set(p.subject_id, []);
        }
        papersBySubject.get(p.subject_id)!.push(p);

        if (!subjectMap.has(p.subject_id)) {
          missingSubjectIds.add(p.subject_id);
        }
      }

      // Fetch missing subject details if any
      if (missingSubjectIds.size > 0) {
        await Promise.allSettled(
          Array.from(missingSubjectIds).map(async (subId) => {
            try {
              const subDetail = await api.academic.getSubject(subId);
              if (subDetail) {
                subjectMap.set(subDetail.id, {
                  id: subDetail.id,
                  code: subDetail.code,
                  name: subDetail.name,
                  semester: subDetail.semester,
                  branch: subDetail.branch,
                });
              }
            } catch {
              // Fallback to paper's embedded subject_code / name
              const docRef = papersBySubject.get(subId)?.[0];
              if (docRef) {
                subjectMap.set(subId, {
                  id: subId,
                  code: docRef.subject_code || 'KTU',
                  name: docRef.subject_name || 'Subject',
                  semester: 'S7',
                });
              }
            }
          })
        );
      }

      // Build structured SubjectWithPYQ list with defensive deduplication
      const combined: SubjectWithPYQ[] = [];
      const seenAcademicKeys = new Set<string>();

      for (const [id, s] of subjectMap.entries()) {
        const academicKey = `${(s.branch || '').toUpperCase()}-${(s.semester || '').toUpperCase()}-${s.code.trim().toUpperCase()}`;
        if (seenAcademicKeys.has(academicKey)) {
          continue;
        }
        seenAcademicKeys.add(academicKey);

        const subPapers = papersBySubject.get(id) || [];
        const codePrefix = s.code.match(/^[A-Za-z]{2,4}/)?.[0]?.toUpperCase() || s.code.slice(0, 3).toUpperCase();

        combined.push({
          id,
          code: s.code,
          name: s.name,
          semester: s.semester || 'S7',
          branch: s.branch,
          papers: subPapers,
          paperCount: subPapers.length,
          yearRange: computeYearRange(subPapers),
          availabilityText: computeExamAvailabilityText(subPapers),
          codeBadge: codePrefix,
        });
      }

      setSubjectsWithPyqs(combined);
    } catch (err) {
      console.error('Failed to load PYQ data:', err);
      setError("Couldn't load previous year papers.");
    } finally {
      setLoading(false);
    }
  }

  // Calculate dynamic header statistics from real available papers
  const headerStats = useMemo(() => {
    const totalCount = allPapers.length;
    if (totalCount === 0) return '0 Papers';
    const range = computeYearRange(allPapers);
    if (!range) return `${totalCount} Paper${totalCount !== 1 ? 's' : ''}`;
    return `${totalCount} Paper${totalCount !== 1 ? 's' : ''} · ${range}`;
  }, [allPapers]);

  // Normalize student semester (e.g. "S7 CSE" -> "S7")
  const activeSem = useMemo(() => {
    const match = userSemester?.match(/S[1-8]/i);
    return match ? match[0].toUpperCase() : 'S7';
  }, [userSemester]);

  // Filter and sort subjects
  const filteredSubjects = useMemo(() => {
    const query = search.trim().toLowerCase();

    return subjectsWithPyqs
      .filter((s) => {
        if (!query) return true;
        return (
          s.name.toLowerCase().includes(query) ||
          s.code.toLowerCase().includes(query) ||
          s.codeBadge.toLowerCase().includes(query)
        );
      })
      .sort((a, b) => {
        // Prioritize student's active semester first
        const aIsActive = a.semester.toUpperCase() === activeSem;
        const bIsActive = b.semester.toUpperCase() === activeSem;

        if (aIsActive && !bIsActive) return -1;
        if (!aIsActive && bIsActive) return 1;

        // Next prioritize subjects that actually have question papers
        if (a.paperCount > 0 && b.paperCount === 0) return -1;
        if (a.paperCount === 0 && b.paperCount > 0) return 1;

        // Then sort alphabetically by subject code
        return a.code.localeCompare(b.code);
      });
  }, [subjectsWithPyqs, search, activeSem]);

  return (
    <Page>
      <Breadcrumb items={[{ label: 'Home', to: '/' }, { label: 'PYQs' }]} />
      <PageHeader
        title="Previous Year Question Papers"
        description="KTU 2019 scheme · Regular and supplementary papers"
        actions={allPapers.length > 0 ? <Chip>{headerStats}</Chip> : undefined}
      />

      {error ? (
        <ErrorState thing="previous year papers" onRetry={loadData} />
      ) : (
        <>
          {/* Search Bar */}
          <div className="pyq-search-container">
            <div className="pyq-search-box">
              <Icon name="search" size={18} className="pyq-search-icon" />
              <input
                id="pyq-subject-search-input"
                type="text"
                placeholder={
                  isNarrowSearch
                    ? 'Search by subject or code'
                    : 'Search subjects by name or code (e.g., CST401, Artificial Intelligence)...'
                }
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pyq-search-input"
              />
              {search && (
                <button
                  onClick={() => setSearch('')}
                  className="pyq-search-clear"
                  aria-label="Clear search"
                >
                  <Icon name="close" size={16} />
                </button>
              )}
            </div>
          </div>

          {/* Subject Cards Grid */}
          {loading ? (
            <LoadingState message="Loading KTU Question Papers..." subtext="Accessing verified repository papers" />
          ) : filteredSubjects.length > 0 ? (
        <div className="pyq-subject-grid">
          {filteredSubjects.map((sub) => {
            const hasPapers = sub.paperCount > 0;

            return (
              <div
                key={sub.id}
                className="pyq-subject-card"
                onClick={() => navigate(`/pyqs/${sub.id}`)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    navigate(`/pyqs/${sub.id}`);
                  }
                }}
              >
                {/* Header Row: Subject Code Badge */}
                <div className="pyq-card-top">
                  <span className="pyq-card-code-badge">{sub.codeBadge}</span>
                  {sub.semester.toUpperCase() === activeSem && (
                    <span className="pyq-card-active-sem-tag">Current Semester</span>
                  )}
                </div>

                {/* Subject Details */}
                <div className="pyq-card-body">
                  <h3 className="pyq-card-subject-name">{sub.name}</h3>
                  <div className="pyq-card-subject-meta">
                    <span>{sub.code}</span>
                    <span className="pyq-meta-dot">·</span>
                    <span>Semester {sub.semester}</span>
                  </div>
                </div>

                {/* Question Paper Count & Year Range Badge */}
                <div className="pyq-card-stats-box">
                  {hasPapers ? (
                    <>
                      <div className="pyq-card-paper-count">
                        <Icon name="file" size={14} />
                        <span>
                          {sub.paperCount} Question Paper{sub.paperCount !== 1 ? 's' : ''}{' '}
                          {sub.yearRange ? `(${sub.yearRange})` : ''}
                        </span>
                      </div>
                      <div className="pyq-card-availability">{sub.availabilityText}</div>
                    </>
                  ) : (
                    <>
                      <div className="pyq-card-paper-count empty">
                        <span>No question papers available yet.</span>
                      </div>
                      <div className="pyq-card-availability muted">
                        Curriculum syllabus indexed · Papers pending
                      </div>
                    </>
                  )}
                </div>

                {/* Card Action Link */}
                <div className="pyq-card-action">
                  <span className="pyq-action-text">Browse Papers</span>
                  <Icon name="chevronRight" size={16} className="pyq-action-icon" />
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState
          icon={search ? 'search' : 'pyqs'}
          title={search ? 'No matching subjects' : 'No papers available yet'}
          description={
            search
              ? `No subjects match "${search}".`
              : "Previous year question papers haven't been added yet."
          }
          actionText={search ? 'Clear search' : undefined}
          onAction={search ? () => setSearch('') : undefined}
        />
      )}
        </>
      )}
    </Page>
  );
}
