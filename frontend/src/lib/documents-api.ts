import { apiFetch, authHeaders, getBase } from './api';

export const SUPPORTED_DOCUMENT_EXTENSIONS = [
  '.pdf',
  '.docx',
  '.xlsx',
  '.txt',
  '.md',
] as const;

export const SUPPORTED_DOCUMENT_ACCEPT = SUPPORTED_DOCUMENT_EXTENSIONS.join(',');
export const MAX_DOCUMENT_BYTES = 50 * 1024 * 1024; // 50 MB

export interface IngestDocumentsResponse {
  chunks_added: number;
  source: string;
}

export interface DocumentSummary {
  doc_id: string;
  filename: string;
  title: string;
  doc_type: string;
  chunk_count: number;
  status: 'indexed' | 'empty' | string;
  created_at: number;
  size_bytes?: number | null;
}

export interface DocumentSearchHit {
  doc_id: string;
  source_document: string;
  doc_type: string;
  chunk_index: number;
  text: string;
  page_number?: number | null;
  sheet_name?: string | null;
  score?: number | null;
  score_type?: string | null;
}

export interface DocumentSearchResponse {
  query: string;
  answer?: string | null;
  answer_error?: string | null;
  retrieval_method: string;
  results: DocumentSearchHit[];
}

export interface DocumentDeleteResponse {
  deleted: boolean;
  doc_id: string;
  chunks_deleted: number;
}

/**
 * Validate selected files against supported extensions and the 50 MB cap.
 * Returns an error message string if invalid, or null if all files are valid.
 */
export function validateDocumentFiles(files: File[]): string | null {
  if (files.length === 0) {
    return 'Please select at least one document to upload.';
  }

  const allowed = new Set<string>(SUPPORTED_DOCUMENT_EXTENSIONS);
  for (const file of files) {
    const dotIdx = file.name.lastIndexOf('.');
    const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : '';
    if (!allowed.has(ext)) {
      return `Unsupported file "${file.name}". Supported formats: PDF, DOCX, XLSX, TXT, MD.`;
    }
    if (file.size > MAX_DOCUMENT_BYTES) {
      const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
      return `File "${file.name}" (${sizeMb} MB) exceeds the 50 MB size limit.`;
    }
  }
  return null;
}

/**
 * Upload one or more documents via multipart/form-data to
 * POST /v1/connectors/upload/ingest/files with upload progress reporting.
 */
export function uploadDocuments(
  files: File[],
  options: {
    title?: string;
    onProgress?: (percent: number) => void;
  } = {},
): Promise<IngestDocumentsResponse> {
  const validationError = validateDocumentFiles(files);
  if (validationError) {
    return Promise.reject(new Error(validationError));
  }

  return new Promise((resolve, reject) => {
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file);
    }
    if (options.title && options.title.trim()) {
      formData.append('title', options.title.trim());
    }

    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${getBase()}/v1/connectors/upload/ingest/files`);

    const headers = authHeaders();
    for (const [key, value] of Object.entries(headers)) {
      xhr.setRequestHeader(key, value);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        options.onProgress?.(pct);
      }
    };

    xhr.onload = () => {
      let parsed: any = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = null;
      }

      if (xhr.status >= 200 && xhr.status < 300 && parsed) {
        options.onProgress?.(100);
        resolve(parsed as IngestDocumentsResponse);
      } else {
        const detail =
          parsed?.detail ||
          xhr.statusText ||
          `Upload failed with status ${xhr.status}`;
        reject(new Error(String(detail)));
      }
    };

    xhr.onerror = () => {
      reject(new Error('Network error while uploading document(s) to backend.'));
    };

    xhr.onabort = () => {
      reject(new Error('Upload was cancelled.'));
    };

    xhr.send(formData);
  });
}

export async function listDocuments(): Promise<DocumentSummary[]> {
  const res = await apiFetch('/v1/connectors/upload/documents');
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to list documents (${res.status})`);
  }
  const data = await res.json();
  return Array.isArray(data.documents) ? data.documents : [];
}

export async function searchDocuments(
  query: string,
  topK: number = 5,
  docId?: string,
): Promise<DocumentSearchResponse> {
  const res = await apiFetch('/v1/connectors/upload/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      query,
      top_k: topK,
      doc_id: docId || undefined,
      generate_answer: true,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Document search failed (${res.status})`);
  }
  return res.json();
}

export async function deleteDocument(docId: string): Promise<DocumentDeleteResponse> {
  const res = await apiFetch(
    `/v1/connectors/upload/documents/${encodeURIComponent(docId)}`,
    { method: 'DELETE' },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Failed to delete document (${res.status})`);
  }
  return res.json();
}
