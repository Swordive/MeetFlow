import { Component } from "react";
import { Link } from "react-router-dom";

/** Keeps a component rendering error inside the content area instead of blanking the whole app. */
export default class RouteErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, message: "" };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || "Unexpected rendering error." };
  }

  componentDidCatch(error, info) {
    console.error("MeetFlow page rendering failed:", error, info);
  }

  componentDidUpdate(previousProps) {
    if (this.state.hasError && previousProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <section className="page route-error" role="alert">
          <div className="page-heading">
            <span className="label">PAGE COULD NOT LOAD</span>
            <h1 className="display title">This screen hit a problem.</h1>
            <p className="muted">Your MeetFlow session is still open. Reload this screen or return to your meetings.</p>
          </div>
          <details className="route-error__details">
            <summary>Technical detail</summary>
            <code>{this.state.message}</code>
          </details>
          <div className="action-row">
            <button className="small-action" onClick={() => window.location.reload()}>Reload screen</button>
            <Link className="text-button" to="/meetings">Back to meetings</Link>
          </div>
        </section>
      );
    }
    return this.props.children;
  }
}
