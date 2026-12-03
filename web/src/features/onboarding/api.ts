// What: the calls the first-run pages make (profile, preferences, onboarding status, the
//       knowledge-base documents, the sample persona), their query keys and types.
// Why: one place that knows these endpoints. Every function throws an `ApiError`. The same
//      forms are used on /welcome and on "What I know about you", so both import from here.
// Used by: src/features/onboarding/*, src/features/board/*, src/features/memory/*.

import type { StartRunContext } from "@/hooks";
import {
  api,
  toApiError,
  unwrap,
  uploadBody,
  type AuthStatus,
  type RunOut,
  type Schemas,
} from "@/lib/api";

export type OnboardingStatus = Schemas["OnboardingStatus"];
export type Profile = Schemas["Profile"];
export type ProfileInput = Schemas["ProfileIn"];
export type ProfileState = Schemas["ProfileState"];
export type Preferences = Schemas["Preferences"];
export type PreferencesInput = Schemas["PreferencesIn"];
export type DemoPersona = Schemas["DemoPersona"];
export type DocumentList = Schemas["DocumentList"];
export type DocumentItem = Schemas["DocumentOut"];
export type IndexStatus = Schemas["IndexStatusOut"];
export type { RunOut };

/** The result of an upload or sample-documents run (untyped in the API schema). */
export interface UploadReport {
  ok?: boolean;
  /** File name to number of indexed passages. */
  added?: Record<string, number>;
  /** File name to why it was not added. */
  errors?: Record<string, string>;
  message?: string;
}

/** Uploads, the sample documents and the sample persona are one subject on the server. */
export const DOCUMENTS_RUN_SUBJECT = "documents";

export const onboardingKeys = {
  status: ["profile", "onboarding"] as const,
  profile: ["profile", "state"] as const,
  demo: ["profile", "demo"] as const,
  documents: ["documents", "list"] as const,
  index: ["documents", "index"] as const,
  auth: ["auth", "status"] as const,
};

export async function call<T>(request: () => Promise<T>): Promise<T> {
  try {
    return await request();
  } catch (error) {
    throw toApiError(error);
  }
}

export function fetchAuthStatus(signal?: AbortSignal): Promise<AuthStatus> {
  return call(async () => unwrap(await api.GET("/api/v1/auth/status", { signal })));
}

export function fetchOnboarding(signal?: AbortSignal): Promise<OnboardingStatus> {
  return call(async () => unwrap(await api.GET("/api/v1/profile/onboarding", { signal })));
}

export function fetchProfileState(signal?: AbortSignal): Promise<ProfileState> {
  return call(async () => unwrap(await api.GET("/api/v1/profile", { signal })));
}

export function saveProfile(body: ProfileInput): Promise<ProfileState> {
  return call(async () => unwrap(await api.PUT("/api/v1/profile", { body })));
}

export function deleteProfile(): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/profile");
  });
}

export function savePreferences(body: PreferencesInput): Promise<Preferences> {
  return call(async () => unwrap(await api.PUT("/api/v1/profile/preferences", { body })));
}

export function resetPreferences(): Promise<Preferences> {
  return call(async () => unwrap(await api.DELETE("/api/v1/profile/preferences")));
}

export function fetchDemoPersona(signal?: AbortSignal): Promise<DemoPersona> {
  return call(async () => unwrap(await api.GET("/api/v1/profile/demo", { signal })));
}

export function fetchDocuments(signal?: AbortSignal): Promise<DocumentList> {
  return call(async () => unwrap(await api.GET("/api/v1/documents", { signal })));
}

export function fetchIndexStatus(signal?: AbortSignal): Promise<IndexStatus> {
  return call(async () => unwrap(await api.GET("/api/v1/documents/index", { signal })));
}

export function deleteDocument(documentId: number): Promise<void> {
  return call(async () => {
    await api.DELETE("/api/v1/documents/{document_id}", {
      params: { path: { document_id: documentId } },
    });
  });
}

/** Starts the upload run. Not wrapped in `call`: `useStartRun` normalises the error. */
export async function startUpload(files: File[], context: StartRunContext): Promise<RunOut> {
  return unwrap(
    await api.POST("/api/v1/documents", {
      ...uploadBody({ files }),
      params: { header: context.headers },
    }),
  );
}

export async function startSampleDocuments(context: StartRunContext): Promise<RunOut> {
  return unwrap(await api.POST("/api/v1/documents/demo", { params: { header: context.headers } }));
}

/** Sample profile (kept if one is saved already) plus the sample documents, as one run. */
export async function startSamplePersona(context: StartRunContext): Promise<RunOut> {
  return unwrap(await api.POST("/api/v1/profile/demo", { params: { header: context.headers } }));
}
