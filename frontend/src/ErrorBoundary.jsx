import { Component } from "react";

/**
 * Catches a render error in one part of the page so the rest keeps working
 * (without it React unmounts the whole app and the page goes blank). Shows the
 * error message and a button that resets the part. `onReset` runs first, e.g.
 * to clear the saved state that made it fail.
 */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error(`${this.props.label || "Part of the page"} crashed:`, error, info?.componentStack);
  }

  reset = () => {
    this.props.onReset?.();
    this.setState({ error: null });
  };

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <div className={`panel error-boundary ${this.props.className || ""}`} role="alert">
        <div className="msg error">
          <strong>{this.props.label || "This part of the page"} stopped working</strong>
          <p>{String(error?.message || error)}</p>
          <p className="muted">The rest of the board still works.</p>
          <button type="button" className="btn" onClick={this.reset}>
            {this.props.resetLabel || "Try again"}
          </button>
        </div>
      </div>
    );
  }
}
