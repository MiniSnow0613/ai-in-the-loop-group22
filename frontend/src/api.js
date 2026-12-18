/** Error from the API, with the server's message and machine-readable code. */
export class ApiError extends Error {
  constructor(message, { status, code, retryAfter } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

async function request(url, options) {
  let res;
  try {
    res = await fetch(url, { credentials: "same-origin", ...options });
  } catch {
    throw new ApiError("Server is waking up or unreachable.", { code: "offline" });
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if ((res.status === 502 || res.status === 503 || res.status === 504) && data === null) {
      throw new ApiError("Server is waking up or unreachable.", { status: res.status, code: "offline" });
    }
    const parsed = data || {};
    if (res.status === 401 && parsed.code === "auth_required" && typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("board:auth-required"));
    }
    throw new ApiError(parsed.error || `HTTP ${res.status}`, {
      status: res.status,
      code: parsed.code,
      retryAfter: parsed.retryAfter,
    });
  }
  return data ?? {};
}

const json = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export function fetchAuthStatus() {
  return request("/api/auth/status");
}

export function loginPasscode(passcode) {
  return request("/api/auth/login", json("POST", { passcode }));
}

export function logoutPasscode() {
  return request("/api/auth/logout", { method: "POST" });
}

export function fetchBoard() {
  return request("/api/board");
}

export function createMember(member) {
  return request("/api/members", json("POST", member));
}

export function updateMember(memberId, changes) {
  return request(`/api/members/${encodeURIComponent(memberId)}`, json("PATCH", changes));
}

export function deleteMember(memberId) {
  return request(`/api/members/${encodeURIComponent(memberId)}`, { method: "DELETE" });
}

export function updateTask(taskId, changes) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}`, json("PATCH", changes));
}

/** Add one task by hand: { title, description, prerequisites: [board task ids] }. */
export function createTask(task) {
  return request("/api/tasks", json("POST", task));
}

/** Ask the AI (in the background) whether a task needs a GPU and for how long. */
export function requestGpuEstimate(taskId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}/gpu-estimate`, { method: "POST" });
}

/** Ask the AI again (in the background). parts: ["gpu"], ["work"] or both; only those are overwritten. */
export function requestEstimate(taskId, parts) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}/estimate`, json("POST", { parts }));
}

export function deleteTask(taskId) {
  return request(`/api/tasks/${encodeURIComponent(taskId)}`, { method: "DELETE" });
}

export function fetchAiStatus() {
  return request("/api/ai/status");
}

/** Pick the provider and model, and optionally send a new key ("" keeps the saved one). Returns the new status. */
export function saveAiSettings(provider, model, apiKey, saveAsDefault) {
  const payload = { provider, model, apiKey };
  if (typeof saveAsDefault === "boolean") payload.saveAsDefault = saveAsDefault;
  return request("/api/ai/settings", json("PUT", payload));
}

/** Clear this browser's personal cloud AI overrides so it uses the board default. */
export function resetAiSettings() {
  return request("/api/ai/settings", { method: "DELETE" });
}

/** Free chat models the saved key for this provider may use: { models: [{ id, name }] }. */
export function fetchAiModels(provider) {
  return request(`/api/ai/models?provider=${encodeURIComponent(provider)}`);
}

/** Ask for candidate tasks. Nothing is saved yet. */
export function requestSuggestions(description) {
  return request("/api/suggestions", json("POST", { description }));
}

/**
 * Check a preview as edited: { issues, warnings }. Nothing is saved. `tasks` is
 * the whole preview and `selected` the ticked ids, the same body as accepting.
 */
export function checkSuggestions(tasks, selected, { signal } = {}) {
  return request("/api/suggestions/check", { ...json("POST", { tasks, selected }), signal });
}

/** Save the selected tasks of a preview; the server validates dependencies first. */
export function acceptSuggestions(tasks, selected) {
  return request("/api/suggestions/accept", json("POST", { tasks, selected }));
}

// ---------- GPU schedule ----------
// Writes return { schedule, board, ... } so both the GPU tab and the cards refresh.

export function fetchGpuSchedule() {
  return request("/api/gpus");
}

export function createGpu(gpu) {
  return request("/api/gpus", json("POST", gpu));
}

export function updateGpu(gpuId, changes) {
  return request(`/api/gpus/${encodeURIComponent(gpuId)}`, json("PATCH", changes));
}

export function deleteGpu(gpuId) {
  return request(`/api/gpus/${encodeURIComponent(gpuId)}`, { method: "DELETE" });
}

/** Live use of the server machine's GPUs (nvidia-smi), linked to the board's GPUs. */
export function fetchLocalGpus() {
  return request("/api/gpus/local");
}

/** Add the GPUs nvidia-smi finds on the machine running the server. */
export function detectGpus() {
  return request("/api/gpus/detect", { method: "POST" });
}

export function createBooking(booking) {
  return request("/api/gpu-bookings", json("POST", booking));
}

export function updateBooking(bookingId, changes) {
  return request(`/api/gpu-bookings/${encodeURIComponent(bookingId)}`, json("PATCH", changes));
}

export function deleteBooking(bookingId) {
  return request(`/api/gpu-bookings/${encodeURIComponent(bookingId)}`, { method: "DELETE" });
}
