import React, { Suspense, lazy } from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import './styles.css';
import { AppProvider } from './store/AppContext';
import AppShell from './layouts/AppShell';

// Eager load Dashboard for instant first render
import Dashboard from './pages/Dashboard';

// Code-split remaining pages to drastically reduce initial bundle size
const Assistant = lazy(() => import('./pages/Assistant'));
const Subjects = lazy(() => import('./pages/Subjects'));
const SubjectDetails = lazy(() => import('./pages/SubjectDetails'));
const Practice = lazy(() => import('./pages/Practice'));
const Progress = lazy(() => import('./pages/Progress'));
const Achievements = lazy(() => import('./pages/Achievements'));
const Leaderboard = lazy(() => import('./pages/Leaderboard'));
const PYQs = lazy(() => import('./pages/PYQs'));
const SubjectPYQs = lazy(() => import('./pages/SubjectPYQs'));
const Settings = lazy(() => import('./pages/Settings'));
const Unit = lazy(() => import('./pages/Unit'));
const AdaptiveStudy = lazy(() => import('./pages/AdaptiveStudy'));
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard'));
const AdminSubjects = lazy(() => import('./pages/admin/AdminSubjects'));
const AdminDocuments = lazy(() => import('./pages/admin/AdminDocuments'));
const AdminRagAnalytics = lazy(() => import('./pages/admin/AdminRagAnalytics'));

function PageFallback() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', color: 'var(--muted)', fontSize: 13, gap: 8 }}>
      <div style={{ width: 18, height: 18, borderRadius: '50%', border: '2px solid rgba(255,255,255,0.15)', borderTopColor: 'var(--blue)', animation: 'spin 0.8s linear infinite' }} />
      <span>Loading view...</span>
    </div>
  );
}

function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <AppShell>
          <Suspense fallback={<PageFallback />}>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/assistant" element={<Assistant />} />
              <Route path="/subjects" element={<Subjects />} />
              <Route path="/subjects/:id" element={<SubjectDetails />} />
              <Route path="/subjects/:id/unit/:unit" element={<Unit />} />
              <Route path="/pyqs" element={<PYQs />} />
              <Route path="/pyqs/:subjectId" element={<SubjectPYQs />} />
              <Route path="/practice" element={<Practice />} />
              <Route path="/progress" element={<Progress />} />
              <Route path="/adaptive" element={<AdaptiveStudy />} />
              <Route path="/achievements" element={<Achievements />} />
              <Route path="/leaderboard" element={<Leaderboard />} />
              <Route path="/settings" element={<Settings />} />

              {/* Admin Routes */}
              <Route path="/admin" element={<AdminDashboard />} />
              <Route path="/admin/subjects" element={<AdminSubjects />} />
              <Route path="/admin/documents" element={<AdminDocuments />} />
              <Route path="/admin/rag" element={<AdminRagAnalytics />} />
            </Routes>
          </Suspense>
        </AppShell>
      </BrowserRouter>
    </AppProvider>
  );
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
