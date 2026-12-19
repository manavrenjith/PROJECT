import React, { useState } from 'react';
import { useApp } from '../store/AppContext';
import { Icon } from './Icons';
import Segmented from './Segmented';

export default function AuthModal() {
  const { authModalOpen, setAuthModalOpen, login, register } = useApp();
  const [mode, setMode] = useState<'signin' | 'register'>('signin');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [branch, setBranch] = useState('');
  const [courseSemester, setCourseSemester] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  if (!authModalOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (mode === 'signin') {
        if (!username || !password) {
          setError('Please provide your username/email and password.');
          setLoading(false);
          return;
        }
        await login(username, password);
      } else {
        if (!username || !email || !password) {
          setError('All fields are required for registration.');
          setLoading(false);
          return;
        }
        if (!branch || !courseSemester) {
          setError('Please choose your branch and semester.');
          setLoading(false);
          return;
        }
        if (password.length < 8) {
          setError('Password must be at least 8 characters.');
          setLoading(false);
          return;
        }
        await register(username, email, password, { branch, semester: courseSemester });
      }
    } catch (err: unknown) {
      if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('Authentication failed. Please check your credentials.');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 999,
        display: 'grid',
        placeItems: 'center',
        background: 'var(--scrim)',
        backdropFilter: 'blur(16px)',
        padding: 20,
        overflowY: 'auto',
      }}
      onClick={() => setAuthModalOpen(false)}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 420,
          maxHeight: 'calc(100dvh - 40px)',
          overflowY: 'auto',
          background: 'var(--panel2)',
          border: '1px solid var(--line)',
          borderRadius: 24,
          padding: '28px 24px',
          boxShadow: 'var(--shadow)',
          position: 'relative',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          className="ui-close-btn"
          onClick={() => setAuthModalOpen(false)}
          style={{
            position: 'absolute',
            top: 12,
            right: 12,
          }}
          aria-label="Close"
        >
          <Icon name="close" size={18} />
        </button>

        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <span className="brand-wordmark" style={{ display: 'block', marginBottom: 10 }}>
            KTU·AI
          </span>
          <h2 style={{ margin: '0 0 6px', fontSize: 22, letterSpacing: '-0.5px' }}>
            {mode === 'signin' ? 'Welcome Back' : 'Create Student Account'}
          </h2>
          <p style={{ margin: 0, color: 'var(--muted)', fontSize: 13 }}>
            {mode === 'signin'
              ? 'Access your KTU AI study assistant & materials'
              : 'Join with your KTU credentials to start learning'}
          </p>
        </div>

        <div style={{ marginBottom: 20, display: 'flex', justifyContent: 'center' }}>
          <Segmented
            ariaLabel="Authentication mode"
            value={mode}
            onChange={(val) => {
              setMode(val);
              setError(null);
            }}
            options={[
              { value: 'signin', label: 'Sign In' },
              { value: 'register', label: 'Register' },
            ]}
          />
        </div>

        {error && (
          <div
            style={{
              padding: '10px 14px',
              borderRadius: 12,
              background: 'var(--danger-subtle)',
              border: '1px solid var(--danger)',
              color: 'var(--danger)',
              fontSize: 12,
              marginBottom: 16,
              lineHeight: 1.4,
            }}
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'grid', gap: 14 }}>
          {mode === 'register' && (
            <div style={{ display: 'grid', gap: 10 }} data-testid="onboarding-course-step">
              <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--ink)' }}>Your course</div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label htmlFor="auth-branch-select" style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
                    Branch
                  </label>
                  <select
                    id="auth-branch-select"
                    value={branch}
                    onChange={(e) => setBranch(e.target.value)}
                    required
                    style={{
                      width: '100%',
                      backgroundColor: 'var(--panel3)',
                      border: '1px solid var(--line)',
                      borderRadius: 12,
                      padding: '12px 14px',
                      color: branch ? 'var(--text)' : 'var(--muted)',
                      fontSize: 13,
                      outline: 'none',
                    }}
                  >
                    <option value="" disabled>
                      Choose a branch
                    </option>
                    <option value="CSE">CSE</option>
                    <option value="ECE">ECE</option>
                    <option value="EEE">EEE</option>
                    <option value="ME">ME</option>
                    <option value="CE">CE</option>
                    <option value="IT">IT</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="auth-semester-select" style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
                    Semester
                  </label>
                  <select
                    id="auth-semester-select"
                    value={courseSemester}
                    onChange={(e) => setCourseSemester(e.target.value)}
                    required
                    style={{
                      width: '100%',
                      backgroundColor: 'var(--panel3)',
                      border: '1px solid var(--line)',
                      borderRadius: 12,
                      padding: '12px 14px',
                      color: courseSemester ? 'var(--text)' : 'var(--muted)',
                      fontSize: 13,
                      outline: 'none',
                    }}
                  >
                    <option value="" disabled>
                      Choose a semester
                    </option>
                    {['S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7', 'S8'].map((sem) => (
                      <option key={sem} value={sem}>
                        {sem}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            </div>
          )}

          <div>
            <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
              {mode === 'signin' ? 'Username or Email' : 'Username'}
            </label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder={mode === 'signin' ? 'e.g. rahul_ktu or email' : 'e.g. rahul_ktu'}
              required
              style={{
                width: '100%',
                background: 'var(--panel3)',
                border: '1px solid var(--line)',
                borderRadius: 12,
                padding: '12px 14px',
                color: 'var(--text)',
                fontSize: 13,
                outline: 'none',
              }}
            />
          </div>

          {mode === 'register' && (
            <div>
              <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
                Email Address
              </label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="e.g. student@ktu.edu.in"
                required
                style={{
                  width: '100%',
                  background: 'var(--panel3)',
                  border: '1px solid var(--line)',
                  borderRadius: 12,
                  padding: '12px 14px',
                  color: 'var(--text)',
                  fontSize: 13,
                  outline: 'none',
                }}
              />
            </div>
          )}

          <div>
            <label style={{ display: 'block', fontSize: 11, color: 'var(--muted)', marginBottom: 6 }}>
              Password
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              required
              minLength={mode === 'register' ? 8 : 1}
              style={{
                width: '100%',
                background: 'var(--panel3)',
                border: '1px solid var(--line)',
                borderRadius: 12,
                padding: '12px 14px',
                color: 'var(--text)',
                fontSize: 13,
                outline: 'none',
              }}
            />
            {mode === 'register' && (
              <span style={{ fontSize: 10, color: 'var(--muted2)', marginTop: 4, display: 'block' }}>
                Must be at least 8 characters
              </span>
            )}
          </div>

          <button
            type="submit"
            className="primary-btn"
            disabled={loading}
            style={{
              marginTop: 6,
              height: 44,
              fontSize: 13,
              fontWeight: 600,
              width: '100%',
              borderRadius: 12,
              opacity: loading ? 0.7 : 1,
            }}
          >
            {loading ? 'Please wait...' : mode === 'signin' ? 'Sign In' : 'Create Account'}
          </button>
        </form>
      </div>
    </div>
  );
}
