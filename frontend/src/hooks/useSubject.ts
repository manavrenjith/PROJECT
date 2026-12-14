import { useState, useEffect } from 'react';
import { api, apiCache } from '../services/api';
import { isDevDemoMode, getDevDemoData } from '../mocks/demoDashboard';
import type { AcademicSubject } from '../types';

const memorySubjectCache = new Map<string, AcademicSubject>();

function lookupCachedSubject(subjectId?: string): AcademicSubject | null {
  if (!subjectId) return null;
  if (memorySubjectCache.has(subjectId)) {
    return memorySubjectCache.get(subjectId)!;
  }
  if (import.meta.env.DEV && isDevDemoMode()) {
    const demo = getDevDemoData().subjects.find(
      (s) => s.subject_id === subjectId || s.subject_code.toLowerCase() === subjectId.toLowerCase()
    );
    if (demo) {
      const mapped: AcademicSubject = {
        id: demo.subject_id,
        code: demo.subject_code,
        name: demo.subject_name,
        branch: demo.branch || 'CSE',
        semester: demo.semester || 'S7',
        document_count: 2,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      memorySubjectCache.set(subjectId, mapped);
      return mapped;
    }
  }
  const direct = apiCache.peek<AcademicSubject>(`academic_subject_${subjectId}`);
  if (direct && (direct.name || direct.code)) {
    memorySubjectCache.set(subjectId, direct);
    return direct;
  }
  const queryKeys = ['?branch=CSE&semester=S7', 'default'];
  for (const qk of queryKeys) {
    const list = apiCache.peek<{ items: AcademicSubject[] }>(`academic_subjects_${qk}`);
    const found = list?.items?.find(
      (s) => s.id === subjectId || s.code?.toLowerCase() === subjectId.toLowerCase()
    );
    if (found && (found.name || found.code)) {
      memorySubjectCache.set(subjectId, found);
      return found;
    }
  }
  const dash = apiCache.peek<{
    active_subjects?: Array<{
      subject_id: string;
      subject_code: string;
      subject_name: string;
      document_count?: number;
    }>;
  }>('dashboard_summary');
  const dashSub = dash?.active_subjects?.find(
    (s) => s.subject_id === subjectId || s.subject_code?.toLowerCase() === subjectId.toLowerCase()
  );
  if (dashSub) {
    const mapped: AcademicSubject = {
      id: dashSub.subject_id,
      code: dashSub.subject_code,
      name: dashSub.subject_name,
      branch: 'CSE',
      semester: 'S7',
      document_count: dashSub.document_count ?? 0,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    memorySubjectCache.set(subjectId, mapped);
    return mapped;
  }
  return null;
}

export function useSubject(subjectId?: string): {
  subject: AcademicSubject | null;
  loading: boolean;
  error: string | null;
} {
  const initial = lookupCachedSubject(subjectId);
  const [subject, setSubject] = useState<AcademicSubject | null>(initial);
  const [loading, setLoading] = useState(!initial && Boolean(subjectId));
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!subjectId) {
      setSubject(null);
      setLoading(false);
      return;
    }

    const cached = lookupCachedSubject(subjectId);
    if (cached) {
      setSubject(cached);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    api.academic
      .getSubject(subjectId)
      .then((res) => {
        if (res && (res.name || res.code)) return res;
        throw new Error('Incomplete subject payload');
      })
      .catch(async () => {
        const all = await api.academic.getSubjects();
        const match = all.items?.find(
          (s) => s.id === subjectId || s.code?.toLowerCase() === subjectId.toLowerCase()
        );
        if (!match) throw new Error('Subject not found');
        return match;
      })
      .then((resolved) => {
        if (cancelled) return;
        memorySubjectCache.set(subjectId, resolved);
        setSubject(resolved);
        setLoading(false);
      })
      .catch((err: any) => {
        if (cancelled) return;
        setError(err?.message || 'Subject not found');
        setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [subjectId]);

  return { subject, loading, error };
}
