import React, { Suspense, lazy, useEffect } from 'react';
import ReactDOM from 'react-dom/client';
import { BrowserRouter, Routes, Route, useLocation } from 'react-router-dom';
import './styles.css';
import { AppProvider } from './store/AppContext';
import AppShell from './layouts/AppShell';
import ErrorBoundary from './components/ErrorBoundary';
import LoadingState from './components/LoadingState';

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
const NotFound = lazy(() => import('./pages/NotFound'));
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard'));
const AdminSubjects = lazy(() => import('./pages/admin/AdminSubjects'));
const AdminDocuments = lazy(() => import('./pages/admin/AdminDocuments'));
const AdminRagAnalytics = lazy(() => import('./pages/admin/AdminRagAnalytics'));

function RouteTitleSync() {
  const { pathname } = useLocation();
  useEffect(() => {
    let label = 'Page not found';
    if (pathname === '/') label = 'Home';
    else if (pathname.startsWith('/assistant')) label = 'Assistant';
    else if (/^\/subjects\/[^/]+\/unit\/[^/]+/.test(pathname)) label = 'Module';
    else if (/^\/subjects\/[^/]+/.test(pathname)) label = 'Subject details';
    else if (pathname.startsWith('/subjects')) label = 'Subjects';
    else if (pathname.startsWith('/pyqs')) label = 'PYQs';
    else if (pathname.startsWith('/practice')) label = 'Practice';
    else if (pathname.startsWith('/progress')) label = 'Progress';
    else if (pathname.startsWith('/achievements')) label = 'Achievements';
    else if (pathname.startsWith('/leaderboard')) label = 'Leaderboard';
    else if (pathname.startsWith('/settings')) label = 'Settings';
    else if (pathname.startsWith('/adaptive')) label = 'Adaptive study';
    else if (pathname.startsWith('/admin')) label = 'Admin';
    document.title = `${label} · KTU AI`;
  }, [pathname]);
  return null;
}

function PageFallback() {
  return <LoadingState message="Loading view..." />;
}

function App() {
  return (
    <AppProvider>
      <BrowserRouter>
        <RouteTitleSync />
        <AppShell>
          <ErrorBoundary>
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

                <Route path="*" element={<NotFound />} />
              </Routes>
            </Suspense>
          </ErrorBoundary>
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
