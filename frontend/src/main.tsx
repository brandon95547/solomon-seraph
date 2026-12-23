import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ErrorBoundary } from './components/ErrorBoundary';
import { SolomonPage } from './pages/SolomonPage';
import './index.css';

// Every path is the HUD (the desktop app opens /solomon).
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary>
      <SolomonPage />
    </ErrorBoundary>
  </StrictMode>,
);
