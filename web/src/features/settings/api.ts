// What: the settings page's calls: what the server has set up, the AI key check, the model in
//       use, and the user's copilot tool switches.
// Why: one place that knows these endpoints. Nothing here sends or receives a key: the API
//      reports booleans and public names only.
// Used by: src/features/settings/*.

import { api, toApiError, unwrap, type Schemas } from "@/lib/api";

export type ServerStatus = Schemas["SettingsStatusOut"];
export type AiKeyStatus = Schemas["AiKeyStatus"];
export type ModelInfo = Schemas["ModelOut"];
export type ModelChoice = Schemas["ModelChoiceOut"];
export type Tool = Schemas["ToolOut"];

export const settingsKeys = {
  status: ["settings", "status"] as const,
  aiKey: ["settings", "ai-key"] as const,
  model: ["settings", "model"] as const,
  tools: ["settings", "tools"] as const,
};

async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchStatus(signal?: AbortSignal): Promise<ServerStatus> {
  return call(async () => unwrap(await api.GET("/api/v1/settings/status", { signal })));
}

export function fetchAiKeyStatus(signal?: AbortSignal): Promise<AiKeyStatus> {
  return call(async () => unwrap(await api.GET("/api/v1/settings/ai-key", { signal })));
}

export function fetchModel(signal?: AbortSignal): Promise<ModelInfo> {
  return call(async () => unwrap(await api.GET("/api/v1/settings/model", { signal })));
}

export function fetchTools(signal?: AbortSignal): Promise<Tool[]> {
  return call(async () => unwrap(await api.GET("/api/v1/settings/tools", { signal })));
}

/** Saves which tools start switched on; `null` goes back to the server's defaults. */
export function saveTools(enabled: string[] | null): Promise<Tool[]> {
  return call(async () => unwrap(await api.PUT("/api/v1/settings/tools", { body: { enabled } })));
}
