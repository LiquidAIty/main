/**
 * Entity: KnowGraph
 * Relationship: Submits a Project PDF to source-passage indexing and reports import status without claiming verified Knows or graph relationships were created.
 * Entity: Main Attachments
 * Relationship: Routes images selected from the same picker to the conversation's existing image validator.
 */

import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { applicationFetch } from '../../lib/applicationApi';

type UploadAttachmentProps = {
  knowledgeProjectId: string;
  disabled?: boolean;
  imageTypes?: string[];
  onImages?: (files: File[]) => void;
};

function buildDocumentId(file: File): string {
  const base = file.name
    .replace(/\.[^.]+$/, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 96);
  return `pdf:${base || "attachment"}`;
}

function isPdfFile(file: File): boolean {
  const name = String(file.name || "").toLowerCase();
  const type = String(file.type || "").toLowerCase();
  return name.endsWith(".pdf") || type.includes("pdf");
}

async function readJsonSafely(res: Response): Promise<any | null> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

async function postKnowgraphIngest(file: File, projectId: string): Promise<{
  response: Response;
  payload: any | null;
}> {
  const formData = new FormData();
  const documentId = buildDocumentId(file);
  formData.append("file", file);
  formData.append("project_id", projectId);
  formData.append("document_id", documentId);

  const response = await applicationFetch("/api/knowgraph/ingest", {
    method: "POST",
    body: formData,
    credentials: "include",
  });
  const payload = await readJsonSafely(response);
  return { response, payload };
}

function formatUploadError(endpoint: string, status: number, code: string): string {
  return `${endpoint} | ${status} | ${code || "request_failed"}`;
}

function normalizeIngestErrorMessage(payload: any, status: number): string {
  if (status === 413) {
    return "Upload too large: the server rejected the PDF request body before KnowGraph ingest could start.";
  }
  if (status === 401) {
    return "Your Project session is not authorized to import knowledge. Sign in again before retrying.";
  }
  const code = typeof payload?.error?.code === "string" ? payload.error.code : "";
  if (code === "knowgraph_ingest_rate_limited") {
    return "KnowGraph ingest failed: configured provider/model is rate limited or out of quota. No provider fallback was used.";
  }
  if (code === "knowgraph_ingest_provider_authorization_failed") {
    return "KnowGraph ingest was refused by the configured provider.";
  }
  if (code === "knowgraph_ingest_provider_timeout") {
    return "KnowGraph ingest timed out at the configured provider.";
  }
  if (code === "knowgraph_ingest_unavailable") {
    return "KnowGraph ingest service is unavailable.";
  }
  return formatUploadError("/api/knowgraph/ingest", status, code);
}

export default function UploadAttachment({
  knowledgeProjectId,
  disabled = false,
  imageTypes,
  onImages,
}: UploadAttachmentProps) {
  const [uploading, setUploading] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [toastType, setToastType] = useState<"ok" | "error">("ok");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 2200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const openPicker = () => {
    if (disabled || uploading) return;
    inputRef.current?.click();
  };

  const clearInput = () => {
    if (inputRef.current) {
      inputRef.current.value = "";
    }
  };

  const handleFileSelected = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    const documents = onImages ? files.filter(isPdfFile) : files;
    if (documents.length > 1) {
      setToastType("error");
      setToast("Select one PDF at a time.");
      clearInput();
      return;
    }
    if (onImages && files.length > documents.length) {
      onImages(files.filter(file => !isPdfFile(file)));
      clearInput();
    }
    const file = documents[0];
    if (!file) return;

    if (!isPdfFile(file)) {
      setToastType("error");
      setToast("Only PDF files are supported for knowledge import.");
      clearInput();
      return;
    }

    if (!knowledgeProjectId) {
      setToastType("error");
      setToast("Select a project before importing knowledge.");
      clearInput();
      return;
    }

    setUploading(true);
    try {
      const { response, payload } = await postKnowgraphIngest(
        file,
        knowledgeProjectId,
      );

      if (!response.ok) {
        const message = normalizeIngestErrorMessage(payload, response.status);
        setToastType("error");
        setToast(message);
        return;
      }

      setToastType("ok");
      const passageCount = Number(payload?.passage_count || 0);
      setToast(`Document indexed (${passageCount} passages)`);
    } catch {
      setToastType("error");
      setToast("KnowGraph ingest request could not reach the application.");
    } finally {
      setUploading(false);
      clearInput();
    }
  };

  return (
    <div style={{ position: "relative", display: "inline-flex" }}>
      <button
        type="button"
        onClick={openPicker}
        disabled={disabled || uploading}
        aria-label={uploading ? "Indexing Project PDF" : onImages ? "Attach images or import a PDF" : "Import PDF to Project knowledge"}
        title={uploading ? "Indexing Project PDF" : onImages ? "Attach images to the message or import a PDF to Project knowledge" : "Import PDF to Project knowledge"}
        data-no-surface-promote="true"
        style={{
          width: 36,
          height: 36,
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          border: "1px solid rgba(255,255,255,0.05)",
          borderRadius: 10,
          background: uploading ? "rgba(79,162,173,0.16)" : "rgba(255,255,255,0.02)",
          color: "rgba(224,222,213,0.9)",
          boxShadow: "none",
          opacity: disabled || uploading ? 0.65 : 1,
          transition: "background 120ms ease, border-color 120ms ease",
        }}
      >
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M12 5v14" />
          <path d="M5 12h14" />
        </svg>
      </button>
      <input
        ref={inputRef}
        type="file"
        aria-label={onImages ? "Images or PDF" : undefined}
        multiple={Boolean(onImages)}
        accept={[".pdf", "application/pdf", ...(imageTypes ?? [])].join(",")}
        style={{ display: "none" }}
        onChange={handleFileSelected}
      />
      {toast && (
        <div
          role="status"
          style={{
            position: "absolute",
            bottom: "calc(100% + 8px)",
            left: 0,
            background: toastType === "ok" ? "#183122" : "#3A1B1B",
            border: toastType === "ok" ? "1px solid #2F8F6A" : "1px solid #A95656",
            borderRadius: 8,
            color: toastType === "ok" ? "#D7FFE8" : "#FFE3E3",
            fontSize: 12,
            padding: "6px 8px",
            whiteSpace: "nowrap",
            zIndex: 10,
          }}
        >
          {toast}
        </div>
      )}
    </div>
  );
}
