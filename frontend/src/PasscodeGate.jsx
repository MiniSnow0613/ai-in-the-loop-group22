import { useState } from "react";
import { loginPasscode } from "./api.js";

/** Full-screen team passcode prompt shown when BOARD_PASSCODE is enabled on the server. */
export default function PasscodeGate({ onUnlocked }) {
  const [passcode, setPasscode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!passcode.trim()) {
      setError("Enter the team passcode.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await loginPasscode(passcode);
      setPasscode("");
      onUnlocked();
    } catch (err) {
      setError(err.message || "Could not verify passcode.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="passcode-gate">
      <section className="passcode-card" aria-labelledby="passcode-title">
        <h1 id="passcode-title">Experiment Coordination Board</h1>
        <p className="passcode-subtitle">Enter the team passcode to open the shared board.</p>
        <form className="passcode-form" onSubmit={handleSubmit}>
          <label className="sr-only" htmlFor="board-passcode-input">
            Team passcode
          </label>
          <input
            id="board-passcode-input"
            type="password"
            value={passcode}
            onChange={(e) => setPasscode(e.target.value)}
            placeholder="Team passcode"
            autoComplete="current-password"
            autoFocus
            disabled={busy}
          />
          <button type="submit" className="btn primary" disabled={busy}>
            {busy ? "Checking…" : "Unlock board"}
          </button>
        </form>
        {error && (
          <p className="msg-error-inline" role="alert">
            {error}
          </p>
        )}
      </section>
    </main>
  );
}
