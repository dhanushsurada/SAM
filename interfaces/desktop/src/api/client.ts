import type {
  TaskCreateRequest,
  TaskRecord,
  HealthStatus,
  DemoResetResult,
  ExecutionEvent,
  BrainStatus,
  ModelSelectRequest,
} from "./types";
import { TERMINAL_PHASES } from "./types";
import { isNative, runtimeApiBaseUrl } from "@/lib/native";

const BASE = "/api/iqoo";
// SAM Core routes (Brain/model selection) sit beside /api/iqoo, not under it:
// choosing the Brain isn't part of the phone-task contract.
const CORE_BASE = "/api";

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(
    status: number,
    /** FastAPI's HTTPException body shape: {"detail": "..."}. */
    detail: string
  ) {
    super(`${status}: ${detail}`);
    this.status = status;
    this.detail = detail;
    this.name = "ApiError";
  }
}

async function endpoint(path: string, base: string): Promise<string> {
  if (isNative()) return `${(await runtimeApiBaseUrl()).replace(/\/$/, "")}${base}${path}`;
  return `${base}${path}`;
}

async function apiError(res: Response): Promise<ApiError> {
  let detail = res.statusText;
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") detail = body.detail;
  } catch {
    // body wasn't JSON — statusText stands.
  }
  return new ApiError(res.status, detail);
}

async function request<T>(path: string, init?: RequestInit, base: string = BASE): Promise<T> {
  const res = await fetch(await endpoint(path, base), {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) throw await apiError(res);
  return res.json() as Promise<T>;
}

export function createTask(req: TaskCreateRequest): Promise<TaskRecord> {
  return request<TaskRecord>("/tasks", { method: "POST", body: JSON.stringify(req) });
}

export function getTask(taskId: string): Promise<TaskRecord> {
  return request<TaskRecord>(`/tasks/${encodeURIComponent(taskId)}`);
}

export function cancelTask(taskId: string): Promise<TaskRecord> {
  return request<TaskRecord>(`/tasks/${encodeURIComponent(taskId)}/cancel`, { method: "POST" });
}

/** Returns a *new* TaskRecord — retry resubmits as a fresh task_id, it
 * doesn't reset the original in place (matches server.py exactly: 409 if
 * the original is still active, 404 if it never existed). */
export function retryTask(taskId: string): Promise<TaskRecord> {
  return request<TaskRecord>(`/tasks/${encodeURIComponent(taskId)}/retry`, { method: "POST" });
}

export function getHealth(): Promise<HealthStatus> {
  return request<HealthStatus>("/health");
}

export function demoReset(): Promise<DemoResetResult> {
  return request<DemoResetResult>("/demo/reset", { method: "POST" });
}

/** Provider status, selected/fallback/active model and every installed
 * model. An unreachable Ollama comes back as status "unavailable", not an
 * error — only an unreachable gateway rejects. */
export function getBrainStatus(): Promise<BrainStatus> {
  return request<BrainStatus>("/models", undefined, CORE_BASE);
}

/** Makes an installed model the Brain and returns the fresh status. Rejects
 * with an ApiError carrying the server's reason: 409 a task is running,
 * 404 not installed, 422 unusable as a Brain, 502/503 Ollama problems. */
export function selectModel(model: string): Promise<BrainStatus> {
  const body: ModelSelectRequest = { model };
  return request<BrainStatus>(
    "/models/select",
    { method: "POST", body: JSON.stringify({ model: body.model }) },
    CORE_BASE
  );
}

/** Read/write the persisted local SAM settings used by the settings form.
 * The API redacts credentials on read; a blank credential is omitted by the
 * form unless the user explicitly edits it. */
export function getSettings(): Promise<Record<string, string | number | boolean | null>> {
  return request<Record<string, string | number | boolean | null>>("/settings", undefined, CORE_BASE);
}

export function updateSettings(
  changes: Record<string, string | number | boolean | null>
): Promise<Record<string, string | number | boolean | null>> {
  return request<Record<string, string | number | boolean | null>>(
    "/settings",
    { method: "PATCH", body: JSON.stringify(changes) },
    CORE_BASE
  );
}

export interface EnvironmentReport {
  environment: {
    os: { name: string; version: string; architecture: string };
    python: { current: string; executable: string; supported: string[]; selected: { path: string | null; supported: boolean; detail?: string } };
    hardware: { memory_gb: number | null; cpu_count: number | null; disk: { free_gb: number | null; total_gb: number | null } };
    tools: Record<string, { installed: boolean; path: string | null; version?: string; minimum_version?: string }>;
  };
  diagnostics: Array<{ severity: string; area: string; message: string }>;
  dependencies: Record<string, { required: boolean; available: boolean; missing: string[]; incompatible: Array<{ name: string; installed: string; required: string }> }>;
  capabilities: {
    ollama: { installed: boolean; available: boolean; state: string; detail: string; models: string[]; configured_model: string | null; configured_model_available: boolean };
    features: Record<string, { available: boolean; missing_packages: string[]; incompatible_packages: unknown[]; missing_system_prerequisites: string[]; reason: string }>;
  };
  setup: { journey: { state: string; selected_model: string | null }; installation: { steps?: Record<string, { state: string; detail?: string }>; state?: string }; dependency_repair_supported?: boolean };
}

/** SAM's own voice (Kokoro, then Piper) rendered to a complete WAV file.
 * Rejects with an ApiError: 409 speech is turned off (stay silent), 501 no
 * installed engine can return audio (the caller may use the web view's own
 * voice), 422 nothing to say. The first request after install can be slow:
 * Kokoro loads, and downloads, its model then. `signal` aborts the wait. */
export async function synthesizeSpeech(text: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  const res = await fetch(await endpoint("/speech", CORE_BASE), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    signal,
  });
  if (!res.ok) throw await apiError(res);
  return res.arrayBuffer();
}

export function getEnvironmentReport(): Promise<EnvironmentReport> {
  return request<EnvironmentReport>("/environment", undefined, CORE_BASE);
}

export function repairEnvironment(groups: string[]): Promise<{ state: string; groups: string[] }> {
  return request<{ state: string; groups: string[] }>("/environment/repair", {
    method: "POST", body: JSON.stringify({ groups }),
  }, CORE_BASE);
}

/**
 * Native EventSource against /tasks/{id}/events. Deliberately not
 * hand-rolling reconnect logic: server.py's SSE framing sends `id: {seq}`
 * per event specifically so the browser's built-in reconnect-with-
 * Last-Event-ID does the right thing on its own (see that file's own
 * comments) — re-implementing it here would be duplicating something the
 * platform already does correctly.
 *
 * One thing that *does* need handling on this side: EventSource's default
 * behavior is to auto-reconnect after ANY stream close, including the
 * server's own clean close once a task hits a terminal phase (server.py's
 * generator just `return`s — nothing tells the browser "don't reconnect").
 * Left alone, that reopens the connection every few seconds forever on a
 * finished task. So: close explicitly on seeing a terminal phase, once
 * that event has been delivered to the caller.
 */
export function subscribeToTaskEvents(
  taskId: string,
  onEvent: (event: ExecutionEvent) => void,
  onError?: (err: Event) => void
): () => void {
  let source: EventSource | undefined;
  let cancelled = false;
  void endpoint(`/tasks/${encodeURIComponent(taskId)}/events`, BASE).then((url) => {
    if (cancelled) return;
    source = new EventSource(url);
    source.onmessage = (msg: MessageEvent<string>) => {
      try {
        const event = JSON.parse(msg.data) as ExecutionEvent;
        onEvent(event);
        if (TERMINAL_PHASES.has(event.phase as never)) source?.close();
      } catch {
        // A malformed payload shouldn't take the whole stream down.
      }
    };
    if (onError) source.onerror = onError;
  }).catch(() => {
    if (!cancelled && onError) onError(new Event("error"));
  });

  return () => {
    cancelled = true;
    source?.close();
  };
}

export interface CloudModel {
  id: string;
  name: string;
  context: number;
  fast: boolean;
}

export interface CloudProvider {
  id: string;
  name: string;
  description: string;
  key_url?: string | null;
  configured: boolean;
  masked_key: string;
  default_model: string;
  models: CloudModel[];
}

export interface VoicePreset {
  id: string;
  name: string;
  accent: string;
  gender: string;
  description: string;
}

export interface VoiceCatalogResponse {
  voices: VoicePreset[];
  selected_voice: string;
  tts_engine: string;
  speech_rate: number;
}

export function getVoiceCatalog(): Promise<VoiceCatalogResponse> {
  return request<VoiceCatalogResponse>("/voice/voices", undefined, CORE_BASE);
}

export interface VoiceTranscribeResponse {
  text: string;
  wake_detected: boolean;
  wake_word: string;
  command_text: string;
}

export function transcribeVoiceStream(payload: {
  pcm16_base64: string;
  sample_rate?: number;
  mode?: "live" | "wake";
}): Promise<VoiceTranscribeResponse> {
  return request<VoiceTranscribeResponse>(
    "/voice/transcribe",
    {
      method: "POST",
      body: JSON.stringify({
        pcm16_base64: payload.pcm16_base64,
        sample_rate: payload.sample_rate ?? 16000,
        mode: payload.mode ?? "live",
      }),
    },
    CORE_BASE,
  );
}

export interface ModelNotification {
  id: string;
  title: string;
  provider: string;
  model: string;
  description: string;
  badge: string;
  action_url: string | null;
  configured: boolean;
  type: string;
}

export function submitTaskFeedback(
  taskId: string,
  rating: "positive" | "negative",
  comment?: string
): Promise<{ ok: boolean; feedback_recorded: boolean; rating: string }> {
  return request<{ ok: boolean; feedback_recorded: boolean; rating: string }>(
    `/tasks/${encodeURIComponent(taskId)}/feedback`,
    {
      method: "POST",
      body: JSON.stringify({ rating, comment: comment || "" }),
    }
  );
}

export function getCloudProviders(): Promise<{ providers: CloudProvider[] }> {
  return request<{ providers: CloudProvider[] }>("/models/providers", undefined, CORE_BASE);
}

export function saveProviderKey(provider: string, apiKey: string): Promise<{ ok: boolean; provider: string }> {
  return request<{ ok: boolean; provider: string }>(
    "/models/keys",
    {
      method: "POST",
      body: JSON.stringify({ provider, api_key: apiKey }),
    },
    CORE_BASE
  );
}

export function deleteProviderKey(provider: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    `/models/keys/${encodeURIComponent(provider)}`,
    {
      method: "DELETE",
    },
    CORE_BASE
  );
}

export function getModelUpdates(): Promise<{ notifications: ModelNotification[] }> {
  return request<{ notifications: ModelNotification[] }>("/models/updates", undefined, CORE_BASE);
}

export interface RecommendedModelItem {
  name: string;
  label: string;
  desc: string;
  size: string;
  generation: string;
  tier: "flagship" | "balanced" | "fast" | "reasoning";
  min_ram_gb: number;
  optimal_ram_gb: number;
  is_installed: boolean;
  is_recommended: boolean;
}

export interface RecommendedModelsResponse {
  detected_ram_gb: number;
  recommended_model: string;
  recommendation_reason: string;
  catalog: RecommendedModelItem[];
}

export function getRecommendedModels(): Promise<RecommendedModelsResponse> {
  return request<RecommendedModelsResponse>("/models/recommended", undefined, CORE_BASE);
}

export interface ChatResponsePayload {
  reply: string;
  model: string;
  conversation_id?: string;
}

export function sendChatMessage(
  message: string,
  conversationId?: string,
  history?: Array<{ role: string; content: string }>,
  projectId?: string,
  projectContext?: string
): Promise<ChatResponsePayload> {
  return request<ChatResponsePayload>(
    "/chat",
    {
      method: "POST",
      body: JSON.stringify({
        message,
        conversation_id: conversationId,
        history: history || [],
        project_id: projectId,
        project_context: projectContext,
      }),
    },
    CORE_BASE
  );
}

// ─── Conversations & Chat Persistence ────────────────────────────────────

export interface SavedConversation {
  id: string;
  title: string;
  project_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SavedChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp: string;
  tone?: string;
}

export function listChatConversations(projectId?: string): Promise<{ conversations: SavedConversation[] }> {
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return request<{ conversations: SavedConversation[] }>(`/chat/conversations${query}`, undefined, CORE_BASE);
}

export function saveChatConversation(id: string, title: string, projectId?: string): Promise<{ ok: boolean; conversation: SavedConversation }> {
  return request<{ ok: boolean; conversation: SavedConversation }>(
    "/chat/conversations",
    {
      method: "POST",
      body: JSON.stringify({ id, title, project_id: projectId }),
    },
    CORE_BASE
  );
}

export function getConversationMessages(conversationId: string): Promise<{ messages: SavedChatMessage[] }> {
  return request<{ messages: SavedChatMessage[] }>(
    `/chat/conversations/${encodeURIComponent(conversationId)}/messages`,
    undefined,
    CORE_BASE
  );
}

export function deleteChatConversation(conversationId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    `/chat/conversations/${encodeURIComponent(conversationId)}`,
    { method: "DELETE" },
    CORE_BASE
  );
}

// ─── Projects & Workspaces ───────────────────────────────────────────────

export interface ProjectItem {
  id: string;
  name: string;
  folder_path: string;
  context: string;
  created_at: string;
  updated_at: string;
}

export function listProjects(): Promise<{ projects: ProjectItem[] }> {
  return request<{ projects: ProjectItem[] }>("/projects", undefined, CORE_BASE);
}

export function saveProject(project: { id?: string; name: string; folder_path: string; context?: string }): Promise<{ ok: boolean; project: ProjectItem }> {
  return request<{ ok: boolean; project: ProjectItem }>(
    "/projects",
    {
      method: "POST",
      body: JSON.stringify(project),
    },
    CORE_BASE
  );
}

export function deleteProject(id: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    `/projects/${encodeURIComponent(id)}`,
    { method: "DELETE" },
    CORE_BASE
  );
}

// ─── Live Memory ─────────────────────────────────────────────────────────

export interface MemoryEpisode {
  id?: number;
  timestamp: string;
  user: string;
  response: string;
  action?: string | null;
}

export interface SemanticMemoryResult {
  content: string;
  relevance?: number;
  metadata?: Record<string, unknown>;
}

export function getMemoryEpisodes(limit: number = 50): Promise<{ episodes: MemoryEpisode[] }> {
  return request<{ episodes: MemoryEpisode[] }>(`/memory/episodes?limit=${limit}`, undefined, CORE_BASE);
}

export function searchMemory(query: string): Promise<{ results: SemanticMemoryResult[] }> {
  return request<{ results: SemanticMemoryResult[] }>(`/memory/search?q=${encodeURIComponent(query)}`, undefined, CORE_BASE);
}

export function clearMemory(): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/memory", { method: "DELETE" }, CORE_BASE);
}

// ─── Live Founder Mode ───────────────────────────────────────────────────

export interface FounderDecision {
  id?: number;
  decision: string;
  reasoning: string;
  category: string;
  confidence: number;
}

export interface FounderTasteItem {
  domain: string;
  preference: string;
  strength?: string;
  confidence: number;
}

export interface FounderPendingCapture {
  id: number;
  table: string;
  content: string;
  reasoning?: string;
}

export function getFounderDecisions(limit: number = 50): Promise<{ decisions: FounderDecision[] }> {
  return request<{ decisions: FounderDecision[] }>(`/founder/decisions?limit=${limit}`, undefined, CORE_BASE);
}

export function getFounderTaste(): Promise<{ taste: FounderTasteItem[] }> {
  return request<{ taste: FounderTasteItem[] }>("/founder/taste", undefined, CORE_BASE);
}

export function getFounderPending(): Promise<{ pending: FounderPendingCapture[] }> {
  return request<{ pending: FounderPendingCapture[] }>("/founder/pending", undefined, CORE_BASE);
}

export function addFounderDecision(decision: string, reasoning?: string, category?: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    "/founder/decision",
    {
      method: "POST",
      body: JSON.stringify({ decision, reasoning: reasoning || "", category: category || "general" }),
    },
    CORE_BASE
  );
}

export function addFounderTaste(domain: string, preference: string, strength: string = "strong"): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    "/founder/taste",
    {
      method: "POST",
      body: JSON.stringify({ domain, preference, strength }),
    },
    CORE_BASE
  );
}

export function confirmFounderCapture(table: string, row_id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    "/founder/confirm",
    {
      method: "POST",
      body: JSON.stringify({ table, row_id }),
    },
    CORE_BASE
  );
}

export function rejectFounderCapture(table: string, row_id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    "/founder/reject",
    {
      method: "POST",
      body: JSON.stringify({ table, row_id }),
    },
    CORE_BASE
  );
}

export interface MCPServer {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  command: string;
  args: string[];
  url: string;
  transport: string;
  masked_env: Record<string, string>;
  tools_count: number;
  status: string;
}

export interface MCPCatalogItem {
  id: string;
  name: string;
  description: string;
  icon: string;
  category: string;
  auth_type: string;
  token_label?: string;
  docs_url?: string;
  command: string;
  args: string[];
  env_keys: string[];
  installed: boolean;
  enabled: boolean;
}

export function getMCPServers(): Promise<{ servers: MCPServer[]; catalog: MCPCatalogItem[] }> {
  return request<{ servers: MCPServer[]; catalog: MCPCatalogItem[] }>("/mcp/servers", undefined, CORE_BASE);
}

export function configureMCPServer(data: {
  id: string;
  name: string;
  description?: string;
  command?: string;
  args?: string[];
  url?: string;
  transport?: string;
  env?: Record<string, string>;
  enabled?: boolean;
}): Promise<{ ok: boolean; server: MCPServer }> {
  return request<{ ok: boolean; server: MCPServer }>(
    "/mcp/servers",
    {
      method: "POST",
      body: JSON.stringify(data),
    },
    CORE_BASE
  );
}

export function toggleMCPServer(id: string, enabled: boolean): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    `/mcp/servers/${encodeURIComponent(id)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    },
    CORE_BASE
  );
}

export function deleteMCPServer(id: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(
    `/mcp/servers/${encodeURIComponent(id)}`,
    {
      method: "DELETE",
    },
    CORE_BASE
  );
}

export function testMCPServer(id: string): Promise<{ ok: boolean; message?: string; error?: string }> {
  return request<{ ok: boolean; message?: string; error?: string }>(
    `/mcp/servers/${encodeURIComponent(id)}/test`,
    {
      method: "POST",
    },
    CORE_BASE
  );
}

export interface SkillItem {
  id?: string;
  name: string;
  title?: string;
  description: string;
  category?: string;
  compiled: boolean;
  enabled?: boolean;
  builtin?: boolean;
  execution_type?: string;
  triggers?: string[];
  command?: string | null;
  content?: string;
  source_path?: string;
  use_count: number;
  last_used: string | null;
}

export function listSkills(category?: string, search?: string): Promise<{ skills: SkillItem[]; total?: number }> {
  const params = new URLSearchParams();
  if (category && category !== "all") params.append("category", category);
  if (search) params.append("search", search);
  const q = params.toString() ? `?${params.toString()}` : "";
  return request<{ skills: SkillItem[]; total?: number }>(`/skills${q}`, undefined, CORE_BASE);
}

export function scanAndInstallSkills(target?: string): Promise<{
  ok: boolean;
  total_installed: number;
  by_category: Record<string, number>;
  error?: string;
}> {
  return request("/skills/scan-and-install", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target: target || "plugins" }),
  }, CORE_BASE);
}

export function openSkillsFolder(target: "plugins" | "skills" | "compiled" = "plugins"): Promise<{
  ok: boolean;
  path?: string;
  error?: string;
}> {
  return request("/skills/open-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target }),
  }, CORE_BASE);
}

export function createCustomSkill(skill: {
  name: string;
  title?: string;
  description: string;
  category?: string;
  triggers?: string[];
  execution_type?: string;
  command?: string;
  content?: string;
}): Promise<{ ok: boolean; skill: SkillItem }> {
  return request("/skills/custom", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(skill),
  }, CORE_BASE);
}

export function toggleSkill(name: string, enabled?: boolean): Promise<{ ok: boolean; skill: SkillItem }> {
  return request(`/skills/${encodeURIComponent(name)}/toggle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  }, CORE_BASE);
}

export function deleteCustomSkill(name: string): Promise<{ ok: boolean; deleted: string }> {
  return request(`/skills/${encodeURIComponent(name)}`, {
    method: "DELETE",
  }, CORE_BASE);
}

export function executeSkill(name: string, input?: string, params?: Record<string, unknown>): Promise<{
  ok: boolean;
  stdout?: string;
  stderr?: string;
  returncode?: number;
  message?: string;
  error?: string;
  guidance_preview?: string;
}> {
  return request(`/skills/${encodeURIComponent(name)}/execute`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input: input || "", params }),
  }, CORE_BASE);
}

export interface EcosystemSyncPayload {
  platforms: Array<{
    id: string;
    name: string;
    handle?: string;
    url?: string;
    connected?: boolean;
    syncMessages?: boolean;
    syncContext?: boolean;
    [key: string]: unknown;
  }>;
  persona?: Record<string, unknown>;
  user_id?: string;
}

export function syncEcosystemPlatforms(payload: EcosystemSyncPayload): Promise<{
  ok: boolean;
  synced_platforms: number;
  synced_facts: number;
}> {
  return request("/profile/ecosystem/sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }, CORE_BASE);
}

export function getEcosystemStatus(): Promise<{
  status: string;
  founder_context_length: number;
  platforms: string[];
  connected_platforms?: Record<string, unknown>;
}> {
  return request("/profile/ecosystem", {
    method: "GET",
  }, CORE_BASE);
}

export function ensureVoiceAudible(targetVolume: number = 75, overrideSilent: boolean = true): Promise<{
  ok: boolean;
  overridden?: boolean;
}> {
  return request("/voice/ensure-audible", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_volume: targetVolume, override_silent: overrideSilent }),
  }, CORE_BASE);
}

export function restoreVoiceAudible(): Promise<{
  ok: boolean;
  restored?: boolean;
}> {
  return request("/voice/restore-audible", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  }, CORE_BASE);
}

export type MacOsPermissionState = "granted" | "denied" | "unknown";

export interface BundleSignatureInfo {
  app_path: string;
  valid: boolean;
  adhoc: boolean | null;
  detail: string;
}

export interface CorePermissionsReport {
  platform: string;
  supported: boolean;
  screen_recording: MacOsPermissionState;
  accessibility: MacOsPermissionState;
  bundle_signature: BundleSignatureInfo | null;
  running_from_app: boolean;
  stale_signature_suspected: boolean;
}

export function getCorePermissions(): Promise<CorePermissionsReport> {
  return request<CorePermissionsReport>("/permissions", undefined, CORE_BASE);
}

