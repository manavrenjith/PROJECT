import { useNavigate } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';

export default function Settings() {
  const navigate = useNavigate();
  const { theme, toggleTheme, semester, setSemester, user, isAuthenticated, logout, setAuthModalOpen, points, setPointHistoryOpen } = useApp();
  const initials = (user?.username || 'ST').slice(0, 2).toUpperCase();

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">ACCOUNT</span>
          <h1>Settings</h1>
          <p>Manage your profile and learning preferences.</p>
        </div>
      </div>
      <div className="settings-grid">
        <section className="settings-card">
          <div className="setting-profile">
            <div className="avatar large">{initials}</div>
            <div>
              <h2>{user?.username || 'Guest Student'}</h2>
              <p>{user?.email ? `${user.email} · ` : ''}KTU · Computer Science & Engineering</p>
              {isAuthenticated && (
                <div style={{ marginTop: '8px' }}>
                  <button
                    type="button"
                    onClick={() => setPointHistoryOpen(true)}
                    className="outline-btn"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: '12px', padding: '5px 12px', cursor: 'pointer' }}
                  >
                    <span style={{ color: 'var(--warning)' }}>✦</span>
                    <span>Point History: ✦ {points.toLocaleString()}</span>
                  </button>
                </div>
              )}
            </div>
          </div>
          <label>
            Current semester
            <select value={semester} onChange={(e) => setSemester(e.target.value)}>
              <option value="S1 CSE">S1 CSE</option>
              <option value="S2 CSE">S2 CSE</option>
              <option value="S3 CSE">S3 CSE</option>
              <option value="S4 CSE">S4 CSE</option>
              <option value="S5 CSE">S5 CSE</option>
              <option value="S6 CSE">S6 CSE</option>
              <option value="S7 CSE">S7 CSE</option>
              <option value="S8 CSE">S8 CSE</option>
            </select>
          </label>
        </section>
        <section className="settings-card">
          <h3>Appearance</h3>
          <button className="setting-row" onClick={toggleTheme}>
            <span>
              <Icon name={theme === 'dark' ? 'moon' : 'sun'} />
              <b>{theme === 'dark' ? 'Dark mode' : 'Light mode'}</b>
              <small>Switch the KTU AI interface theme.</small>
            </span>
            <span className={`switch ${theme === 'dark' ? 'on' : ''}`} />
          </button>

          <h3>Account session</h3>
          {isAuthenticated ? (
            <button className="setting-row" onClick={logout}>
              <span>
                <Icon name="logout" />
                <b>Sign out</b>
                <small>Signed in as {user?.username} ({user?.email})</small>
              </span>
              <span style={{ color: 'var(--danger)', fontSize: 12, fontWeight: 600 }}>Sign out</span>
            </button>
          ) : (
            <button className="setting-row" onClick={() => setAuthModalOpen(true)}>
              <span>
                <Icon name="user" />
                <b>Sign in / Register</b>
                <small>Sign in to sync your semester and profile.</small>
              </span>
              <span style={{ color: 'var(--blue)', fontSize: 12, fontWeight: 600 }}>Sign in</span>
            </button>
          )}

          {user?.role === 'admin' && (
            <>
              <h3>Administrative console</h3>
              <button className="setting-row" onClick={() => navigate('/admin')}>
                <span>
                  <Icon name="database" />
                  <b>Curriculum & Document Management</b>
                  <small>Manage KTU subjects, lecture notes, syllabus, and PYQ PDFs.</small>
                </span>
                <span style={{ color: 'var(--blue)', fontSize: 12, fontWeight: 600 }}>Open Console →</span>
              </button>
            </>
          )}

          <h3>Study preferences</h3>
          <button className="setting-row">
            <span>
              <Icon name="bell" />
              <b>Study reminders</b>
              <small>Daily practice reminder.</small>
            </span>
            <span className="switch" />
          </button>
        </section>
      </div>
    </>
  );
}
