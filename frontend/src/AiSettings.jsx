import { useEffect, useRef, useState } from "react";
import { fetchAiModels, resetAiSettings, saveAiSettings } from "./api.js";

/**
 * Dialog to pick the AI provider and model and paste its API key. The key is
 * sent to Flask once and saved in backend/.env (local mode) or Turso (cloud
 * mode); the server never sends it back, so the dialog only shows whether a
 * key is saved. In cloud mode, each browser can store personal AI settings or
 * save them as the shared board default fallback.
 */
export default function AiSettings({ status, onSaved, onClose }) {
  const dialogRef = useRef(null);
  const providers = status?.providers || [];
  const isCloud = status?.storage === "cloud";
  const [provider, setProvider] = useState(status?.provider || providers[0]?.key || "");
  const chosen = providers.find((p) => p.key === provider);
  const [model, setModel] = useState(chosen?.model || "");
  const [apiKey, setApiKey] = useState("");
  const [saveAsDefault, setSaveAsDefault] = useState(() => isCloud && !status?.hasDefault);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  // { provider, list, error } for the provider shown; null while loading.
  const [models, setModels] = useState(null);
  const canEdit = status?.canEdit === true;
  const hasKey = chosen?.hasKey === true;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  // Load the provider's free models once its key is saved.
  useEffect(() => {
    if (!canEdit || !hasKey || !provider) {
      setModels({ provider, list: [], error: "" });
      return undefined;
    }
    let cancelled = false;
    setModels(null);
    fetchAiModels(provider)
      .then((data) => !cancelled && setModels({ provider, list: data.models, error: "" }))
      .catch((err) => !cancelled && setModels({ provider, list: [], error: err.message }));
    return () => {
      cancelled = true;
    };
  }, [provider, hasKey, canEdit]);

  // The saved model is always an option, even when the list could not load.
  const options = (models?.list || []).slice();
  if (model && !options.some((m) => m.id === model)) options.unshift({ id: model, name: model });

  const submit = async (e) => {
    e.preventDefault();
    if (!hasKey && !apiKey.trim()) {
      setError(`Paste a ${chosen?.name || "provider"} API key first.`);
      return;
    }
    const newKey = apiKey.trim();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await saveAiSettings(provider, model, newKey, isCloud ? saveAsDefault : undefined);
      setApiKey("");
      onSaved(next);
      if (newKey && !hasKey) {
        // First key for this provider: stay open so its model list can load.
        setNotice("Key saved. Pick a model, then save again, or close this dialog.");
      } else {
        dialogRef.current?.close();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const resetPersonal = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await resetAiSettings();
      const nextProviders = next?.providers || [];
      const nextProv = next?.provider || nextProviders[0]?.key || "";
      const nextChosen = nextProviders.find((p) => p.key === nextProv);
      setProvider(nextProv);
      setModel(nextChosen?.model || next?.model || "");
      setApiKey("");
      setSaveAsDefault(!next?.hasDefault);
      setNotice("Switched back to the board default AI settings.");
      onSaved(next);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      className="member-modal ai-settings"
      closedby="any"
      aria-labelledby="ai-settings-title"
      onClose={() => onClose()}
    >
      <div className="detail-head">
        <h1 id="ai-settings-title">AI settings</h1>
        <button type="button" className="icon-btn" aria-label="Close" onClick={() => dialogRef.current?.close()}>
          ×
        </button>
      </div>

      {!canEdit && (
        <p className="msg-error-inline" role="alert">
          {isCloud
            ? "AI settings can only be changed when BOARD_PASSCODE is enabled on the cloud server."
            : "AI settings can only be changed on the computer that runs the server."}
        </p>
      )}

      {isCloud && canEdit && (
        <p className="muted ai-settings-scope" data-testid="ai-settings-scope">
          {status.hasPersonal
            ? "Using your personal AI settings (stored in the cloud)."
            : status.hasDefault
              ? "Using the shared board default AI settings."
              : "No board default key saved yet."}
        </p>
      )}

      <form className="ai-settings-form" onSubmit={submit}>
        <label htmlFor="ai-provider">Provider</label>
        <select
          id="ai-provider"
          value={provider}
          disabled={!canEdit || busy}
          onChange={(e) => {
            const next = providers.find((p) => p.key === e.target.value);
            setProvider(e.target.value);
            setModel(next?.model || "");
            setApiKey("");
            setError("");
            setNotice("");
          }}
        >
          {providers.map((p) => (
            <option key={p.key} value={p.key}>
              {p.name}
            </option>
          ))}
        </select>

        <label htmlFor="ai-key">API key</label>
        <div className="ai-key-field">
          <input
            id="ai-key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={apiKey}
            disabled={!canEdit || busy}
            placeholder={hasKey ? "Saved · leave empty to keep it" : "Paste the API key"}
            onChange={(e) => {
              setApiKey(e.target.value);
              setError("");
            }}
          />
          <span className={`status ${hasKey ? "ok" : "waiting"}`} data-testid="ai-key-state">
            <i className="dot" aria-hidden="true" />
            {hasKey ? "Key saved" : "No key"}
          </span>
        </div>

        <label htmlFor="ai-model">Model</label>
        <select
          id="ai-model"
          value={model}
          disabled={!canEdit || busy || models === null}
          onChange={(e) => setModel(e.target.value)}
        >
          {options.map((m) => (
            <option key={m.id} value={m.id}>
              {m.id === chosen?.defaultModel ? `${m.name} (default)` : m.name}
            </option>
          ))}
        </select>
        <p className="muted ai-settings-note" data-testid="ai-models-state">
          {models === null
            ? "Loading free models…"
            : models.error
              ? `Could not load the model list: ${models.error}`
              : !hasKey
                ? "Save a key first to see every free model."
                : `${models.list.length} free ${models.list.length === 1 ? "model" : "models"} available. Answers can differ between models; the default is the one we tested.`}
        </p>

        {isCloud && canEdit && (
          <label className="ai-settings-checkbox">
            <input
              type="checkbox"
              checked={saveAsDefault}
              disabled={busy}
              onChange={(e) => setSaveAsDefault(e.target.checked)}
            />
            <span>Save as board default (shared fallback for teammates)</span>
          </label>
        )}

        <p className="muted ai-settings-note">
          {isCloud ? (
            <>
              Keys are saved automatically in the cloud database (never shown again) and persist across restarts.
              Pasting a new key replaces the saved one for the selected scope.
            </>
          ) : (
            <>
              The key is saved in <code>backend/.env</code> on the server and is never shown again. Pasting a new key
              replaces the saved one.
            </>
          )}
          {provider === "gemini" && " On Gemini's free tier, Google may use prompts to improve its products."}
        </p>

        {notice && <p className="msg info ai-settings-note">{notice}</p>}
        {error && (
          <p className="msg-error-inline" role="alert">
            {error}
          </p>
        )}

        <div className="form-actions">
          {isCloud && canEdit && status?.hasPersonal && (
            <button type="button" className="btn" disabled={busy} onClick={resetPersonal}>
              Use board default
            </button>
          )}
          <button type="button" className="btn" onClick={() => dialogRef.current?.close()}>
            {notice ? "Close" : "Cancel"}
          </button>
          <button type="submit" className="btn primary" disabled={!canEdit || busy}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
