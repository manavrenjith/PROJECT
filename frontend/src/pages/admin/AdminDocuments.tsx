import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api } from '../../services/api';
import { Icon } from '../../components/Icons';
import type {
  AcademicDocument,
  AcademicSubject,
  DocumentQualityResponse,
  DocumentReadinessStatus,
  QdrantConsistencyResponse,
} from '../../types';

export default function AdminDocuments() {
  const navigate = useNavigate();
  const location = useLocation();

  const [documents, setDocuments] = useState<AcademicDocument[]>([]);
  const [subjects, setSubjects] = useState<AcademicSubject[]>([]);
  const [initialLoading, setInitialLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [selectedSubjectId, setSelectedSubjectId] = useState<string>('ALL');
  const [selectedType, setSelectedType] = useState<string>('ALL');
  const [selectedQuality, setSelectedQuality] = useState<string>(() => {
    const params = new URLSearchParams(window.location.search);
    const qParam = params.get('quality');
    return qParam && qParam.toLowerCase() === 'issues' ? 'ISSUES' : 'ALL';
  });
  const [error, setError] = useState<string | null>(null);

  // Processing State
  const [processingIds, setProcessingIds] = useState<Set<string>>(new Set());

  // Tracking refs to separate initial load from background refresh & eliminate race conditions
  const hasLoadedOnceRef = useRef(false);
  const fetchCountRef = useRef(0);
  const isFetchingRef = useRef(false);

  // Upload Modal State
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadSubjectId, setUploadSubjectId] = useState('');
  const [uploadTitle, setUploadTitle] = useState('');
  const [uploadType, setUploadType] = useState<'notes' | 'syllabus' | 'pyq'>('notes');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Quality Inspection Modal State (Phase 7A)
  const [inspectDocId, setInspectDocId] = useState<string | null>(null);
  const [qualityData, setQualityData] = useState<DocumentQualityResponse | null>(null);
  const [qualityLoading, setQualityLoading] = useState(false);
  const [qualityError, setQualityError] = useState<string | null>(null);
  const [consistencyData, setConsistencyData] = useState<QdrantConsistencyResponse | null>(null);
  const [consistencyLoading, setConsistencyLoading] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);

  // Load subjects once on initial mount
  useEffect(() => {
    let mounted = true;
    api.admin
      .getSubjects()
      .then((subRes) => {
        if (!mounted) return;
        setSubjects(subRes.items);
        if (subRes.items.length > 0) {
          setUploadSubjectId((prev) => prev || subRes.items[0].id);
        }
      })
      .catch((err) => {
        console.error('Failed to load academic subjects:', err);
      });
    return () => {
      mounted = false;
    };
  }, []);

  // Handle URL query parameter ?quality=issues if navigating while mounted
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const qParam = params.get('quality');
    if (qParam && qParam.toLowerCase() === 'issues') {
      setSelectedQuality((prev) => (prev !== 'ISSUES' ? 'ISSUES' : prev));
    }
  }, [location.search]);

  const fetchDocuments = useCallback(
    async (isBackground = false) => {
      // Deduplicate overlapping background refreshes
      if (isBackground && isFetchingRef.current) {
        return;
      }

      const currentFetchId = ++fetchCountRef.current;
      isFetchingRef.current = true;

      // Only enter full initialLoading if documents have never been loaded
      if (!hasLoadedOnceRef.current) {
        setInitialLoading(true);
      } else {
        setIsRefreshing(true);
      }
      setError(null);

      try {
        const docRes = await api.admin.getDocuments({
          subject_id: selectedSubjectId === 'ALL' ? undefined : selectedSubjectId,
          document_type: selectedType === 'ALL' ? undefined : selectedType,
          quality_status: selectedQuality === 'ALL' ? undefined : selectedQuality,
        });

        // Ensure we only commit if this request is still the most recent
        if (currentFetchId === fetchCountRef.current) {
          setDocuments(docRes.items);
          hasLoadedOnceRef.current = true;
        }
      } catch (err) {
        if (currentFetchId === fetchCountRef.current) {
          setError(err instanceof Error ? err.message : 'Failed to fetch academic documents');
        }
      } finally {
        if (currentFetchId === fetchCountRef.current) {
          setInitialLoading(false);
          setIsRefreshing(false);
          isFetchingRef.current = false;
        }
      }
    },
    [selectedSubjectId, selectedType, selectedQuality]
  );

  useEffect(() => {
    fetchDocuments(!hasLoadedOnceRef.current ? false : true);
  }, [fetchDocuments]);

  // Periodic polling ONLY for documents currently in active PROCESSING status
  useEffect(() => {
    // Only poll documents actively undergoing processing
    const processingDocIds = documents
      .filter((d) => d.processing_status === 'PROCESSING' || processingIds.has(d.id))
      .map((d) => d.id);

    // If no documents are processing, DO NOT create an interval
    if (processingDocIds.length === 0) return;

    let isPolling = false;
    const interval = setInterval(async () => {
      if (isPolling) return; // In-flight protection for polling ticks
      isPolling = true;

      try {
        let anyCompleted = false;
        const statusUpdates: Record<string, string> = {};

        await Promise.all(
          processingDocIds.map(async (docId) => {
            try {
              const statusRes = await api.admin.getProcessingStatus(docId);
              statusUpdates[docId] = statusRes.status;
              if (statusRes.status !== 'PROCESSING') {
                anyCompleted = true;
                setProcessingIds((prev) => {
                  const next = new Set(prev);
                  next.delete(docId);
                  return next;
                });
              }
            } catch {
              // Ignore polling errors
            }
          })
        );

        // Update local document processing statuses in-place without blanking the screen
        setDocuments((prevDocs) =>
          prevDocs.map((doc) => {
            if (statusUpdates[doc.id] && statusUpdates[doc.id] !== doc.processing_status) {
              return {
                ...doc,
                processing_status: statusUpdates[doc.id],
              };
            }
            return doc;
          })
        );

        // If any document finished processing, do a silent background refresh to update chunk count and quality
        if (anyCompleted) {
          fetchDocuments(true);
        }
      } finally {
        isPolling = false;
      }
    }, 3000);

    return () => clearInterval(interval);
  }, [documents, processingIds, fetchDocuments]);

  const handleReprocess = async (docId: string) => {
    try {
      setReprocessing(true);
      setProcessingIds((prev) => new Set(prev).add(docId));
      setDocuments((prev) =>
        prev.map((d) => (d.id === docId ? { ...d, processing_status: 'PROCESSING' } : d))
      );
      await api.admin.reprocessDocument(docId);
      if (inspectDocId === docId) {
        // Refresh inspection data
        openInspectionModal(docId);
      }
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Reprocessing request failed');
      setProcessingIds((prev) => {
        const next = new Set(prev);
        next.delete(docId);
        return next;
      });
      fetchDocuments(true);
    } finally {
      setReprocessing(false);
    }
  };

  const openInspectionModal = async (docId: string) => {
    setInspectDocId(docId);
    setQualityLoading(true);
    setQualityError(null);
    setConsistencyData(null);
    try {
      const q = await api.admin.getDocumentQuality(docId, true);
      setQualityData(q);
    } catch (err) {
      setQualityError(err instanceof Error ? err.message : 'Failed to inspect document quality');
    } finally {
      setQualityLoading(false);
    }
  };

  const handleCheckConsistency = async (docId: string) => {
    setConsistencyLoading(true);
    try {
      const c = await api.admin.checkDocumentConsistency(docId);
      setConsistencyData(c);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Vector consistency check failed');
    } finally {
      setConsistencyLoading(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setUploadError(null);
    const file = e.target.files?.[0];
    if (!file) return;

    const lower = file.name.toLowerCase();
    if (!lower.endsWith('.pdf') && !lower.endsWith('.pptx')) {
      setUploadError('Only PDF and PPTX files (.pdf, .pptx) are allowed.');
      setSelectedFile(null);
      return;
    }

    if (file.size > 50 * 1024 * 1024) {
      setUploadError('File exceeds 50 MB limit.');
      setSelectedFile(null);
      return;
    }

    setSelectedFile(file);
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!uploadSubjectId) {
      setUploadError('Please select a subject.');
      return;
    }
    if (!uploadTitle.trim()) {
      setUploadError('Document title is required.');
      return;
    }
    if (!selectedFile) {
      setUploadError('Please choose a valid PDF or PPTX file to upload.');
      return;
    }

    setUploading(true);
    setUploadError(null);

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);
      formData.append('subject_id', uploadSubjectId);
      formData.append('title', uploadTitle.trim());
      formData.append('document_type', uploadType);

      await api.admin.uploadDocument(formData);
      setUploadOpen(false);
      setSelectedFile(null);
      setUploadTitle('');
      await fetchDocuments(true);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (id: string, title: string) => {
    if (!window.confirm(`Permanently delete document "${title}" from cloud storage, PostgreSQL, and Qdrant?`)) {
      return;
    }
    try {
      await api.admin.deleteDocument(id);
      setDocuments((prev) => prev.filter((d) => d.id !== id));
      await fetchDocuments(true);
    } catch (err) {
      alert(err instanceof Error ? err.message : 'Failed to delete document');
    }
  };

  const getTypeBadgeStyle = (type: string) => {
    switch (type.toLowerCase()) {
      case 'notes':
        return { background: 'var(--accent-subtle)', color: 'var(--accent)' };
      case 'syllabus':
        return { background: 'var(--green-subtle)', color: 'var(--green)' };
      case 'pyq':
        return { background: 'var(--warning-subtle)', color: 'var(--warning)' };
      default:
        return { background: 'var(--panel3)', color: 'var(--text)' };
    }
  };

  const getReadinessBadge = (status?: DocumentReadinessStatus | string) => {
    const s = (status || '').toUpperCase();
    switch (s) {
      case 'READY':
        return { background: 'var(--green-subtle)', color: 'var(--green)', label: 'READY' };
      case 'PROCESSING':
        return { background: 'var(--accent-subtle)', color: 'var(--accent)', label: 'PROCESSING' };
      case 'FAILED':
        return { background: 'var(--danger-subtle)', color: 'var(--danger)', label: 'FAILED' };
      case 'EMPTY':
        return { background: 'var(--surface)', color: 'var(--ink)', label: 'EMPTY' };
      case 'OUTDATED':
        return { background: 'var(--warning-subtle)', color: 'var(--warning)', label: 'OUTDATED' };
      case 'DUPLICATE_CANDIDATE':
        return { background: 'var(--warning-subtle)', color: 'var(--warning)', label: 'DUPLICATE' };
      default:
        return { background: 'var(--bg)', color: 'var(--muted)', label: s || 'UPLOADED' };
    }
  };

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>Academic Documents & Quality Control</h1>
          <p>Inspect document readiness, validate STAIR metadata, detect duplicates, and reprocess safely.</p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button className="outline-btn" onClick={() => navigate('/admin')}>
            <Icon name="chevronLeft" size={16} />
            <span>Dashboard</span>
          </button>
          <button className="primary-btn" onClick={() => setUploadOpen(true)}>
            <Icon name="file" size={16} />
            <span>Upload Document</span>
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: '12px 16px', background: 'var(--danger-subtle)', border: '1px solid var(--danger)', borderRadius: 12, color: 'var(--danger)', marginBottom: 20, fontSize: 13 }}>
          {error}
        </div>
      )}

      {/* Filter bar */}
      <div className="filterbar" style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'center', marginBottom: 20 }}>
        <select value={selectedSubjectId} onChange={(e) => setSelectedSubjectId(e.target.value)}>
          <option value="ALL">All Subjects</option>
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.code} - {s.name} ({s.semester})
            </option>
          ))}
        </select>
        <select value={selectedType} onChange={(e) => setSelectedType(e.target.value)}>
          <option value="ALL">All Document Types</option>
          <option value="notes">Lecture Notes</option>
          <option value="syllabus">Syllabus</option>
          <option value="pyq">Previous Question Papers (PYQ)</option>
        </select>
        <select value={selectedQuality} onChange={(e) => setSelectedQuality(e.target.value)}>
          <option value="ALL">All Readiness States</option>
          <option value="READY">Ready</option>
          <option value="PROCESSING">Processing</option>
          <option value="FAILED">Failed</option>
          <option value="EMPTY">Empty (0 chunks)</option>
          <option value="OUTDATED">Outdated Version</option>
          <option value="DUPLICATE_CANDIDATE">Duplicate Candidate</option>
          <option value="ISSUES">Needs Attention (Issues)</option>
        </select>
        {isRefreshing && (
          <span style={{ fontSize: 12, color: 'var(--muted)', display: 'inline-flex', alignItems: 'center', gap: 6, marginLeft: 4 }}>
            <span
              style={{
                display: 'inline-block',
                width: 7,
                height: 7,
                borderRadius: '50%',
                background: 'var(--accent)',
                boxShadow: '0 0 8px var(--blue)',
              }}
            />
            Updating...
          </span>
        )}
      </div>

      {/* Documents List */}
      {initialLoading ? (
        <div style={{ padding: 40, textAlign: 'center', color: 'var(--muted)', fontSize: 14 }}>Loading academic documents...</div>
      ) : documents.length === 0 ? (
        <div style={{ padding: 50, textAlign: 'center', background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 18 }}>
          <p style={{ margin: '0 0 14px', color: 'var(--muted)', fontSize: 14 }}>No academic documents found with current filters.</p>
          <button className="primary-btn" onClick={() => setUploadOpen(true)}>Upload First Document</button>
        </div>
      ) : (
        <div className="paper-list" style={{ opacity: isRefreshing ? 0.8 : 1, transition: 'opacity 0.2s ease' }}>
          {documents.map((doc) => {
            const badge = getTypeBadgeStyle(doc.document_type);
            const readinessBadge = getReadinessBadge(doc.readiness_status || doc.processing_status);
            const isProcessing = processingIds.has(doc.id) || doc.processing_status === 'PROCESSING';
            const issueCount = doc.issues?.length ?? 0;
            const latestVersion = doc.versions && doc.versions.length > 0
              ? Math.max(...doc.versions.map((v) => v.version_number))
              : 1;

            return (
              <div key={doc.id} className="paper-row" style={{ padding: '16px 20px', alignItems: 'center' }}>
                <div
                  className="paper-icon"
                  style={{ background: badge.background, color: badge.color, cursor: 'pointer' }}
                  onClick={() => openInspectionModal(doc.id)}
                  title="Click to inspect quality"
                >
                  <Icon name="file" size={18} />
                </div>
                <span style={{ cursor: 'pointer' }} onClick={() => openInspectionModal(doc.id)}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <b>{doc.title}</b>
                    <span style={{ fontSize: 11, padding: '1px 6px', background: 'var(--panel3)', borderRadius: 4, color: 'var(--muted)' }}>
                      v{latestVersion}
                    </span>
                  </div>
                  <small>
                    <span style={{ fontWeight: 600, color: 'var(--text)', marginRight: 6 }}>
                      {doc.subject_code ? `${doc.subject_code} · ${doc.subject_name}` : 'Unknown Subject'}
                    </span>
                    · {doc.chunk_count ?? 0} chunks ({doc.embedded_chunk_count ?? 0} embedded)
                    · Uploaded {new Date(doc.created_at).toLocaleDateString()}
                  </small>
                </span>

                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <span
                    style={{
                      padding: '4px 9px',
                      borderRadius: 999,
                      fontSize: 10,
                      fontWeight: 700,
                      textTransform: 'uppercase',
                      letterSpacing: 0.5,
                      ...badge,
                    }}
                  >
                    {doc.document_type}
                  </span>
                  <span
                    style={{
                      padding: '4px 9px',
                      borderRadius: 999,
                      fontSize: 10,
                      fontWeight: 700,
                      textTransform: 'uppercase',
                      letterSpacing: 0.5,
                      background: readinessBadge.background,
                      color: readinessBadge.color,
                    }}
                  >
                    {readinessBadge.label}
                  </span>
                  {issueCount > 0 && (
                    <span
                      style={{
                        padding: '4px 9px',
                        borderRadius: 999,
                        fontSize: 10,
                        fontWeight: 700,
                        background: 'var(--warning-subtle)',
                        color: 'var(--warning)',
                      }}
                      title={`${issueCount} quality issues detected`}
                    >
                      {issueCount} {issueCount === 1 ? 'ISSUE' : 'ISSUES'}
                    </span>
                  )}
                </div>

                <div style={{ display: 'flex', gap: 8, marginLeft: 16, alignItems: 'center' }}>
                  <button
                    className="outline-btn"
                    onClick={() => openInspectionModal(doc.id)}
                    style={{ padding: '6px 12px', fontSize: 12 }}
                  >
                    Inspect
                  </button>
                  <button
                    className="outline-btn"
                    onClick={() => handleReprocess(doc.id)}
                    disabled={isProcessing}
                    style={{
                      padding: '6px 12px',
                      fontSize: 12,
                      color: isProcessing ? 'var(--muted)' : (doc.readiness_status === 'READY' ? 'var(--text)' : 'var(--accent)'),
                      borderColor: doc.readiness_status === 'READY' ? 'var(--line)' : 'var(--accent)',
                      cursor: isProcessing ? 'not-allowed' : 'pointer',
                    }}
                  >
                    {isProcessing
                      ? 'Processing...'
                      : doc.processing_status === 'UPLOADED'
                      ? 'Process'
                      : 'Reprocess'}
                  </button>
                  <a
                    href={doc.file_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="outline-btn"
                    style={{ padding: '6px 12px', fontSize: 12, textDecoration: 'none' }}
                  >
                    {doc.file_name?.toLowerCase().endsWith('.pptx') ? 'PPTX' : 'PDF'}
                  </a>
                  <button
                    className="outline-btn"
                    onClick={() => handleDelete(doc.id, doc.title)}
                    style={{ padding: '6px 12px', fontSize: 12, color: 'var(--danger)', borderColor: 'var(--danger)' }}
                  >
                    Delete
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Quality Details & Inspection Modal (Phase 7A Section 19) */}
      {inspectDocId && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'var(--scrim)',
            backdropFilter: 'blur(10px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: 20,
          }}
          onClick={(e) => {
            if (e.target === e.currentTarget) setInspectDocId(null);
          }}
        >
          <div
            className="settings-card"
            style={{
              width: '100%',
              maxWidth: 640,
              maxHeight: '90vh',
              overflowY: 'auto',
              background: 'var(--panel)',
              border: '1px solid var(--line)',
              borderRadius: 20,
              padding: 28,
              boxShadow: 'none',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 20 }}>
              <div>
                <span className="eyebrow" style={{ color: 'var(--accent)' }}>ACADEMIC QUALITY INSPECTION</span>
                <h2 style={{ fontSize: 20, fontWeight: 700, margin: '4px 0 0' }}>
                  {qualityData?.title || 'Document Quality'}
                </h2>
              </div>
              <button
                type="button"
                className="ui-close-btn"
                onClick={() => setInspectDocId(null)}
                aria-label="Close inspector"
              >
                <Icon name="close" size={18} />
              </button>
            </div>

            {qualityLoading ? (
              <div style={{ padding: 40, textAlign: 'center', color: 'var(--muted)' }}>Analyzing quality and STAIR integrity...</div>
            ) : qualityError ? (
              <div style={{ padding: 16, background: 'var(--danger-subtle)', color: 'var(--danger)', borderRadius: 12 }}>
                {qualityError}
              </div>
            ) : qualityData ? (
              <>
                {/* Core Document Info Grid */}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 12, marginBottom: 20, fontSize: 13 }}>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Subject</span>
                    <div style={{ fontWeight: 600, marginTop: 4 }}>{qualityData.subject}</div>
                  </div>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Document Type</span>
                    <div style={{ fontWeight: 600, marginTop: 4, textTransform: 'uppercase' }}>{qualityData.document_type}</div>
                  </div>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Active Version</span>
                    <div style={{ fontWeight: 600, marginTop: 4 }}>Version {qualityData.version}</div>
                  </div>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Readiness Status</span>
                    <div style={{ marginTop: 4 }}>
                      <span
                        style={{
                          padding: '3px 8px',
                          borderRadius: 999,
                          fontSize: 11,
                          fontWeight: 700,
                          ...getReadinessBadge(qualityData.status),
                        }}
                      >
                        {qualityData.status}
                      </span>
                    </div>
                  </div>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Knowledge Chunks</span>
                    <div style={{ fontWeight: 600, marginTop: 4 }}>{qualityData.chunks} Chunks</div>
                  </div>
                  <div style={{ padding: 12, background: 'var(--panel3)', borderRadius: 12 }}>
                    <span style={{ color: 'var(--muted)', fontSize: 11, textTransform: 'uppercase' }}>Embedded Vectors</span>
                    <div style={{ fontWeight: 600, marginTop: 4 }}>{qualityData.embedded_chunks} Vectors</div>
                  </div>
                </div>

                {/* STAIR Metadata Card */}
                <div style={{ padding: 16, background: 'var(--panel3)', borderRadius: 14, marginBottom: 20 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--muted)', textTransform: 'uppercase', marginBottom: 10 }}>
                    STAIR Metadata Verification
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8, fontSize: 13 }}>
                    <div>
                      <span style={{ color: 'var(--muted)', fontSize: 11 }}>Branch:</span>
                      <strong style={{ display: 'block' }}>{qualityData.stair.branch || 'None'}</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--muted)', fontSize: 11 }}>Semester:</span>
                      <strong style={{ display: 'block' }}>{qualityData.stair.semester || 'None'}</strong>
                    </div>
                    <div>
                      <span style={{ color: 'var(--muted)', fontSize: 11 }}>Module:</span>
                      <strong style={{ display: 'block' }}>{qualityData.stair.module ? `Module ${qualityData.stair.module}` : 'Foundational'}</strong>
                    </div>
                  </div>
                </div>

                {/* Quality Checklist */}
                <div style={{ padding: 16, background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 14, marginBottom: 20 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--muted)', textTransform: 'uppercase', marginBottom: 12 }}>
                    Quality Criteria
                  </div>
                  <div style={{ display: 'grid', gap: 8, fontSize: 13 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: qualityData.stair.is_valid ? 'var(--success)' : 'var(--danger)', fontWeight: 700, display: 'inline-flex', alignItems: 'center' }}>
                        <Icon name={qualityData.stair.is_valid ? 'checkMark' : 'close'} size={14} />
                      </span>
                      <span>STAIR metadata valid and verified</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: qualityData.chunks > 0 ? 'var(--success)' : 'var(--danger)', fontWeight: 700, display: 'inline-flex', alignItems: 'center' }}>
                        <Icon name={qualityData.chunks > 0 ? 'checkMark' : 'close'} size={14} />
                      </span>
                      <span>Text extraction and semantic chunking generated ({qualityData.chunks} chunks)</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: qualityData.embedded_chunks === qualityData.chunks && qualityData.chunks > 0 ? 'var(--success)' : 'var(--danger)', fontWeight: 700, display: 'inline-flex', alignItems: 'center' }}>
                        <Icon name={qualityData.embedded_chunks === qualityData.chunks && qualityData.chunks > 0 ? 'checkMark' : 'close'} size={14} />
                      </span>
                      <span>Embeddings complete in Qdrant ({qualityData.embedded_chunks} / {qualityData.chunks})</span>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ color: qualityData.readiness ? 'var(--success)' : 'var(--warning)', fontWeight: 700, display: 'inline-flex', alignItems: 'center' }}>
                        <Icon name={qualityData.readiness ? 'checkMark' : 'alert'} size={14} />
                      </span>
                      <span>Overall student-facing knowledge base readiness: <strong>{qualityData.readiness ? 'READY' : 'NOT READY'}</strong></span>
                    </div>
                  </div>
                </div>

                {/* Quality Issues Section */}
                {qualityData.issues.length > 0 && (
                  <div style={{ marginBottom: 20 }}>
                    <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--warning)', textTransform: 'uppercase', marginBottom: 8 }}>
                      Detected Issues ({qualityData.issues.length})
                    </div>
                    <div style={{ display: 'grid', gap: 8 }}>
                      {qualityData.issues.map((issue, idx) => (
                        <div
                          key={idx}
                          style={{
                            padding: '10px 14px',
                            background: issue.severity === 'HIGH' ? 'var(--danger-subtle)' : 'var(--warning-subtle)',
                            border: `1px solid ${issue.severity === 'HIGH' ? 'var(--danger)' : 'var(--warning)'}`,
                            borderRadius: 10,
                            fontSize: 12,
                          }}
                        >
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                            <strong style={{ color: issue.severity === 'HIGH' ? 'var(--danger)' : 'var(--warning)' }}>
                              {issue.code}
                            </strong>
                            <span style={{ fontSize: 10, fontWeight: 700, opacity: 0.8 }}>{issue.severity}</span>
                          </div>
                          <div style={{ color: 'var(--text)' }}>{issue.message}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Qdrant Consistency Diagnostic Result */}
                {consistencyData && (
                  <div style={{ padding: 14, background: 'var(--panel3)', borderRadius: 12, marginBottom: 20, fontSize: 12 }}>
                    <div style={{ fontWeight: 700, marginBottom: 6 }}>
                      Qdrant Cloud Vector Consistency Result:
                    </div>
                    <div>PostgreSQL DB Chunks: <strong>{consistencyData.db_chunks}</strong></div>
                    <div>Qdrant Index Points: <strong>{consistencyData.qdrant_points}</strong></div>
                    <div style={{ marginTop: 4, color: consistencyData.is_consistent ? 'var(--success)' : 'var(--warning)', fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6 }}>
                      <Icon name={consistencyData.is_consistent ? 'checkMark' : 'alert'} size={14} />
                      <span>{consistencyData.is_consistent ? 'Exact 1:1 vector synchronization' : 'Vector count discrepancy detected'}</span>
                    </div>
                  </div>
                )}

                {/* Actions */}
                <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', borderTop: '1px solid var(--line)', paddingTop: 18 }}>
                  <button
                    className="outline-btn"
                    onClick={() => handleCheckConsistency(qualityData.document_id)}
                    disabled={consistencyLoading}
                    style={{ fontSize: 13 }}
                  >
                    {consistencyLoading ? 'Checking...' : 'Check Vector Consistency'}
                  </button>
                  <button
                    className="primary-btn"
                    onClick={() => handleReprocess(qualityData.document_id)}
                    disabled={reprocessing || processingIds.has(qualityData.document_id)}
                    style={{ fontSize: 13 }}
                  >
                    {reprocessing || processingIds.has(qualityData.document_id)
                      ? 'Processing...'
                      : qualityData.processing_status === 'UPLOADED'
                      ? 'Process Document'
                      : 'Reprocess Document'}
                  </button>
                </div>
              </>
            ) : null}
          </div>
        </div>
      )}

      {/* Upload PDF Modal */}
      {uploadOpen && (
        <div
          style={{
            position: 'fixed',
            inset: 0,
            background: 'var(--scrim)',
            backdropFilter: 'blur(8px)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 1000,
            padding: 20,
          }}
          onClick={(e) => {
            if (e.target === e.currentTarget && !uploading) setUploadOpen(false);
          }}
        >
          <div
            className="settings-card"
            style={{
              width: '100%',
              maxWidth: 520,
              background: 'var(--panel)',
              border: '1px solid var(--line)',
              borderRadius: 20,
              padding: 28,
              boxShadow: 'none',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
              <div>
                <span className="eyebrow">NEW DOCUMENT</span>
                <h2 style={{ fontSize: 18, fontWeight: 700, margin: '2px 0 0' }}>Upload Academic Document</h2>
              </div>
              <button
                type="button"
                className="ui-close-btn"
                onClick={() => setUploadOpen(false)}
                disabled={uploading}
                aria-label="Close upload modal"
              >
                <Icon name="close" size={18} />
              </button>
            </div>

            {uploadError && (
              <div style={{ padding: '10px 14px', background: 'var(--danger-subtle)', border: '1px solid var(--danger)', borderRadius: 10, color: 'var(--danger)', marginBottom: 16, fontSize: 13 }}>
                {uploadError}
              </div>
            )}

            <form onSubmit={handleUpload} style={{ display: 'grid', gap: 16 }}>
              <div>
                <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginBottom: 6 }}>
                  SUBJECT
                </label>
                <select
                  value={uploadSubjectId}
                  onChange={(e) => setUploadSubjectId(e.target.value)}
                  disabled={uploading}
                  style={{ width: '100%', padding: '10px 12px', background: 'var(--panel2)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                  required
                >
                  {subjects.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.code} - {s.name} ({s.branch} {s.semester})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginBottom: 6 }}>
                  DOCUMENT TITLE
                </label>
                <input
                  type="text"
                  placeholder="e.g. Module 1 - Safety Management"
                  value={uploadTitle}
                  onChange={(e) => setUploadTitle(e.target.value)}
                  disabled={uploading}
                  style={{ width: '100%', padding: '10px 12px', background: 'var(--panel2)', border: '1px solid var(--line)', borderRadius: 10, color: 'var(--text)', fontSize: 13 }}
                  required
                />
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginBottom: 6 }}>
                  DOCUMENT TYPE
                </label>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 8 }}>
                  {(['notes', 'syllabus', 'pyq'] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setUploadType(t)}
                      style={{
                        padding: '8px 12px',
                        borderRadius: 10,
                        border: uploadType === t ? '2px solid var(--blue)' : '1px solid var(--line)',
                        background: uploadType === t ? 'var(--accent-subtle)' : 'var(--panel2)',
                        color: uploadType === t ? 'var(--accent)' : 'var(--text)',
                        fontWeight: 600,
                        fontSize: 12,
                        cursor: 'pointer',
                        textTransform: 'uppercase',
                      }}
                    >
                      {t}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginBottom: 6 }}>
                  DOCUMENT FILE (PDF OR PPTX, MAX 50MB)
                </label>
                <input
                  type="file"
                  accept=".pdf,.pptx"
                  onChange={handleFileChange}
                  disabled={uploading}
                  style={{ width: '100%', padding: '8px 0', fontSize: 13 }}
                  required
                />
                <div style={{ fontSize: 11, color: 'var(--muted)', marginTop: 4 }}>
                  Supported formats: PDF, PPTX · Maximum size: 50 MB
                </div>
              </div>

              <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 10 }}>
                <button
                  type="button"
                  className="outline-btn"
                  onClick={() => setUploadOpen(false)}
                  disabled={uploading}
                >
                  Cancel
                </button>
                <button type="submit" className="primary-btn" disabled={uploading}>
                  {uploading ? 'Uploading to Storage...' : 'Upload Document'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
