import { describe, it, expect } from 'vitest';
import {
  MAX_DOCUMENT_BYTES,
  validateDocumentFiles,
} from './documents-api';

function makeFile(name: string, sizeBytes: number): File {
  const file = new File(['x'], name, { type: 'application/octet-stream' });
  Object.defineProperty(file, 'size', { value: sizeBytes });
  return file;
}

describe('validateDocumentFiles', () => {
  it('accepts supported extensions within 50 MB', () => {
    const files = [
      makeFile('report.pdf', 1024),
      makeFile('memo.docx', 2048),
      makeFile('metrics.xlsx', 4096),
      makeFile('notes.txt', 512),
      makeFile('guide.md', 256),
    ];
    expect(validateDocumentFiles(files)).toBeNull();
  });

  it('rejects empty file list', () => {
    expect(validateDocumentFiles([])).toContain('Please select at least one');
  });

  it('rejects unsupported extensions', () => {
    const err = validateDocumentFiles([makeFile('malware.exe', 128)]);
    expect(err).toContain('Unsupported file');
    expect(err).toContain('PDF, DOCX, XLSX, TXT, MD');
  });

  it('rejects files exceeding 50 MB', () => {
    const err = validateDocumentFiles([
      makeFile('huge.pdf', MAX_DOCUMENT_BYTES + 1),
    ]);
    expect(err).toContain('exceeds the 50 MB size limit');
  });
});
