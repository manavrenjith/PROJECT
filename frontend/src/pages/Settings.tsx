import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useApp } from '../store/AppContext';
import { Icon } from '../components/Icons';
import Page from '../components/Page';
import PageHeader from '../components/PageHeader';
import Switch from '../components/Switch';

export default function Settings() {
  const navigate = useNavigate();
  const {
    theme,
    toggleTheme,
    semester,
    setSemester,
    user,
    isAuthenticated,
    logout,
    setAuthModalOpen,
  } = useApp();
  const [remindersEnabled, setRemindersEnabled] = useState(false);
  const initials = (user?.username || 'ST').slice(0, 2).toUpperCase();

  return (
    <Page narrow>
      <PageHeader title="Settings" description="Manage your profile and learning preferences." />

      {/* Profile */}
      <section className="settings-section">
        <h3 className="settings-section-title">Profile</h3>
        <div className="settings-list">
          <div className="settings-row-item settings-profile-row">
            <div className="settings-profile-left">
              <span className="sidebar-avatar" style={{ width: 40, height: 40, fontSize: 15 }}>
                {initials}
              </span>
              <div>
                <div className="settings-row-label">
                  {user?.username || (isAuthenticated ? 'Student' : 'Guest Student')}
                </div>
                <div className="settings-row-desc settings-profile-branch">
                  <span>KTU</span>
                  <span className="settings-profile-dot" aria-hidden="true"> · </span>
                  <span>Computer Science &amp; Engineering</span>
                </div>
              </div>
            </div>
          </div>
          <div className="settings-row-item">
            <div>
              <label htmlFor="settings-semester-select" className="settings-row-label">
                Current semester
              </label>
              <div className="settings-row-desc">Used to filter your subjects and syllabus.</div>
            </div>
            <select
              id="settings-semester-select"
              aria-label="Current semester"
              value={semester}
              onChange={(e) => setSemester(e.target.value)}
            >
              <option value="S1 CSE">S1 CSE</option>
              <option value="S2 CSE">S2 CSE</option>
              <option value="S3 CSE">S3 CSE</option>
              <option value="S4 CSE">S4 CSE</option>
              <option value="S5 CSE">S5 CSE</option>
              <option value="S6 CSE">S6 CSE</option>
              <option value="S7 CSE">S7 CSE</option>
              <option value="S8 CSE">S8 CSE</option>
            </select>
          </div>
        </div>
      </section>

      {/* Appearance */}
      <section className="settings-section">
        <h3 className="settings-section-title">Appearance</h3>
        <div className="settings-list">
          <div className="settings-row-item">
            <div className="settings-row-icon-wrap">
              <Icon name={theme === 'dark' ? 'moon' : 'sun'} size={18} style={{ color: 'var(--muted)' }} />
              <div>
                <div className="settings-row-label">Dark mode</div>
                <div className="settings-row-desc">Switch between Warm Paper light and dark themes.</div>
              </div>
            </div>
            <Switch
              ariaLabel="Dark mode"
              checked={theme === 'dark'}
              onChange={() => toggleTheme()}
            />
          </div>
        </div>
      </section>

      {/* Account */}
      <section className="settings-section">
        <h3 className="settings-section-title">Account</h3>
        <div className="settings-list">
          {isAuthenticated ? (
            <div className="settings-row-item">
              <div className="settings-row-icon-wrap">
                <Icon name="user" size={18} style={{ color: 'var(--muted)' }} />
                <div>
                  <div className="settings-row-label">{user?.email || user?.username}</div>
                  <div className="settings-row-desc">Signed in to your KTU AI account.</div>
                </div>
              </div>
              <button type="button" className="outline-btn" onClick={logout}>
                Sign out
              </button>
            </div>
          ) : (
            <div className="settings-row-item">
              <div className="settings-row-icon-wrap">
                <Icon name="user" size={18} style={{ color: 'var(--muted)' }} />
                <div>
                  <div className="settings-row-label">Guest session</div>
                  <div className="settings-row-desc">Sign in to sync your semester, points, and progress.</div>
                </div>
              </div>
              <button
                type="button"
                className="outline-btn"
                onClick={() => setAuthModalOpen(true)}
              >
                Sign in
              </button>
            </div>
          )}

          {user?.role === 'admin' && (
            <div className="settings-row-item">
              <div className="settings-row-icon-wrap">
                <Icon name="database" size={18} style={{ color: 'var(--muted)' }} />
                <div>
                  <div className="settings-row-label">Admin console</div>
                  <div className="settings-row-desc">Manage KTU subjects, notes, and question papers.</div>
                </div>
              </div>
              <button type="button" className="outline-btn" onClick={() => navigate('/admin')}>
                Open console
              </button>
            </div>
          )}
        </div>
      </section>

      {/* Study */}
      <section className="settings-section">
        <h3 className="settings-section-title">Study</h3>
        <div className="settings-list">
          <div className="settings-row-item">
            <div className="settings-row-icon-wrap">
              <Icon name="bell" size={18} style={{ color: 'var(--muted)' }} />
              <div>
                <div className="settings-row-label">Daily practice reminder</div>
                <div className="settings-row-desc">Keep your study streak active with a daily prompt.</div>
              </div>
            </div>
            <Switch
              ariaLabel="Daily practice reminder"
              checked={remindersEnabled}
              onChange={setRemindersEnabled}
            />
          </div>
        </div>
      </section>
    </Page>
  );
}
