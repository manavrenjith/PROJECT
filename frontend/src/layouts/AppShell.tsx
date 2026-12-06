import { NavLink, useNavigate, useLocation } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import AuthModal from '../components/AuthModal';
import PointHistoryModal from '../components/PointHistoryModal';
import NotificationPopover from '../components/NotificationPopover';
import { useAdaptiveFeatures } from '../hooks/useAdaptiveFeatures';
import { IS_MOCK_API } from '../services/api';
import type { ReactNode } from 'react';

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
  const { theme, toggleTheme, sidebarOpen, setSidebarOpen, semester, user, isAuthenticated, authLoading, setAuthModalOpen, points, setPointHistoryOpen } = useApp();
  const adaptiveFlags = useAdaptiveFeatures({ probeRead: true });
  const showAdaptiveNav = adaptiveFlags.mastery || adaptiveFlags.plan || adaptiveFlags.concepts;
  const navigate = useNavigate();
  const location = useLocation();
  const isAssistant = location.pathname === '/assistant';
  const initials = (user?.username || 'ST').slice(0, 2).toUpperCase();

  return <div className="app-shell">
    <aside className={`sidebar ${sidebarOpen ? 'open' : 'collapsed'}`}>
      <div className="brand" onClick={() => navigate('/')}><div className="brand-mark">◆</div><div><strong>KTU <span>AI</span></strong><small>Learn · Practice · Grow</small></div></div>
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
      {sidebarOpen && <div className="sidebar-card"><strong>Your AI study<br/>companion for KTU</strong><p>Get syllabus-based answers, practice questions, PYQs and personalized study plans.</p><div className="wave"/></div>}
      <div className="sidebar-bottom">
        {user?.role === 'admin' && (
          <NavLink to="/admin" className="nav-item admin" style={{ color: 'var(--blue)', marginBottom: 4 }}>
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
      </div>
      <button className="collapse-btn" onClick={() => setSidebarOpen(!sidebarOpen)} aria-label="Toggle sidebar"><Icon name={sidebarOpen ? 'closePanel' : 'openPanel'} /></button>
    </aside>
    <main className={`main ${sidebarOpen ? '' : 'sidebar-hidden'}`}>
      <header className="topbar">
        <button className="mobile-menu" onClick={() => setSidebarOpen(!sidebarOpen)}><Icon name="menu"/></button>
        <div className="top-actions">
          {IS_MOCK_API && (
            <span className="adaptive-pill warning" title="Running with synthetic offline fixtures">
              MOCK MODE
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
            <>
              <button
                type="button"
                className="points-badge-btn"
                onClick={() => setPointHistoryOpen(true)}
                title="View Point History"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 5,
                  padding: '6px 12px',
                  borderRadius: 20,
                  border: '1px solid rgba(245, 158, 11, 0.35)',
                  background: 'rgba(245, 158, 11, 0.1)',
                  color: '#f59e0b',
                  fontWeight: 600,
                  fontSize: 13,
                  cursor: 'pointer',
                  transition: 'all 0.15s ease',
                }}
              >
                <span style={{ fontSize: 13 }}>✦</span>
                <span>{points.toLocaleString()}</span>
              </button>
              <button className="profile" onClick={() => navigate('/settings')}>
                <div className="avatar">{initials}</div>
                <span><b>{user?.username}</b><small>{semester}</small></span>
                <Icon name="chevronDown" size={17}/>
              </button>
            </>
          ) : authLoading ? null : (
            <button
              className="primary-btn"
              onClick={() => setAuthModalOpen(true)}
              style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '8px 16px', fontSize: 13 }}
            >
              <Icon name="user" size={15} />
              <span>Sign in</span>
            </button>
          )}
        </div>
      </header>
      <div className={`page-content ${isAssistant ? 'page-content-assistant' : ''}`}>{children}</div>
    </main>
    <AuthModal />
    <PointHistoryModal />
  </div>
}
