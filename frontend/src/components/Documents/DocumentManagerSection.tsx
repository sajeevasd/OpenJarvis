import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  FileText,
  Upload,
  Search,
  RefreshCw,
  Trash2,
  Loader2,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  BookOpen,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  SUPPORTED_DOCUMENT_ACCEPT,
  deleteDocument,
  listDocuments,
  searchDocuments,
  uploadDocuments,
  validateDocumentFiles,
} from '../../lib/documents-api';
import type {
  DocumentSearchResponse,
  DocumentSummary,
} from '../../lib/documents-api';

function formatBytes(bytes?: number | null): string {
  if (bytes == null || !Number.isFinite(bytes)) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function DocumentManagerSection() {
  // Upload state
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [customTitle, setCustomTitle] = useState('');
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [uploadStatus, setUploadStatus] = useState<{
    type: 'success' | 'error';
    message: string;
  } | null>(null);

  // Library state
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [docsError, setDocsError] = useState('');
  const [filterText, setFilterText] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Search / Q&A state
  const [query, setQuery] = useState('');
  const [scopeDocId, setScopeDocId] = useState<string>('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState('');
  const [searchResponse, setSearchResponse] = useState<DocumentSearchResponse | null>(null);

  const loadDocuments = useCallback(async () => {
    setLoadingDocs(true);
    setDocsError('');
    try {
      const docs = await listDocuments();
      setDocuments(docs);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load indexed documents';
      setDocsError(msg);
    } finally {
      setLoadingDocs(false);
    }
  }, []);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files || []);
    setUploadStatus(null);
    setUploadProgress(0);
    if (picked.length === 0) {
      setSelectedFiles([]);
      return;
    }
    const validationError = validateDocumentFiles(picked);
    if (validationError) {
      setSelectedFiles([]);
      setUploadStatus({ type: 'error', message: validationError });
      toast.error(validationError);
      return;
    }
    setSelectedFiles(picked);
  };

  const handleUpload = async () => {
    const validationError = validateDocumentFiles(selectedFiles);
    if (validationError) {
      setUploadStatus({ type: 'error', message: validationError });
      toast.error(validationError);
      return;
    }

    setUploading(true);
    setUploadProgress(0);
    setUploadStatus(null);
    try {
      const res = await uploadDocuments(selectedFiles, {
        title: customTitle.trim() || undefined,
        onProgress: (pct) => setUploadProgress(pct),
      });
      const msg = `Indexed ${res.chunks_added} chunk${res.chunks_added === 1 ? '' : 's'} from ${selectedFiles.length} file${selectedFiles.length === 1 ? '' : 's'}.`;
      setUploadStatus({ type: 'success', message: msg });
      toast.success(msg);
      setSelectedFiles([]);
      setCustomTitle('');
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      await loadDocuments();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Document upload failed';
      setUploadStatus({ type: 'error', message: msg });
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (doc: DocumentSummary) => {
    setDeletingId(doc.doc_id);
    try {
      const res = await deleteDocument(doc.doc_id);
      toast.success(
        `Deleted "${doc.filename}" (${res.chunks_deleted} chunk${res.chunks_deleted === 1 ? '' : 's'}).`,
      );
      setConfirmDeleteId(null);
      if (scopeDocId === doc.doc_id) {
        setScopeDocId('');
      }
      await loadDocuments();
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to delete document';
      toast.error(msg);
    } finally {
      setDeletingId(null);
    }
  };

  const handleSearch = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    setSearching(true);
    setSearchError('');
    try {
      const res = await searchDocuments(trimmed, 5, scopeDocId || undefined);
      setSearchResponse(res);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Document search failed';
      setSearchError(msg);
      setSearchResponse(null);
      toast.error(msg);
    } finally {
      setSearching(false);
    }
  };

  const filteredDocuments = useMemo(() => {
    const term = filterText.trim().toLowerCase();
    if (!term) return documents;
    return documents.filter(
      (doc) =>
        doc.filename.toLowerCase().includes(term) ||
        doc.title.toLowerCase().includes(term) ||
        doc.doc_type.toLowerCase().includes(term),
    );
  }, [documents, filterText]);

  return (
    <div className="space-y-5">
      {/* Upload Card */}
      <section
        className="rounded-xl p-5"
        style={{
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
        }}
      >
        <div className="flex items-start justify-between gap-4 mb-4">
          <div className="flex items-center gap-3">
            <div
              className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0"
              style={{ background: 'var(--color-accent-purple-subtle)' }}
            >
              <Upload size={18} style={{ color: 'var(--color-accent-purple)' }} />
            </div>
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>
                Upload Documents
              </h2>
              <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
                Supported formats: PDF, DOCX, XLSX, TXT, MD &bull; Max 50 MB per file &bull; Stored locally
              </p>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-3">
          <div className="md:col-span-2">
            <label
              htmlFor="doc-manager-file-input"
              className="block text-xs mb-1"
              style={{ color: 'var(--color-text-secondary)' }}
            >
              Select one or more files
            </label>
            <input
              ref={fileInputRef}
              id="doc-manager-file-input"
              type="file"
              multiple
              accept={SUPPORTED_DOCUMENT_ACCEPT}
              onChange={handleFileChange}
              disabled={uploading}
              className="w-full text-xs rounded-md px-2.5 py-2 cursor-pointer"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            />
          </div>
          <div>
            <label
              htmlFor="doc-manager-title-input"
              className="block text-xs mb-1"
              style={{ color: 'var(--color-text-secondary)' }}
            >
              Optional label / title
            </label>
            <input
              id="doc-manager-title-input"
              type="text"
              value={customTitle}
              onChange={(e) => setCustomTitle(e.target.value)}
              placeholder="Defaults to filename"
              disabled={uploading}
              className="w-full text-xs rounded-md px-2.5 py-2"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            />
          </div>
        </div>

        {selectedFiles.length > 0 && (
          <div
            className="rounded-md px-3 py-2 mb-3 text-xs flex flex-wrap gap-2"
            style={{
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              color: 'var(--color-text-secondary)',
            }}
          >
            {selectedFiles.map((file) => (
              <span key={`${file.name}-${file.size}`} className="inline-flex items-center gap-1">
                <FileText size={12} />
                <span style={{ color: 'var(--color-text)' }}>{file.name}</span>
                <span>({formatBytes(file.size)})</span>
              </span>
            ))}
          </div>
        )}

        {uploading && (
          <div className="mb-3">
            <div className="flex items-center justify-between text-xs mb-1" style={{ color: 'var(--color-text-secondary)' }}>
              <span>Uploading and indexing...</span>
              <span>{uploadProgress}%</span>
            </div>
            <div
              className="w-full h-1.5 rounded-full overflow-hidden"
              style={{ background: 'var(--color-bg)' }}
            >
              <div
                className="h-full transition-all duration-150"
                style={{
                  width: `${uploadProgress}%`,
                  background: 'var(--color-accent-purple)',
                }}
              />
            </div>
          </div>
        )}

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleUpload}
            disabled={uploading || selectedFiles.length === 0}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-xs font-medium cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            style={{
              background: 'var(--color-accent-purple)',
              color: 'var(--color-on-accent)',
            }}
          >
            {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
            {uploading ? 'Uploading...' : 'Upload & Index'}
          </button>

          {uploadStatus && (
            <div
              role="status"
              className="inline-flex items-center gap-1.5 text-xs"
              style={{
                color:
                  uploadStatus.type === 'success'
                    ? 'var(--color-success)'
                    : 'var(--color-error)',
              }}
            >
              {uploadStatus.type === 'success' ? (
                <CheckCircle2 size={14} />
              ) : (
                <AlertCircle size={14} />
              )}
              <span>{uploadStatus.message}</span>
            </div>
          )}
        </div>
      </section>

      {/* Ask / Search Documents Card */}
      <section
        className="rounded-xl p-5"
        style={{
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
        }}
      >
        <div className="flex items-center gap-3 mb-3">
          <div
            className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: 'var(--color-accent-purple-subtle)' }}
          >
            <Sparkles size={18} style={{ color: 'var(--color-accent-purple)' }} />
          </div>
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>
              Ask Your Documents
            </h2>
            <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
              Search indexed documents with natural-language questions and inspect source citations.
            </p>
          </div>
        </div>

        <form onSubmit={handleSearch} className="flex flex-col sm:flex-row gap-2 mb-3">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Ask a question about your uploaded documents..."
            aria-label="Ask a question about your uploaded documents"
            className="flex-1 text-xs rounded-md px-3 py-2"
            style={{
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              color: 'var(--color-text)',
            }}
          />
          <select
            value={scopeDocId}
            onChange={(e) => setScopeDocId(e.target.value)}
            aria-label="Filter search by document"
            className="text-xs rounded-md px-2.5 py-2"
            style={{
              background: 'var(--color-bg)',
              border: '1px solid var(--color-border)',
              color: 'var(--color-text)',
            }}
          >
            <option value="">All documents ({documents.length})</option>
            {documents.map((doc) => (
              <option key={doc.doc_id} value={doc.doc_id}>
                {doc.filename}
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={searching || !query.trim()}
            className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-md text-xs font-medium cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
            style={{
              background: 'var(--color-accent-purple)',
              color: 'var(--color-on-accent)',
            }}
          >
            {searching ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}
            {searching ? 'Searching...' : 'Search'}
          </button>
        </form>

        {searchError && (
          <div className="text-xs flex items-center gap-1.5 mb-2" style={{ color: 'var(--color-error)' }}>
            <AlertCircle size={14} />
            <span>{searchError}</span>
          </div>
        )}

        {searchResponse && (
          <div className="space-y-3 mt-3">
            {searchResponse.answer && (
              <div
                className="rounded-lg p-3.5 text-xs leading-relaxed"
                style={{
                  background: 'var(--color-bg)',
                  border: '1px solid var(--color-border)',
                  color: 'var(--color-text)',
                }}
              >
                <div className="font-semibold mb-1 flex items-center gap-1.5" style={{ color: 'var(--color-accent-purple)' }}>
                  <BookOpen size={13} />
                  <span>Answer</span>
                </div>
                <div className="whitespace-pre-wrap">{searchResponse.answer}</div>
              </div>
            )}

            {searchResponse.answer_error && (
              <div className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
                Answer generation unavailable ({searchResponse.answer_error}). Showing matching excerpts below.
              </div>
            )}

            {searchResponse.results.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>
                  Retrieved Excerpts ({searchResponse.results.length}) &bull; Method: {searchResponse.retrieval_method}
                </div>
                {searchResponse.results.map((hit, idx) => (
                  <div
                    key={`${hit.doc_id}-${hit.chunk_index}-${idx}`}
                    className="rounded-lg p-3 text-xs"
                    style={{
                      background: 'var(--color-bg)',
                      border: '1px solid var(--color-border)',
                    }}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold" style={{ color: 'var(--color-text)' }}>
                          {hit.source_document}
                        </span>
                        <span
                          className="px-1.5 py-0.5 rounded text-[10px] uppercase font-medium"
                          style={{
                            background: 'var(--color-surface)',
                            border: '1px solid var(--color-border)',
                            color: 'var(--color-text-secondary)',
                          }}
                        >
                          {hit.doc_type}
                        </span>
                        {hit.page_number != null && (
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px]"
                            style={{
                              background: 'var(--color-accent-purple-subtle)',
                              color: 'var(--color-accent-purple)',
                            }}
                          >
                            Page {hit.page_number}
                          </span>
                        )}
                        {hit.sheet_name && (
                          <span
                            className="px-1.5 py-0.5 rounded text-[10px]"
                            style={{
                              background: 'var(--color-accent-purple-subtle)',
                              color: 'var(--color-accent-purple)',
                            }}
                          >
                            Sheet: {hit.sheet_name}
                          </span>
                        )}
                      </div>
                      {hit.score != null && (
                        <span style={{ color: 'var(--color-text-secondary)' }}>
                          Score ({hit.score_type || 'retrieval'}): {hit.score.toFixed(3)}
                        </span>
                      )}
                    </div>
                    <p
                      className="whitespace-pre-wrap leading-relaxed"
                      style={{ color: 'var(--color-text-secondary)' }}
                    >
                      {hit.text}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Indexed Document Library Card */}
      <section
        className="rounded-xl p-5"
        style={{
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border)',
        }}
      >
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text)' }}>
              Indexed Documents ({documents.length})
            </h2>
            <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
              Manage documents indexed into your local KnowledgeStore.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search
                size={13}
                className="absolute left-2.5 top-1/2 -translate-y-1/2"
                style={{ color: 'var(--color-text-tertiary)' }}
              />
              <input
                type="text"
                value={filterText}
                onChange={(e) => setFilterText(e.target.value)}
                placeholder="Filter documents..."
                aria-label="Filter indexed documents"
                className="text-xs rounded-md pl-8 pr-3 py-1.5"
                style={{
                  background: 'var(--color-bg)',
                  border: '1px solid var(--color-border)',
                  color: 'var(--color-text)',
                }}
              />
            </div>
            <button
              type="button"
              onClick={loadDocuments}
              disabled={loadingDocs}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs cursor-pointer disabled:opacity-50"
              style={{
                background: 'var(--color-bg)',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text)',
              }}
            >
              <RefreshCw size={13} className={loadingDocs ? 'animate-spin' : ''} />
              Refresh
            </button>
          </div>
        </div>

        {docsError && (
          <div className="text-xs flex items-center gap-1.5 mb-3" style={{ color: 'var(--color-error)' }}>
            <AlertCircle size={14} />
            <span>{docsError}</span>
          </div>
        )}

        {loadingDocs ? (
          <div className="flex items-center gap-2 text-xs py-4" style={{ color: 'var(--color-text-secondary)' }}>
            <Loader2 size={14} className="animate-spin" />
            <span>Loading indexed documents...</span>
          </div>
        ) : filteredDocuments.length === 0 ? (
          <div
            className="rounded-lg p-6 text-center text-xs"
            style={{
              background: 'var(--color-bg)',
              border: '1px dashed var(--color-border)',
              color: 'var(--color-text-secondary)',
            }}
          >
            {documents.length === 0
              ? 'No documents uploaded yet. Upload a PDF, DOCX, XLSX, TXT, or MD file above.'
              : 'No documents match your filter.'}
          </div>
        ) : (
          <div className="space-y-2">
            {filteredDocuments.map((doc) => {
              const isConfirming = confirmDeleteId === doc.doc_id;
              const isDeleting = deletingId === doc.doc_id;
              return (
                <div
                  key={doc.doc_id}
                  className="rounded-lg px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                  style={{
                    background: 'var(--color-bg)',
                    border: '1px solid var(--color-border)',
                  }}
                >
                  <div className="min-w-0 flex items-center gap-3">
                    <FileText size={16} style={{ color: 'var(--color-accent-purple)' }} className="shrink-0" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold truncate" style={{ color: 'var(--color-text)' }}>
                          {doc.filename}
                        </span>
                        <span
                          className="px-1.5 py-0.5 rounded text-[10px] uppercase font-medium"
                          style={{
                            background: 'var(--color-surface)',
                            border: '1px solid var(--color-border)',
                            color: 'var(--color-text-secondary)',
                          }}
                        >
                          {doc.doc_type}
                        </span>
                        <span
                          className="px-1.5 py-0.5 rounded text-[10px] font-medium"
                          style={{
                            background:
                              doc.status === 'indexed'
                                ? 'color-mix(in srgb, var(--color-success) 15%, transparent)'
                                : 'var(--color-surface)',
                            color:
                              doc.status === 'indexed'
                                ? 'var(--color-success)'
                                : 'var(--color-text-secondary)',
                          }}
                        >
                          {doc.status}
                        </span>
                      </div>
                      <div className="text-[11px] mt-0.5" style={{ color: 'var(--color-text-secondary)' }}>
                        {doc.chunk_count} chunk{doc.chunk_count === 1 ? '' : 's'}
                        {doc.size_bytes != null ? ` • ${formatBytes(doc.size_bytes)}` : ''}
                        {doc.title && doc.title !== doc.filename ? ` • Label: ${doc.title}` : ''}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {isConfirming ? (
                      <>
                        <button
                          type="button"
                          onClick={() => handleDelete(doc)}
                          disabled={isDeleting}
                          className="px-2.5 py-1 rounded text-xs font-medium cursor-pointer disabled:opacity-50"
                          style={{
                            background: 'var(--color-error)',
                            color: 'white',
                          }}
                        >
                          {isDeleting ? 'Deleting...' : 'Confirm Delete'}
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          disabled={isDeleting}
                          className="px-2.5 py-1 rounded text-xs cursor-pointer"
                          style={{
                            background: 'var(--color-surface)',
                            border: '1px solid var(--color-border)',
                            color: 'var(--color-text-secondary)',
                          }}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(doc.doc_id)}
                        aria-label={`Delete ${doc.filename}`}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-xs cursor-pointer"
                        style={{
                          background: 'var(--color-surface)',
                          border: '1px solid var(--color-border)',
                          color: 'var(--color-text-secondary)',
                        }}
                      >
                        <Trash2 size={12} />
                        Delete
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
