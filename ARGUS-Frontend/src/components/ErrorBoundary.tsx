import { Component, ReactNode } from "react";
import StatusPage from "./StatusPage";

interface Props {
  children: ReactNode;
  /** Called when the user presses Retry, before the children are re-rendered. */
  onRetry?: () => void;
  label?: string;
  fullPage?: boolean;
}

/** Catches render errors in a section so one broken card never blanks the page; offers a retry. */
export default class ErrorBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  retry = () => {
    this.props.onRetry?.();
    this.setState({ failed: false });
  };

  render() {
    if (!this.state.failed) return this.props.children;
    if (this.props.fullPage) return <StatusPage code={500} onRetry={this.retry} />;
    return (
      <div className="panel-error" role="alert">
        <span>Couldn't show {this.props.label ?? "this section"}.</span>
        <button type="button" className="link-btn" onClick={this.retry}>Retry</button>
      </div>
    );
  }
}
