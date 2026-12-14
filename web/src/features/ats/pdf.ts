// What: draws one page of a PDF onto a canvas with pdf.js, for CV Studio's page preview.
// Why: pdf.js is large, so it is loaded with a dynamic import the first time a preview is
//      shown — it is in no other page's bundle — and its worker is a file bundled with the
//      app (never a CDN). Callers only see this small interface, so tests replace it.
// Used by: DocumentPreview.tsx.

import type * as PdfJsModule from "pdfjs-dist";

export interface PdfFile {
  pageCount: number;
  /**
   * Draws page `pageNumber` (from 1) `cssWidth` CSS pixels wide, sharp on this screen.
   * Resolves when drawn; a later call for the same canvas cancels this one.
   */
  render: (pageNumber: number, canvas: HTMLCanvasElement, cssWidth: number) => Promise<void>;
  destroy: () => void;
}

// A type-only import: erased from the bundle, so pdf.js still loads only via `import()`.
type PdfJs = typeof PdfJsModule;
type RenderTask = ReturnType<Awaited<ReturnType<PdfJsDocument["getPage"]>>["render"]>;
type PdfJsDocument = Awaited<ReturnType<PdfJs["getDocument"]>["promise"]>;

let pdfjs: Promise<PdfJs> | null = null;

function loadPdfJs(): Promise<PdfJs> {
  pdfjs ??= import("pdfjs-dist").then((module) => {
    if (!module.GlobalWorkerOptions.workerPort) {
      module.GlobalWorkerOptions.workerPort = new Worker(
        new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url),
        { type: "module" },
      );
    }
    return module;
  });
  return pdfjs;
}

/** Opens a PDF from its bytes. Rejects when pdf.js cannot read it. */
export async function openPdf(data: ArrayBuffer): Promise<PdfFile> {
  const { getDocument } = await loadPdfJs();
  // pdf.js takes ownership of the buffer it is given: pass a copy, the cache keeps the original.
  const task = getDocument({ data: new Uint8Array(data.slice(0)), enableXfa: false });
  const document = await task.promise;
  const renders = new WeakMap<HTMLCanvasElement, RenderTask>();

  return {
    pageCount: document.numPages,
    async render(pageNumber, canvas, cssWidth) {
      renders.get(canvas)?.cancel();
      const page = await document.getPage(pageNumber);
      const ratio = window.devicePixelRatio || 1;
      const unscaled = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: (cssWidth / unscaled.width) * ratio });
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      const render = page.render({ canvas, viewport });
      renders.set(canvas, render);
      try {
        await render.promise;
      } finally {
        if (renders.get(canvas) === render) renders.delete(canvas);
      }
    },
    destroy() {
      void task.destroy();
    },
  };
}

/** True for pdf.js's "a newer render replaced this one" rejection (not a failure). */
export function isCancelled(error: unknown): boolean {
  return error instanceof Error && error.name === "RenderingCancelledException";
}
