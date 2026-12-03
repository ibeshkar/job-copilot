// What: helpers for the two file directions — uploading files (multipart/form-data) and saving
//       a file the API answers with (PDF, DOCX, text export).
// Why: the generated types describe an upload body as `{ files: string[] }` ("binary" strings).
//      The browser has `File` objects and must send them as form data; `uploadBody` bridges
//      the two in one place so pages do not each cast types.
// Used by: pages with <FileDropzone> or an export button. See web/README.md, "Files".

import { ApiError } from "./errors";

/** One form field: a text value, a file, or several files under the same name. */
export type UploadPart = string | Blob | readonly Blob[];

/** How the generated API types describe a form field: files are "binary" strings. */
type SchemaField<T> = T extends readonly Blob[]
  ? string[]
  : T extends Blob
    ? string
    : T extends string
      ? T
      : undefined;

export interface UploadBody<TFields> {
  body: { [K in keyof TFields]: SchemaField<TFields[K]> };
  bodySerializer: () => FormData;
}

/**
 * The `body` + `bodySerializer` options for a multipart endpoint:
 *
 *   api.POST("/api/v1/documents", { ...uploadBody({ files }), params: { header: ctx.headers } })
 *
 * The field names are checked against the endpoint's generated type (`files: File[]` matches
 * `files: string[]`), so a wrong or missing field is a type error at the call.
 * The browser sets the Content-Type (with its boundary) itself; the upload is streamed through
 * the same-origin route to the API. `null`/`undefined` fields are left out.
 */
export function uploadBody<TFields extends Record<string, UploadPart | null | undefined>>(
  parts: TFields,
): UploadBody<TFields> {
  const form = new FormData();
  for (const [name, part] of Object.entries(parts)) {
    if (part === null || part === undefined) continue;
    if (typeof part === "string") form.append(name, part);
    else if (part instanceof Blob) appendFile(form, name, part);
    else for (const file of part) appendFile(form, name, file);
  }
  return { body: parts as unknown as UploadBody<TFields>["body"], bodySerializer: () => form };
}

function appendFile(form: FormData, name: string, file: Blob): void {
  if (file instanceof File) form.append(name, file, file.name);
  else form.append(name, file);
}

/** The file name from a `Content-Disposition` header, or `fallback`. Path parts are removed. */
export function downloadFileName(response: Response, fallback: string): string {
  const header = response.headers.get("content-disposition") ?? "";
  const encoded = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header)?.[1];
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header)?.[1];
  let name = plain ?? "";
  if (encoded) {
    try {
      name = decodeURIComponent(encoded);
    } catch {
      // keep the plain name
    }
  }
  const clean = name.replace(/[\\/\u0000-\u001f]/g, "").trim();
  return clean || fallback;
}

/**
 * Saves a file the API answered with, through a temporary same-page link:
 *
 *   const { data, response } = await api.GET("/api/v1/jobs/{job_id}/drafts/{revision_id}/export",
 *     { params: { path, query: { format: "pdf" } }, parseAs: "blob" });
 *   saveBlob(data as Blob, downloadFileName(response, "cover-letter.pdf"));
 */
export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser a moment to start the download before the URL is released.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/**
 * Saves the answer of a file endpoint called with `parseAs: "blob"`:
 *
 *   saveDownload(
 *     await api.GET("/api/v1/jobs/{job_id}/drafts/{revision_id}/export", {
 *       params: { path, query: { format: "pdf" } },
 *       parseAs: "blob",
 *     }),
 *     "cover-letter.pdf",
 *   );
 *
 * The file name comes from the server's Content-Disposition header, else `fallbackName`.
 * (The generated types call a binary body `string`; at run time it is a Blob.)
 */
export function saveDownload(
  result: { data?: unknown; response: Response },
  fallbackName: string,
): void {
  const { data, response } = result;
  if (!(data instanceof Blob)) {
    throw new ApiError({
      code: "empty_response",
      message: "The file couldn't be downloaded. Please try again.",
      status: response.status,
      retryable: true,
    });
  }
  saveBlob(data, downloadFileName(response, fallbackName));
}
