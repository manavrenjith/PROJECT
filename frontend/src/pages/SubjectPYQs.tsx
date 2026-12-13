import { useState, useEffect, useMemo } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import Breadcrumb from '../components/Breadcrumb';
import Chip from '../components/Chip';
import LoadingState from '../components/LoadingState';
import EmptyState from '../components/EmptyState';
import { api } from '../services/api';
import type { AcademicSubject, AcademicDocument } from '../types';
import {
  parsePaperMetadata,
  viewPaper,
  downloadPaper,
  type ParsedPaper,
} from './pyqUtils';

export default function SubjectPYQs() {
  const { subjectId } = useParams<{ subjectId: string }>();
  const navigate = useNavigate();

  const [loading, setLoading] = useState(true);
  const [subject, setSubject] = useState<AcademicSubject | null>(null);
  const [papers, setPapers] = useState<ParsedPaper[]>([]);
  const [selectedYear, setSelectedYear] = useState<number | 'ALL'>('ALL');
  const [selectedExamType, setSelectedExamType] = useState<string>('ALL');

  useEffect(() => {
    if (subjectId) {
      loadSubjectData(subjectId);
    }
  }, [subjectId]);

  async function loadSubjectData(id: string) {
    setLoading(true);
    try {
      // 1. Fetch Subject details and PYQ documents concurrently
      const [subData, docsRes] = await Promise.all([
        api.academic.getSubject(id).catch(() => null),
        api.academic.getDocuments({ subject_id: id, document_type: 'pyq' }).catch(() => ({ items: [], total: 0 })),
      ]);

      if (subData) {
        setSubject(subData);
      }

      const rawDocs: AcademicDocument[] = docsRes.items || [];
      const parsed = rawDocs.map(parsePaperMetadata);
      setPapers(parsed);

      // If subject was not found by getSubject, construct from document metadata
      if (!subData && parsed.length > 0) {
        const docRef = parsed[0];
        setSubject({
          id,
          branch: 'CSE',
          semester: 'S7',
          code: docRef.subject_code || 'KTU',
          name: docRef.subject_name || 'Subject Question Papers',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          document_count: parsed.length,
        });
      }
    } catch (err) {
      console.error('Failed to load subject PYQs:', err);
    } finally {
      setLoading(false);
    }
  }

  // Extract only years that ACTUALLY exist in the subject's PYQ data (never hardcoded)
  const availableYears = useMemo(() => {
    const yearsSet = new Set<number>();
    for (const p of papers) {
      if (typeof p.year === 'number' && !isNaN(p.year)) {
        yearsSet.add(p.year);
      }
    }
    return Array.from(yearsSet).sort((a, b) => b - a);
  }, [papers]);

  // Extract available exam types that actually exist in this subject's papers
  const availableExamTypes = useMemo(() => {
    const typesSet = new Set<string>();
    for (const p of papers) {
      if (p.examType) {
        typesSet.add(p.examType);
      }
    }
    return Array.from(typesSet);
  }, [papers]);

  // Filter papers based on user selections
  const filteredPapers = useMemo(() => {
    return papers.filter((p) => {
      const matchYear = selectedYear === 'ALL' || p.year === selectedYear;
      const matchExam = selectedExamType === 'ALL' || p.examType === selectedExamType;
      return matchYear && matchExam;
    });
  }, [papers, selectedYear, selectedExamType]);

  // Group filtered papers by examination year
  const groupedByYear = useMemo(() => {
    const map = new Map<number | 'General', ParsedPaper[]>();

    for (const p of filteredPapers) {
      const key = p.year ?? 'General';
      if (!map.has(key)) {
        map.set(key, []);
      }
      map.get(key)!.push(p);
    }

    // Convert map to sorted array
    const sortedGroups: Array<{ yearKey: number | 'General'; yearLabel: string; items: ParsedPaper[] }> = [];

    // Sort numeric years descending
    const numericKeys = Array.from(map.keys()).filter((k): k is number => typeof k === 'number').sort((a, b) => b - a);
    for (const yr of numericKeys) {
      sortedGroups.push({
        yearKey: yr,
        yearLabel: `${yr} University Examinations`,
        items: map.get(yr) || [],
      });
    }

    if (map.has('General')) {
      sortedGroups.push({
        yearKey: 'General',
        yearLabel: 'University Examinations',
        items: map.get('General') || [],
      });
    }

    return sortedGroups;
  }, [filteredPapers]);

  return (
    <Page>
      <Breadcrumb
        items={[
          { label: 'PYQs', to: '/pyqs' },
          { label: subject?.code || 'Subject' },
        ]}
      />

      {/* Main Subject Header */}
      {loading ? (
        <LoadingState message="Loading Subject Examination Papers..." subtext="Accessing indexed PDFs" />
      ) : (
        <>
          <PageHeader
            title={subject?.name || 'Subject Question Papers'}
            description="KTU 2019 scheme · Regular and supplementary papers"
            actions={
              <Chip>
                {filteredPapers.length} {filteredPapers.length === 1 ? 'paper' : 'papers'}
              </Chip>
            }
          />

          {/* Filter Bar: Only show when papers exist for the subject */}
          {papers.length > 0 && (
            <div className="pyq-filter-section">
              {/* Year Filter */}
              {availableYears.length > 0 && (
                <div className="pyq-filter-group">
                  <span className="pyq-filter-label">FILTER BY EXAMINATION YEAR:</span>
                  <div className="pyq-filter-chips">
                    <button
                      className={`pyq-filter-chip ${selectedYear === 'ALL' ? 'active' : ''}`}
                      onClick={() => setSelectedYear('ALL')}
                    >
                      All Years
                    </button>
                    {availableYears.map((yr) => (
                      <button
                        key={yr}
                        className={`pyq-filter-chip ${selectedYear === yr ? 'active' : ''}`}
                        onClick={() => setSelectedYear(yr)}
                      >
                        {yr}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Exam Type Filter: Strictly All Exam Types, Regular Examination, Supplementary Examination */}
              <div className="pyq-filter-group" style={{ marginTop: 14 }}>
                <span className="pyq-filter-label">EXAMINATION TYPE:</span>
                <div className="pyq-filter-chips">
                  <button
                    className={`pyq-filter-chip ${selectedExamType === 'ALL' ? 'active' : ''}`}
                    onClick={() => setSelectedExamType('ALL')}
                  >
                    All Exam Types
                  </button>

                  <button
                    className={`pyq-filter-chip ${selectedExamType === 'Regular Examination' ? 'active' : ''}`}
                    onClick={() => setSelectedExamType('Regular Examination')}
                  >
                    Regular Examination
                  </button>

                  <button
                    className={`pyq-filter-chip ${selectedExamType === 'Supplementary Examination' ? 'active' : ''}`}
                    onClick={() => setSelectedExamType('Supplementary Examination')}
                  >
                    Supplementary Examination
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Results Area */}
          <div className="pyq-results-container">
            {papers.length === 0 ? (
              /* Empty state: Subject has no PYQs uploaded */
              <EmptyState
                icon="file"
                title="No question papers available yet."
                description="Question papers for this subject have not been uploaded to the KTU repository yet. You can still practice using AI exam simulations!"
                actionText="Generate AI Exam Practice"
                actionTo={subject?.id ? `/practice?subject=${subject.id}&mode=PYQ_PRACTICE` : '/practice'}
              />
            ) : filteredPapers.length === 0 ? (
              /* Empty state: Filters produced 0 results */
              <div className="pyq-empty-filter-state">
                <div className="pyq-empty-icon">
                  <Icon name="search" size={24} />
                </div>
                <h3>
                  {selectedYear !== 'ALL' && selectedExamType !== 'ALL'
                    ? 'No question papers found for this year and exam type.'
                    : selectedYear !== 'ALL'
                    ? 'No question papers found for this year.'
                    : 'No question papers found for this examination type.'}
                </h3>
                <p>Try resetting the year or examination type filters to see all available papers.</p>
                <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 14 }}>
                  {selectedYear !== 'ALL' && (
                    <button
                      className="primary-btn"
                      onClick={() => setSelectedYear('ALL')}
                      style={{ fontSize: 12, padding: '7px 14px' }}
                    >
                      Show All Years
                    </button>
                  )}
                  {selectedExamType !== 'ALL' && (
                    <button
                      className="outline-btn"
                      onClick={() => setSelectedExamType('ALL')}
                      style={{ fontSize: 12, padding: '7px 14px' }}
                    >
                      Show All Exam Types
                    </button>
                  )}
                </div>
              </div>
            ) : (
              /* Year-Grouped Results */
              <div className="pyq-year-groups">
                {groupedByYear.map((group) => (
                  <div key={String(group.yearKey)} className="pyq-year-group-card">
                    {/* Year Group Header */}
                    <div className="pyq-year-group-header">
                      <div className="pyq-year-group-title">
                        <Icon name="calendar" size={17} className="pyq-calendar-icon" />
                        <span>{group.yearLabel}</span>
                      </div>
                      <div className="pyq-year-session-count">
                        {group.items.length} session{group.items.length !== 1 ? 's' : ''}
                      </div>
                    </div>

                    {/* Paper Rows inside Year Group */}
                    <div className="pyq-papers-list">
                      {group.items.map((paper) => {
                        const isRegular = paper.examType === 'Regular Examination';
                        const isSuppl = paper.examType === 'Supplementary Examination';

                        return (
                          <div key={paper.id} className="pyq-paper-item-row">
                            <div className="pyq-paper-info">
                              {/* Exam Type Badge */}
                              <div className="pyq-paper-type-row">
                                <span
                                  className={`pyq-exam-type-badge ${
                                    isRegular ? 'regular' : isSuppl ? 'supplementary' : 'general'
                                  }`}
                                >
                                  {paper.displayExamType}
                                </span>
                              </div>

                              {/* Real Document Title */}
                              <h4 className="pyq-paper-title">{paper.title}</h4>

                              {/* Exam Parameters & Scheme */}
                              <div className="pyq-paper-metadata-line">
                                <span>Max Marks: 100</span>
                                <span className="pyq-meta-dot">·</span>
                                <span>Duration: 3 Hours</span>
                                <span className="pyq-meta-dot">·</span>
                                <span>Scheme: KTU 2019</span>
                              </div>
                            </div>

                            {/* Action Buttons: View and Download */}
                            <div className="pyq-paper-actions">
                              <button
                                onClick={() => viewPaper(paper.file_url)}
                                className="pyq-action-btn view"
                                title="View original question paper in browser"
                                aria-label={`View PDF for ${paper.title}`}
                              >
                                <Icon name="file" size={14} />
                                <span>View</span>
                              </button>

                              <button
                                onClick={() => downloadPaper(paper.file_url, paper.file_name)}
                                className="pyq-action-btn download"
                                title="Download question paper PDF"
                                aria-label={`Download PDF for ${paper.title}`}
                              >
                                <Icon name="download" size={14} />
                                <span>Download</span>
                              </button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </Page>
  );
}
