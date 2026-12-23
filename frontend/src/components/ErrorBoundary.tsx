import { Component } from 'react';
import type { ReactNode, ErrorInfo } from 'react';
import { AlertTriangle, RotateCcw } from 'lucide-react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('ErrorBoundary caught:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" style={{ position: 'fixed', inset: 0, display: 'grid', placeItems: 'center', padding: 32, background: 'var(--sol-bg)', color: 'var(--sol-text)', font: '15px/1.5 system-ui, sans-serif', textAlign: 'center' }}>
          <div style={{ maxWidth: 380 }}>
            <AlertTriangle size={28} color="var(--sol-violet)" aria-hidden />
            <h2 style={{ margin: '12px 0 8px', fontSize: 18 }}>Something went wrong</h2>
            <p style={{ margin: '0 0 16px', color: 'var(--sol-muted)' }}>
              {this.state.error?.message || 'An unexpected error occurred.'}
            </p>
            <button
              onClick={() => this.setState({ hasError: false, error: null })}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 8, minHeight: 44, padding: '0 18px', border: '1px solid var(--sol-violet)', borderRadius: 10, background: 'transparent', color: 'inherit', font: 'inherit', cursor: 'pointer' }}
            >
              <RotateCcw size={14} aria-hidden />
              Try again
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
