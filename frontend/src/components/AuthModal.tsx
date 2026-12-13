import React, { useState } from 'react';
import { useApp } from '../store/AppContext';

export default function AuthModal() {
  const { authModalOpen, setAuthModalOpen, login, register } = useApp();
  const [mode, setMode] = useState<'signin' | 'register'>('signin');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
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
        if (password.length < 8) {
          setError('Password must be at least 8 characters.');
          setLoading(false);
          return;
        }
        await register(username, email, password);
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
      }}
      onClick={() => setAuthModalOpen(false)}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 420,
          background: 'var(--panel2)',
          border: '1px solid var(--line)',
          borderRadius: 24,
          padding: '32px 28px',
          boxShadow: 'var(--shadow)',
          position: 'relative',
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <button
          onClick={() => setAuthModalOpen(false)}
          style={{
            position: 'absolute',
            top: 20,
            right: 20,
            background: 'var(--panel3)',
            border: '1px solid var(--line)',
            color: 'var(--muted)',
            width: 32,
            height: 32,
            borderRadius: '50%',
            cursor: 'pointer',
            display: 'grid',
            placeItems: 'center',
            fontSize: 16,
          }}
          aria-label="Close"
        >
          ✕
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

        <div className="segmented" style={{ width: '100%', marginBottom: 20, display: 'flex' }}>
          <button
            type="button"
            className={mode === 'signin' ? 'active' : ''}
            style={{ flex: 1, padding: '9px 0', fontSize: 12 }}
            onClick={() => {
              setMode('signin');
              setError(null);
            }}
          >
            Sign In
          </button>
          <button
            type="button"
            className={mode === 'register' ? 'active' : ''}
            style={{ flex: 1, padding: '9px 0', fontSize: 12 }}
            onClick={() => {
              setMode('register');
              setError(null);
            }}
          >
            Register
          </button>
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
