import { Component, type ErrorInfo, type ReactNode } from 'react';
import Page from './Page';
import ErrorState from './ErrorState';

type Props = { children: ReactNode };
type State = { hasError: boolean };

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('UI ErrorBoundary caught:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <Page>
          <ErrorState
            thing="this page"
            onRetry={() => {
              this.setState({ hasError: false });
              window.location.reload();
            }}
          />
        </Page>
      );
    }
    return this.props.children;
  }
}
