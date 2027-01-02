/**
 * Entity: KnowGraph
 * Relationship: Submits a Project PDF to source-passage indexing and reports import status without claiming verified Knows or graph relationships were created.
 * Entity: Main Attachments
 * Relationship: Routes images to the conversation's image validator, text and Markdown files to the chat attachment callback, and PDFs to source-passage indexing.
 */

import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { applicationFetch } from '../../lib/applicationApi';

type UploadAttachmentProps = {
  knowledgeProjectId: string;
  disabled?: boolean;
  imageTypes?: string[];
  onImages?: (files: File[]) => void;
  onTextFiles?: (files: File[]) => void;
};

export const ATTACHMENT_TEXT_EXTENSIONS = [
  ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".tsv", ".log",
  ".xml", ".html", ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".sh", ".ps1",
  ".sql", ".toml", ".ini", ".rst",
];
const TEXT_MIME_TYPES = [
  "text/plain", "text/markdown", "text/csv", "text/xml",
  "application/json", "application/x-yaml", "application/xml", "application/sql",
];
const TEXT_FILE_ACCEPT = [...ATTACHMENT_TEXT_EXTENSIONS, ...TEXT_MIME_TYPES];
const menuItemStyle = {
  display: "grid",
  gap: 2,
  width: "100%",
  padding: "8px 9px",
  border: 0,
  borderRadius: 7,
  background: "transparent",
  color: "#e0ded5",
  textAlign: "left",
  cursor: "pointer",
  fontSize: 12,
} as const;
const menuDetailStyle = {
  color: "rgba(215,224,234,.6)",
  fontSize: 10,
} as const;

function isImageFile(file: File): boolean {
  const name = String(file.name || "").toLowerCase();
  const type = String(file.type || "").toLowerCase();
  return type.startsWith("image/") || /\.(png|jpe?g|webp|gif)$/i.test(name);
}

function isTextFile(file: File): boolean {
  const name = String(file.name || "").toLowerCase();
  const type = String(file.type || "").toLowerCase();
  return ATTACHMENT_TEXT_EXTENSIONS.some(extension => name.endsWith(extension))
    || TEXT_MIME_TYPES.includes(type)
    || type.startsWith("text/");
}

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
  onTextFiles,
}: UploadAttachmentProps) {
  const chatAttachments = Boolean(onImages || onTextFiles);
  const [uploading, setUploading] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [toastType, setToastType] = useState<"ok" | "error">("ok");
  const [menuOpen, setMenuOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const knowledgeInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 2200);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [menuOpen]);

  const openPicker = () => {
    if (disabled || uploading) return;
    if (chatAttachments) {
      setMenuOpen((open) => !open);
      return;
    }
    knowledgeInputRef.current?.click();
  };

  const openChatFiles = () => {
    if (disabled || uploading) return;
    setMenuOpen(false);
    chatInputRef.current?.click();
  };

  const openKnowledgeImport = () => {
    if (disabled || uploading) return;
    setMenuOpen(false);
    knowledgeInputRef.current?.click();
  };

  const clearInput = () => {
    if (chatInputRef.current) chatInputRef.current.value = "";
    if (knowledgeInputRef.current) knowledgeInputRef.current.value = "";
  };

  const handleChatFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    clearInput();
    if (!files.length) return;
    const images = onImages ? files.filter(isImageFile) : [];
    const texts = onTextFiles ? files.filter(file => !isImageFile(file) && isTextFile(file)) : [];
    const known = new Set([...images, ...texts]);
    const unknown = files.filter(file => !known.has(file));
    if (unknown.length) {
      setToastType("error");
      setToast("Choose images, text, or Markdown files for the message. Import a PDF separately.");
      return;
    }
    if (images.length) onImages?.(images);
    if (texts.length) onTextFiles?.(texts);
  };

  const importPdf = async (file: File) => {
    if (!knowledgeProjectId) {
      setToastType("error");
      setToast("Select a project before importing knowledge.");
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

  const handleKnowledgeFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    clearInput();
    if (files.length !== 1 || !isPdfFile(files[0])) {
      setToastType("error");
      setToast("Select one PDF to import to Project knowledge.");
      return;
    }
    await importPdf(files[0]);
  };

  return (
    <div ref={rootRef} style={{ position: "relative", display: "inline-flex" }}>
      <button
        type="button"
        onClick={openPicker}
        disabled={disabled || uploading}
        aria-label={uploading ? "Indexing Project PDF" : chatAttachments ? "Add attachment" : "Import PDF to Project knowledge"}
        title={uploading ? "Indexing Project PDF" : chatAttachments ? "Attach files or import a PDF to Project knowledge" : "Import PDF to Project knowledge"}
        aria-haspopup={chatAttachments ? "menu" : undefined}
        aria-expanded={chatAttachments ? menuOpen : undefined}
        data-no-surface-promote="true"
        style={{
          width: 36,
          height: 36,
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          border: "1px solid rgba(255,255,255,0.12)",
          borderRadius: "50%",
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
      {menuOpen && chatAttachments ? (
        <div
          role="menu"
          aria-label="Attachment options"
          style={{
            position: "absolute",
            bottom: "calc(100% + 8px)",
            left: 0,
            width: 236,
            display: "grid",
            gap: 4,
            padding: 6,
            borderRadius: 10,
            border: "1px solid rgba(255,255,255,0.12)",
            background: "rgba(18,22,27,.98)",
            boxShadow: "0 14px 34px rgba(0,0,0,.35)",
            zIndex: 30,
          }}
        >
          <button type="button" role="menuitem" onClick={openChatFiles}
            style={menuItemStyle}>
            <span>Attach files</span>
            <small style={menuDetailStyle}>Images, text, Markdown, code</small>
          </button>
          <button type="button" role="menuitem" onClick={openKnowledgeImport}
            style={menuItemStyle}>
            <span>Import PDF to Project knowledge</span>
            <small style={menuDetailStyle}>Index a PDF into KnowGraph</small>
          </button>
        </div>
      ) : null}
      {chatAttachments ? (
        <input
          ref={chatInputRef}
          type="file"
          aria-label="Chat attachment files"
          multiple
          accept={[
            ...(onImages ? (imageTypes?.length ? imageTypes : ["image/*"]) : []),
            ...(onTextFiles ? TEXT_FILE_ACCEPT : []),
          ].join(",")}
          style={{ display: "none" }}
          onChange={handleChatFiles}
        />
      ) : null}
      <input
        ref={knowledgeInputRef}
        type="file"
        aria-label="PDF for Project knowledge"
        accept=".pdf,application/pdf"
        style={{ display: "none" }}
        onChange={handleKnowledgeFile}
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
