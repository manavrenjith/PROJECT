import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, apiCache, invalidateAppCaches, IS_MOCK_API } from '../services/api';
import { resetAdaptiveFeatureCache } from '../services/adaptiveFeatures';
import { authStorage } from '../services/auth';
import { isDevDemoMode, getDevDemoUser } from '../mocks/demoDashboard';
import type { Theme, User } from '../types';

export type ActiveSubject = {
  id: string;
  code: string;
  name: string;
};

type AppContextValue = {
  theme: Theme;
  toggleTheme: () => void;
  sidebarOpen: boolean;
  setSidebarOpen: (v: boolean) => void;
  semester: string;
  setSemester: (v: string) => void;
  points: number;
  addPoints: (n: number) => void;
  refreshPoints: () => Promise<void>;
  pointHistoryOpen: boolean;
  setPointHistoryOpen: (v: boolean) => void;
  user: User | null;
  isAuthenticated: boolean;
  authLoading: boolean;
  authModalOpen: boolean;
  setAuthModalOpen: (v: boolean) => void;
  needsCourseSetup: boolean;
  activeSubject: ActiveSubject | null;
  setActiveSubject: (v: ActiveSubject | null) => void;
  login: (identifier: string, password: string) => Promise<void>;
  register: (
    username: string,
    email: string,
    password: string,
    course?: { branch: string; semester: string }
  ) => Promise<void>;
  logout: () => void;
  updateSemester: (v: string) => Promise<void>;
};

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => {
    const saved = localStorage.getItem('ktu-theme');
    let initial: Theme;
    if (saved === 'light' || saved === 'dark') {
      initial = saved;
    } else {
      const prefersDark =
        typeof window !== 'undefined' &&
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-color-scheme: dark)').matches;
      initial = prefersDark ? 'dark' : 'light';
    }
    if (typeof document !== 'undefined') {
      document.documentElement.dataset.theme = initial;
    }
    return initial;
  });
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== 'undefined' ? window.innerWidth > 720 : true
  );
  const demoUser = import.meta.env.DEV && isDevDemoMode() ? getDevDemoUser() : null;
  const [semester, setSemester] = useState(() =>
    demoUser ? `${demoUser.active_semester} ${demoUser.branch || 'CSE'}` : 'S7 CSE'
  );
  const [points, setPoints] = useState(() => {
    if (demoUser) return demoUser.total_points ?? 0;
    const cached = authStorage.getToken() ? authStorage.getUser() : null;
    return typeof cached?.total_points === 'number' ? cached.total_points : 0;
  });
  const [user, setUser] = useState<User | null>(() => {
    if (demoUser) return demoUser;
    const token = authStorage.getToken();
    if (!token) return null;
    return authStorage.getUser();
  });
  const [authLoading, setAuthLoading] = useState(() => {
    if (demoUser) return false;
    const token = authStorage.getToken();
    const cachedUser = authStorage.getUser();
    return Boolean(token && !cachedUser);
  });
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [pointHistoryOpen, setPointHistoryOpen] = useState(false);
  const [activeSubject, setActiveSubjectState] = useState<ActiveSubject | null>(() => {
    try {
      if (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined') {
        const sp = new URLSearchParams(window.location.search);
        if (sp.get('scenario') === 'new' || sp.get('no_subject') === '1') {
          return null;
        }
        const rawDemo = localStorage.getItem('ktu-active-subject');
        if (!rawDemo) {
          return { id: 'demo-cst201', code: 'CST201', name: 'Data Structures' };
        }
      }
      const raw = localStorage.getItem('ktu-active-subject');
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed.id === 'string' && typeof parsed.code === 'string' && typeof parsed.name === 'string') {
          return parsed;
        }
      }
    } catch {
      // ignore storage errors
    }
    return null;
  });

  const setActiveSubject = (next: ActiveSubject | null) => {
    setActiveSubjectState(next);
    try {
      if (next) {
        localStorage.setItem('ktu-active-subject', JSON.stringify(next));
      } else {
        localStorage.removeItem('ktu-active-subject');
      }
    } catch {
      // ignore storage errors
    }
  };

  // Sync theme
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('ktu-theme', theme);
  }, [theme]);

  const refreshPoints = async () => {
    try {
      const me = await api.auth.me();
      if (typeof me.total_points === 'number') {
        setPoints(me.total_points);
      }
    } catch {
      // Keep existing points if offline
    }
  };

  // Check existing session on boot
  useEffect(() => {
    let canceled = false;
    async function restoreSession() {
      if (demoUser) {
        if (!canceled) {
          setUser(demoUser);
          setSemester(`${demoUser.active_semester} ${demoUser.branch || 'CSE'}`);
          setPoints(demoUser.total_points ?? 0);
          setAuthLoading(false);
        }
        return;
      }
      if (IS_MOCK_API) {
        try {
          const mockUser = await api.auth.me();
          if (!canceled) {
            setUser(mockUser);
            setSemester(`${mockUser.active_semester} ${mockUser.branch || 'CSE'}`);
            setPoints(mockUser.total_points || 0);
          }
        } finally {
          if (!canceled) setAuthLoading(false);
        }
        return;
      }
      const token = authStorage.getToken();
      if (!token) {
        setAuthLoading(false);
        return;
      }

      // 1. Instant hydration: if cached user exists, render immediately without blocking
      const cachedUser = authStorage.getUser();
      if (cachedUser) {
        setUser(cachedUser);
        const sem = cachedUser.active_semester || '';
        const branch = cachedUser.branch || '';
        const semDisplay = sem && branch && !sem.includes(branch) ? `${sem} ${branch}` : sem;
        setSemester(semDisplay);
        if (typeof cachedUser.total_points === 'number') {
          setPoints(cachedUser.total_points);
        }
        setAuthLoading(false);
      }

      // 2. Validate/refresh session in background
      try {
        const currentUser = await api.auth.me();
        if (canceled) return;
        if (currentUser && typeof currentUser === 'object' && currentUser.id && currentUser.username) {
          setUser(currentUser);
          authStorage.setUser(currentUser);
          const sem = currentUser.active_semester || '';
          const branch = currentUser.branch || '';
          const semDisplay = sem && branch && !sem.includes(branch) ? `${sem} ${branch}` : sem;
          setSemester(semDisplay);
          if (typeof currentUser.total_points === 'number') {
            setPoints(currentUser.total_points);
          }
        }
      } catch (err: unknown) {
        if (canceled) return;
        // Only clear authentication if explicitly unauthorized/expired (401)
        // Never clear authentication on network drop or temporary server delay!
        const errMsg = err instanceof Error ? err.message.toLowerCase() : String(err).toLowerCase();
        const isUnauthorized =
          errMsg.includes('401') ||
          errMsg.includes('expired') ||
          errMsg.includes('credentials') ||
          errMsg.includes('unauthorized');

        if (isUnauthorized) {
          apiCache.clear();
          authStorage.clearToken();
          setUser(null);
          setPoints(0);
        }
      } finally {
        if (!canceled) {
          setAuthLoading(false);
        }
      }
    }
    restoreSession();
    return () => {
      canceled = true;
    };
  }, []);

  const login = async (identifier: string, password: string) => {
    apiCache.clear();
    resetAdaptiveFeatureCache();
    const res = await api.auth.login({ username_or_email: identifier, password });
    authStorage.setToken(res.access_token);
    authStorage.setUser(res.user);
    setUser(res.user);
    const semDisplay = res.user.active_semester.includes('CSE')
      ? res.user.active_semester
      : `${res.user.active_semester} ${res.user.branch || 'CSE'}`;
    setSemester(semDisplay);
    if (typeof res.user.total_points === 'number') {
      setPoints(res.user.total_points);
    }
    setAuthModalOpen(false);
  };

  const register = async (
    username: string,
    email: string,
    password: string,
    course?: { branch: string; semester: string }
  ) => {
    apiCache.clear();
    resetAdaptiveFeatureCache();
    const res = await api.auth.register({ username, email, password });
    authStorage.setToken(res.access_token);
    let finalUser = res.user;
    if (course?.branch && course?.semester) {
      try {
        const updated = await api.profile.update({
          active_semester: course.semester,
        });
        finalUser = { ...res.user, ...updated, branch: course.branch };
      } catch {
        finalUser = {
          ...res.user,
          branch: course.branch,
          active_semester: course.semester,
        };
      }
    }
    authStorage.setUser(finalUser);
    setUser(finalUser);
    const sem = finalUser.active_semester || '';
    const branch = finalUser.branch || '';
    const semDisplay = sem && branch && !sem.includes(branch) ? `${sem} ${branch}` : sem;
    setSemester(semDisplay);
    setAuthModalOpen(false);
    setPoints(0);
  };

  const logout = () => {
    apiCache.clear();
    resetAdaptiveFeatureCache();
    authStorage.clearToken();
    setUser(null);
    setPoints(0);
  };

  const updateSemester = async (newSemester: string) => {
    setSemester(newSemester);
    invalidateAppCaches();
    if (user && authStorage.getToken()) {
      try {
        const updated = await api.profile.update({ active_semester: newSemester });
        setUser((prev) => (prev ? { ...prev, active_semester: updated.active_semester } : null));
      } catch (err) {
        console.error('Failed to persist semester change to backend', err);
      }
    }
  };

  const needsCourseSetup = (() => {
    if (import.meta.env.DEV && isDevDemoMode() && typeof window !== 'undefined') {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get('profile_incomplete') === '1') return true;
    }
    return Boolean(user && (!user.branch?.trim() || !user.active_semester?.trim()));
  })();

  const value = useMemo(
    () => ({
      theme,
      toggleTheme: () => setTheme((t) => (t === 'dark' ? 'light' : 'dark')),
      sidebarOpen,
      setSidebarOpen,
      semester,
      setSemester: updateSemester,
      points,
      addPoints: (n: number) => setPoints((p) => p + n),
      refreshPoints,
      user,
      isAuthenticated: Boolean(user),
      authLoading,
      authModalOpen,
      setAuthModalOpen,
      needsCourseSetup,
      pointHistoryOpen,
      setPointHistoryOpen,
      activeSubject,
      setActiveSubject,
      login,
      register,
      logout,
      updateSemester,
    }),
    [theme, sidebarOpen, semester, points, user, authLoading, authModalOpen, needsCourseSetup, pointHistoryOpen, activeSubject]
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used inside AppProvider');
  return ctx;
}
