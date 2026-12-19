import { useEffect, useRef, type ReactNode } from 'react';
import { Link, NavLink, useNavigate, useLocation } from 'react-router-dom';

import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Chip from '../components/Chip';
import AuthModal from '../components/AuthModal';
import PointHistoryModal from '../components/PointHistoryModal';
import NotificationPopover from '../components/NotificationPopover';
import { useAdaptiveFeatures } from '../hooks/useAdaptiveFeatures';
import { isDevDemoMode } from '../mocks/demoDashboard';
import { IS_MOCK_API } from '../services/api';

const nav = [
  ['/', 'Home', 'home'], ['/assistant', 'AI Assistant', 'assistant'], ['/subjects', 'Subjects', 'subjects'], ['/pyqs', 'PYQs', 'pyqs'], ['/practice', 'Practice', 'practice'], ['/progress', 'Progress', 'progress'], ['/achievements', 'Achievements', 'achievements'],
];

// Preload high-frequency route chunks on user intent (hover/focus)
// Excludes large AI/Assistant bundle to prevent unnecessary bandwidth consumption
const routePreloaders: Record<string, () => Promise<unknown>> = {
  '/subjects': () => import('../pages/Subjects'),
  '/pyqs': () => import('../pages/PYQs'),
  '/practice': () => import('../pages/Practice'),
  '/progress': () => import('../pages/Progress'),
  '/achievements': () => import('../pages/Achievements'),
  '/settings': () => import('../pages/Settings'),
};

function preloadRoute(to: string) {
  const loader = routePreloaders[to];
  if (loader) {
    loader();
  }
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { theme, toggleTheme, sidebarOpen, setSidebarOpen, semester, user, isAuthenticated, authLoading, setAuthModalOpen, needsCourseSetup, points, setPointHistoryOpen } = useApp();
  const adaptiveFlags = useAdaptiveFeatures({ probeRead: true });
  const showAdaptiveNav =
    adaptiveFlags.mastery ||
    adaptiveFlags.plan ||
    adaptiveFlags.concepts ||
    (import.meta.env.DEV && isDevDemoMode());
  const navigate = useNavigate();
  const location = useLocation();
  const isAssistant = location.pathname === '/assistant';
  const initials = (user?.username || 'ST').slice(0, 2).toUpperCase();
  const drawerRef = useRef<HTMLElement>(null);
  const menuBtnRef = useRef<HTMLButtonElement>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);
  const wasMobileOpenRef = useRef(false);

  const isMobileViewport = () =>
    typeof window !== 'undefined' && window.innerWidth < 900;

  useEffect(() => {
    const syncInert = () => {
      if (!drawerRef.current) return;
      (drawerRef.current as HTMLElement & { inert: boolean }).inert =
        isMobileViewport() && !sidebarOpen;
    };
    syncInert();
    window.addEventListener('resize', syncInert);
    return () => window.removeEventListener('resize', syncInert);
  }, [sidebarOpen]);

  useEffect(() => {
    if (!sidebarOpen || !isMobileViewport()) {
      document.body.style.overflow = '';
      if (wasMobileOpenRef.current) {
        wasMobileOpenRef.current = false;
        menuBtnRef.current?.focus();
      }
      return;
    }

    wasMobileOpenRef.current = true;
    if (drawerRef.current) {
      (drawerRef.current as HTMLElement & { inert: boolean }).inert = false;
    }
    document.body.style.overflow = 'hidden';
    const focusTimer = setTimeout(() => {
      closeBtnRef.current?.focus();
    }, 50);

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        e.preventDefault();
        setSidebarOpen(false);
        return;
      }
      if (e.key === 'Tab' && drawerRef.current) {
        const focusables = Array.from(
          drawerRef.current.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        ).filter((el) => el.offsetParent !== null);
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (e.shiftKey) {
          if (active === first || !active || !drawerRef.current.contains(active)) {
            e.preventDefault();
            last.focus();
          }
        } else if (active === last || !active || !drawerRef.current.contains(active)) {
          e.preventDefault();
          first.focus();
        }
      }
    }

    document.addEventListener('keydown', onKeyDown);
    return () => {
      clearTimeout(focusTimer);
      document.body.style.overflow = '';
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [sidebarOpen, setSidebarOpen]);

  return <div className="app-shell">
    <a href="#main-content" className="skip-link">
      Skip to content
    </a>
    <div
      className={`drawer-scrim ${sidebarOpen ? 'is-open' : ''}`}
      aria-hidden="true"
      onClick={() => setSidebarOpen(false)}
    />
    <aside
      ref={drawerRef}
      className={`sidebar ${sidebarOpen ? 'open' : 'collapsed'}`}
      aria-label="Primary navigation"
    >
      <div className="drawer-header-row">
        <Link to="/" className="brand" aria-label="KTU AI Home">
          <span className="brand-wordmark brand-wordmark-full">KTU·AI</span>
          <span className="brand-wordmark brand-wordmark-short" aria-hidden="true">KTU</span>
        </Link>
        <button
          ref={closeBtnRef}
          type="button"
          className="drawer-close-btn ui-close-btn"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        >
          <Icon name="close" size={18} />
        </button>
      </div>
      <nav className="side-nav">
        {nav.map(([to, label, icon]) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
            onMouseEnter={() => preloadRoute(to)}
            onFocus={() => preloadRoute(to)}
          >
            <Icon name={icon} />
            <span>{label}</span>
          </NavLink>
        ))}
        {showAdaptiveNav && (
          <NavLink
            to="/adaptive"
            className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
          >
            <Icon name="brain" />
            <span>Adaptive Mastery</span>
          </NavLink>
        )}
      </nav>
      <div className="sidebar-bottom">
        {user?.role === 'admin' && (
          <NavLink to="/admin" className="nav-item admin" style={{ marginBottom: 4 }}>
            <Icon name="database" />
            <span>Admin Console</span>
          </NavLink>
        )}
        <button
          type="button"
          className={`theme-toggle ${theme === 'light' ? 'is-light' : 'is-dark'}`}
          onClick={toggleTheme}
          aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`}
          title={`Switch to ${theme === 'light' ? 'dark' : 'light'} theme`}
        >
          <span className="theme-toggle-slot sun-slot" aria-hidden="true">
            <Icon name="sun" size={13} />
          </span>
          <span className="theme-toggle-slot moon-slot" aria-hidden="true">
            <Icon name="moon" size={13} />
          </span>
          <span className="theme-toggle-thumb" aria-hidden="true" />
        </button>
        <NavLink
          to="/settings"
          className="nav-item settings"
          onMouseEnter={() => preloadRoute('/settings')}
          onFocus={() => preloadRoute('/settings')}
        >
          <Icon name="settings" />
          <span>Settings</span>
        </NavLink>
        {isAuthenticated && (
          <button
            type="button"
            className="sidebar-user"
            onClick={() => navigate('/settings')}
            aria-label={`Account settings for ${user?.username || 'Student'}`}
          >
            <span className="sidebar-avatar" aria-hidden="true">{initials}</span>
            <span className="sidebar-user-meta">
              <b>{user?.username || 'Student'}</b>
              {user?.role !== 'admin' && semester && <small>{semester}</small>}
            </span>
          </button>
        )}
      </div>
      <button className="collapse-btn" onClick={() => setSidebarOpen(!sidebarOpen)} aria-label="Toggle sidebar"><Icon name={sidebarOpen ? 'closePanel' : 'openPanel'} /></button>
    </aside>
    <main className={`main ${sidebarOpen ? '' : 'sidebar-hidden'}`}>
      <header className="topbar">
        <button ref={menuBtnRef} className="mobile-menu" onClick={() => setSidebarOpen(!sidebarOpen)} aria-label="Open menu"><Icon name="menu"/></button>
        <div className="top-actions">
          {IS_MOCK_API && (
            <span className="adaptive-pill muted" title="Running with offline preview data">
              OFFLINE PREVIEW
            </span>
          )}
          {user?.role === 'admin' && (
            <button
              className="outline-btn"
              onClick={() => navigate('/admin')}
              style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '7px 12px', fontSize: 12 }}
            >
              <Icon name="database" size={14} />
              <span>Admin</span>
            </button>
          )}
          <NotificationPopover />
          {isAuthenticated ? (
            user?.role !== 'admin' ? (
              <button
                type="button"
                className="points-badge-btn"
                onClick={() => setPointHistoryOpen(true)}
                title="View Point History"
                aria-label={`${points.toLocaleString()} points, view history`}
              >
                <Chip>{points.toLocaleString()} pts</Chip>
              </button>
            ) : null
          ) : authLoading ? null : (
            <button
              className="header-signin-btn"
              onClick={() => setAuthModalOpen(true)}
            >
              <Icon name="user" size={15} />
              <span>Sign in</span>
            </button>
          )}
        </div>
      </header>
      <div id="main-content" tabIndex={-1} className={`page-content ${isAssistant ? 'page-content-assistant' : ''}`}>
        {needsCourseSetup && (
          <div className="profile-setup-banner" role="status" data-testid="profile-setup-banner">
            <div className="profile-setup-banner-copy">
              <Icon name="alert" size={16} />
              <span>
                {!user?.branch?.trim() && !user?.active_semester?.trim()
                  ? 'Add your branch and semester so KTU AI shows the right subjects.'
                  : !user?.active_semester?.trim()
                  ? 'Add your semester so KTU AI shows the right subjects.'
                  : 'Add your branch so KTU AI shows the right subjects.'}
              </span>
            </div>
            <Link to="/settings" className="outline-btn profile-setup-banner-link">
              Complete profile
            </Link>
          </div>
        )}
        {children}
      </div>
    </main>
    <AuthModal />
    <PointHistoryModal />
  </div>
}
