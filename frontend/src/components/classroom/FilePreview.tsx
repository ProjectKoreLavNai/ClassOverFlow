import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Download, X } from 'lucide-react';
import { saveDownload } from '../../utils/fileDownload';

const getPreviewType = (fileName: string, blob?: Blob) => {
  const extension = fileName.split('.').pop()?.toLowerCase();
  if (blob?.type.startsWith('image/')) return 'image';
  if (blob?.type === 'application/pdf' || extension === 'pdf') return 'pdf';
  if (['jpg', 'jpeg', 'png'].includes(extension ?? '')) return 'image';
  return null;
};

type PreviewResizeDirection = 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw';
interface PreviewBounds { left: number; top: number; width: number; height: number }
interface PreviewResizeStart extends PreviewBounds {
  direction: PreviewResizeDirection;
  pointerX: number;
  pointerY: number;
}

export interface FilePreviewProps {
  fileName: string;
  blob?: Blob;
  sourceUrl?: string;
  onDownload?: () => void;
  onClose: () => void;
}

export const FilePreview: React.FC<FilePreviewProps> = ({
  fileName,
  blob,
  sourceUrl,
  onDownload,
  onClose,
}) => {
  const [url, setUrl] = useState('');
  const [bounds, setBounds] = useState<PreviewBounds | null>(null);
  const resizeStart = useRef<PreviewResizeStart | null>(null);
  const previewType = getPreviewType(fileName, blob);

  useEffect(() => {
    if (!blob) {
      setUrl(sourceUrl ?? '');
      return;
    }
    const type = blob.type || (previewType === 'pdf' ? 'application/pdf' : 'image/jpeg');
    const objectUrl = URL.createObjectURL(blob.type ? blob : new Blob([blob], { type }));
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [blob, previewType, sourceUrl]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const beginResize = (direction: PreviewResizeDirection, event: React.PointerEvent<HTMLButtonElement>) => {
    event.preventDefault();
    const rect = event.currentTarget.parentElement?.getBoundingClientRect();
    if (!rect) return;
    resizeStart.current = {
      direction,
      pointerX: event.clientX,
      pointerY: event.clientY,
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setBounds({ left: rect.left, top: rect.top, width: rect.width, height: rect.height });
  };

  const resize = (event: React.PointerEvent<HTMLButtonElement>) => {
    const start = resizeStart.current;
    if (!start) return;
    const dx = event.clientX - start.pointerX;
    const dy = event.clientY - start.pointerY;
    const maxWidth = Math.max(0, window.innerWidth - 32);
    const maxHeight = Math.max(0, window.innerHeight - 32);
    const minWidth = Math.min(480, maxWidth);
    const minHeight = Math.min(360, maxHeight);
    let { left, top, width, height } = start;

    if (start.direction.includes('w')) {
      width = Math.min(Math.max(start.width - dx, minWidth), Math.min(maxWidth, start.left + start.width - 16));
      left = start.left + start.width - width;
    } else if (start.direction.includes('e')) {
      width = Math.min(Math.max(start.width + dx, minWidth), Math.min(maxWidth, window.innerWidth - 16 - start.left));
    }

    if (start.direction.includes('n')) {
      height = Math.min(Math.max(start.height - dy, minHeight), Math.min(maxHeight, start.top + start.height - 16));
      top = start.top + start.height - height;
    } else if (start.direction.includes('s')) {
      height = Math.min(Math.max(start.height + dy, minHeight), Math.min(maxHeight, window.innerHeight - 16 - start.top));
    }

    setBounds({ left, top, width, height });
  };

  const endResize = () => {
    resizeStart.current = null;
  };

  const resizeHandles: Array<{ direction: PreviewResizeDirection; label: string }> = [
    { direction: 'n', label: 'Resize preview from top' },
    { direction: 'ne', label: 'Resize preview from top right' },
    { direction: 'e', label: 'Resize preview from right' },
    { direction: 'se', label: 'Resize preview from bottom right' },
    { direction: 's', label: 'Resize preview from bottom' },
    { direction: 'sw', label: 'Resize preview from bottom left' },
    { direction: 'w', label: 'Resize preview from left' },
    { direction: 'nw', label: 'Resize preview from top left' },
  ];

  return createPortal(
    <div className="modal-overlay file-preview-overlay" onClick={onClose}>
      <section
        className="modal file-preview-modal"
        style={bounds ? { position: 'fixed', left: bounds.left, top: bounds.top, width: bounds.width, height: bounds.height } : undefined}
        role="dialog"
        aria-modal="true"
        aria-labelledby="file-preview-title"
        onClick={(event) => event.stopPropagation()}
      >
        <button
          type="button"
          className="btn btn-ghost btn-sm btn-icon modal-close"
          aria-label="Close preview"
          onClick={onClose}
        >
          <X size={18} aria-hidden="true" />
        </button>
        <h2 className="modal-title" id="file-preview-title">{fileName}</h2>
        <div className="file-preview-content">
          {!url ? (
            <p role="status">Preparing preview…</p>
          ) : previewType === 'image' ? (
            <img src={url} alt={`Preview of ${fileName}`} />
          ) : previewType === 'pdf' ? (
            <iframe src={url} title={`Preview of ${fileName}`} />
          ) : (
            <p>This file type can’t be previewed in the browser. Download the file to open it.</p>
          )}
        </div>
        <div className="modal-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              if (blob) saveDownload(blob, fileName);
              else onDownload?.();
            }}
          >
            <Download size={15} aria-hidden="true" /> Download
          </button>
          <button type="button" className="btn btn-primary" onClick={onClose}>Close</button>
        </div>
        {resizeHandles.map(({ direction, label }) => (
          <button
            key={direction}
            type="button"
            className={`file-preview-resize-handle file-preview-resize-${direction}`}
            aria-label={label}
            onPointerDown={(event) => beginResize(direction, event)}
            onPointerMove={resize}
            onPointerUp={endResize}
            onPointerCancel={endResize}
            onLostPointerCapture={endResize}
          />
        ))}
      </section>
    </div>,
    document.body,
  );
};
