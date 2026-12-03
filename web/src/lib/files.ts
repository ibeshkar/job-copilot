// What: file-upload rules shared by <FileDropzone> and the pages that use it.
// Why: the accept list and size limit are checked in the browser for a fast, specific message
//      per file. The server checks again — this is convenience, not security.

/** MIME type to file extensions, as @mantine/dropzone (react-dropzone) expects it. */
export type AcceptMap = Record<string, string[]>;

/** What a CV for the ATS review may be. */
export const ACCEPT_CV: AcceptMap = {
  "application/pdf": [".pdf"],
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
};

/** What the knowledge base accepts (app/services/onboarding.py). */
export const ACCEPT_DOCUMENTS: AcceptMap = {
  ...ACCEPT_CV,
  "text/markdown": [".md"],
  "text/plain": [".txt"],
};

export const MAX_DOCUMENT_BYTES = 5 * 1024 * 1024;
export const MAX_DOCUMENT_FILES = 10;

/** The extensions of an accept map, e.g. "PDF, DOCX". */
export function describeAccept(accept: AcceptMap): string {
  const extensions = new Set<string>();
  for (const list of Object.values(accept)) {
    for (const extension of list) extensions.add(extension.replace(/^\./, "").toUpperCase());
  }
  return [...extensions].join(", ");
}

/** A size for people: "5 MB", "640 KB", "12 bytes". */
export function formatBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) {
    const megabytes = bytes / (1024 * 1024);
    return `${Number.isInteger(megabytes) ? megabytes : megabytes.toFixed(1)} MB`;
  }
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
}

export interface UploadLimits {
  accept: AcceptMap;
  maxSizeBytes: number;
  maxFiles: number;
}

/** The sentence under the drop area, e.g. "PDF or DOCX, up to 5 MB each, at most 10 files." */
export function describeLimits({ accept, maxSizeBytes, maxFiles }: UploadLimits): string {
  const kinds = describeAccept(accept).replace(/, ([^,]*)$/, " or $1");
  const size = `up to ${formatBytes(maxSizeBytes)}${maxFiles > 1 ? " each" : ""}`;
  const count = maxFiles > 1 ? `, at most ${maxFiles} files` : "";
  return `${kinds}, ${size}${count}.`;
}

/** Why the browser-side check refused a file, in plain words. `code` is react-dropzone's. */
export function rejectionMessage(code: string, limits: UploadLimits): string {
  switch (code) {
    case "file-too-large":
      return `Too large. The limit is ${formatBytes(limits.maxSizeBytes)}.`;
    case "file-too-small":
      return "This file is empty.";
    case "file-invalid-type":
      return `Not a supported type. Use ${describeAccept(limits.accept).replace(/, ([^,]*)$/, " or $1")}.`;
    case "too-many-files":
      return limits.maxFiles > 1
        ? `Too many files. Add at most ${limits.maxFiles} at a time.`
        : "Only one file can be added here.";
    default:
      return "This file can't be used.";
  }
}

export interface FileProblem {
  /** The file name as the user sees it. */
  name: string;
  message: string;
}
