import React, { useState } from 'react';
import { ChevronRight, Download, Eye, ExternalLink, FileText, Pencil, Send, Trash2, X } from 'lucide-react';
import type { CourseAnnouncement } from '../../patterns/facade/ClassroomAcademicFacade';
import api, {
  type BackendAnnouncementAttachment,
  type BackendComment,
} from '../../services/api';
import type { IUserSession } from '../../types/auth';
import { getInitials, getPersonTint } from '../../utils/courseTheme';
import { formatBytes } from '../../utils/assignmentFormat';
import { FilePreview } from './FilePreview';
import { AttachmentPicker } from './AttachmentPicker';
import { downloadFileUrl, saveDownload } from '../../utils/fileDownload';
import { HoldButton } from '../ui/HoldButton';

const INITIAL_VISIBLE_COMMENTS = 3;

interface Props {
  item: CourseAnnouncement;
  comments: BackendComment[];
  session: IUserSession | null;
  isCourseTeacher: boolean;
  canComment: boolean;
  onAnnouncementUpdated: (updated: {
    announcement_id: number;
    title?: string | null;
    content: string;
    attachments?: BackendAnnouncementAttachment[];
  }) => void;
  onAnnouncementDeleted: (announcementId: number) => void;
  onCommentAdded: (announcementId: number, comment: BackendComment) => void;
  onCommentUpdated: (announcementId: number, comment: BackendComment) => void;
  onCommentDeleted: (announcementId: number, commentId: number) => void;
}

export const AnnouncementCard: React.FC<Props> = React.memo(({
  item,
  comments,
  session,
  isCourseTeacher,
  canComment,
  onAnnouncementUpdated,
  onAnnouncementDeleted,
  onCommentAdded,
  onCommentUpdated,
  onCommentDeleted,
}) => {
  const announcementId = Number(item.id);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [isEditingAnnouncement, setIsEditingAnnouncement] = useState(false);
  const [editTitle, setEditTitle] = useState(item.title ?? '');
  const [editContent, setEditContent] = useState(item.content);
  const [editFiles, setEditFiles] = useState<File[]>([]);
  const [announcementActionError, setAnnouncementActionError] = useState<string | null>(null);
  const [announcementBusy, setAnnouncementBusy] = useState(false);

  const [commentDraft, setCommentDraft] = useState('');
  const [commentFeedback, setCommentFeedback] = useState<string | null>(null);
  const [submittingComment, setSubmittingComment] = useState(false);

  const [editingCommentId, setEditingCommentId] = useState<number | null>(null);
  const [editingCommentText, setEditingCommentText] = useState('');
  const [commentActionError, setCommentActionError] = useState<Record<number, string>>({});
  const [deletingCommentId, setDeletingCommentId] = useState<number | null>(null);
  const [pendingDeleteCommentId, setPendingDeleteCommentId] = useState<number | null>(null);
  const [showAllComments, setShowAllComments] = useState(false);
  const [preview, setPreview] = useState<{
    fileName: string;
    sourceUrl?: string;
    blob?: Blob;
    onDownload: () => void;
  } | null>(null);

  const canManageAnnouncement = Boolean(
    isCourseTeacher
    && item.materialId == null
    && session?.email.trim().toLowerCase() === item.authorEmail?.trim().toLowerCase()
  );

  const isOwnComment = (comment: BackendComment) => Boolean(
    session && (
      session.email.trim().toLowerCase() === comment.author_email?.trim().toLowerCase()
      || session.id.replace(/^usr_/, '') === String(comment.user_id)
    )
  );

  const handleUpdateAnnouncement = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setAnnouncementBusy(true);
    setAnnouncementActionError(null);
    try {
      const updated = await api.updateAnnouncement(announcementId, {
        title: editTitle.trim() || null,
        content: editContent.trim(),
      });
      const newAttachments = editFiles.length > 0
        ? await api.uploadAnnouncementAttachments(announcementId, editFiles)
        : [];
      onAnnouncementUpdated({
        announcement_id: announcementId,
        title: updated.title,
        content: updated.content,
        attachments: [...(updated.attachments ?? item.attachments ?? []), ...newAttachments],
      });
      setEditFiles([]);
      setIsEditingAnnouncement(false);
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to update announcement');
    } finally {
      setAnnouncementBusy(false);
    }
  };

  const handleDeleteAnnouncement = async () => {
    setAnnouncementBusy(true);
    setAnnouncementActionError(null);
    try {
      await api.deleteAnnouncement(announcementId);
      onAnnouncementDeleted(announcementId);
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to delete announcement');
      setAnnouncementBusy(false);
    }
  };

  const handleComment = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = commentDraft.trim();
    if (!text || !canComment) return;
    setSubmittingComment(true);
    setCommentFeedback(null);
    try {
      const comment = await api.createComment(announcementId, text);
      onCommentAdded(announcementId, comment);
      setCommentDraft('');
      setShowAllComments(true);
    } catch (error) {
      setCommentFeedback(error instanceof Error ? error.message : 'Unable to post comment');
    } finally {
      setSubmittingComment(false);
    }
  };

  const handleUpdateComment = async (event: React.FormEvent<HTMLFormElement>, commentId: number) => {
    event.preventDefault();
    const text = editingCommentText.trim();
    if (!text) return;
    setCommentActionError((current) => ({ ...current, [commentId]: '' }));
    try {
      const updatedComment = await api.updateComment(announcementId, commentId, text);
      onCommentUpdated(announcementId, updatedComment);
      setEditingCommentId(null);
      setEditingCommentText('');
    } catch (error) {
      setCommentActionError((current) => ({
        ...current,
        [commentId]: error instanceof Error ? error.message : 'Unable to edit comment',
      }));
    }
  };

  const handleDeleteComment = async (commentId: number) => {
    setDeletingCommentId(commentId);
    setCommentActionError((current) => ({ ...current, [commentId]: '' }));
    try {
      await api.deleteComment(announcementId, commentId);
      onCommentDeleted(announcementId, commentId);
      if (editingCommentId === commentId) {
        setEditingCommentId(null);
        setEditingCommentText('');
      }
    } catch (error) {
      setCommentActionError((current) => ({
        ...current,
        [commentId]: error instanceof Error ? error.message : 'Unable to delete comment',
      }));
    } finally {
      setDeletingCommentId(null);
    }
  };

  const openMaterialFile = async (fileId: number, fileName: string, download = false) => {
    if (item.materialId == null) return;
    setAnnouncementActionError(null);
    setAnnouncementBusy(true);
    try {
      const { url } = await api.getMaterialFileUrl(item.materialId, fileId, download);
      if (download) {
        downloadFileUrl(url);
      } else {
        setPreview({
          fileName,
          sourceUrl: url,
          onDownload: () => {
            void openMaterialFile(fileId, fileName, true);
          },
        });
      }
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to open the file');
    } finally {
      setAnnouncementBusy(false);
    }
  };

  const openAnnouncementFile = async (
    file: BackendAnnouncementAttachment,
    download = false,
  ) => {
    setAnnouncementActionError(null);
    setAnnouncementBusy(true);
    try {
      const { url } = await api.getAnnouncementAttachmentUrl(announcementId, file.file_id, download);
      if (download) {
        downloadFileUrl(url);
      } else {
        setPreview({
          fileName: file.file_name,
          sourceUrl: url,
          onDownload: () => {
            void openAnnouncementFile(file, true);
          },
        });
      }
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to open the attachment');
    } finally {
      setAnnouncementBusy(false);
    }
  };

  const removeAnnouncementFile = async (file: BackendAnnouncementAttachment) => {
    setAnnouncementBusy(true);
    setAnnouncementActionError(null);
    try {
      await api.deleteAnnouncementAttachment(announcementId, file.file_id);
      onAnnouncementUpdated({
        announcement_id: announcementId,
        title: item.title,
        content: item.content,
        attachments: (item.attachments ?? []).filter((entry) => entry.file_id !== file.file_id),
      });
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to remove the attachment');
    } finally {
      setAnnouncementBusy(false);
    }
  };

  const hiddenCommentCount = !showAllComments && comments.length > INITIAL_VISIBLE_COMMENTS
    ? comments.length - INITIAL_VISIBLE_COMMENTS
    : 0;
  const visibleComments = hiddenCommentCount > 0
    ? comments.slice(-INITIAL_VISIBLE_COMMENTS)
    : comments;

  return (
    <>
      <article className="panel announcement-preview">
        <button
          type="button"
          className="announcement-preview-main"
          aria-haspopup="dialog"
          aria-label={`Open ${item.materialId != null ? 'material' : 'announcement'}${item.title?.trim() ? `: ${item.title.trim()}` : ''}`}
          onClick={() => setIsDetailOpen(true)}
        >
          <span className={`announcement-preview-mark ${item.materialId != null ? 'is-material' : ''}`} aria-hidden="true">
            <FileText size={19} />
          </span>
          <span className="announcement-preview-copy">
            <span className="announcement-preview-byline">
              {item.authorName}
              {item.authorRole === 'Class Representative (CR)' && item.authorName !== 'Class Representative' ? ' (CR)' : ''}
              {' · '}
              {item.createdAt}
            </span>
            <strong>
              {item.materialId != null
                ? 'Posted a new material'
                : item.authorRole === 'Class Representative (CR)'
                  ? 'CR notice'
                  : 'Posted an announcement'}{item.title?.trim() ? `: ${item.title.trim()}` : ''}
            </strong>
            <span className="announcement-preview-excerpt">{item.content}</span>
          </span>
          <ChevronRight className="announcement-preview-arrow" size={18} aria-hidden="true" />
        </button>
        {(comments.length > 0 || canComment) && (
          <button type="button" className="announcement-preview-comments" onClick={() => setIsDetailOpen(true)}>
            {comments.length > 0 ? `${comments.length} class ${comments.length === 1 ? 'comment' : 'comments'}` : 'Add class comment'}
          </button>
        )}
      </article>

      {isDetailOpen && (
        <div className="modal-overlay" onClick={() => setIsDetailOpen(false)}>
          <section
            className="modal announcement-detail-modal"
            role="dialog"
            aria-modal="true"
            aria-label={`Details for ${item.title?.trim() || 'announcement'}`}
            onClick={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setIsDetailOpen(false);
            }}
          >
            <button type="button" className="btn btn-ghost btn-sm btn-icon modal-close" aria-label="Close details" onClick={() => setIsDetailOpen(false)}>
              <X size={18} aria-hidden="true" />
            </button>
            <article className="panel panel-compact perf-card">
      <div className="post-head">
        <div className="post-author">
          <span className="avatar" style={{ backgroundColor: getPersonTint(item.authorName) }} aria-hidden="true">
            {getInitials(item.authorName)}
          </span>
          <div style={{ minWidth: 0 }}>
            <span className="row-title">{item.authorName}</span>
            <span className="row-meta" style={{ marginTop: 0 }}>{item.authorRole} · {item.createdAt}</span>
          </div>
        </div>
        {canManageAnnouncement && (
          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => {
                setAnnouncementActionError(null);
                setEditTitle(item.title ?? '');
                setEditContent(item.content);
                setEditFiles([]);
                setIsEditingAnnouncement(true);
              }}
              aria-label={`Edit announcement${item.title?.trim() ? `: ${item.title.trim()}` : ''}`}
              disabled={announcementBusy}
            >
              <Pencil size={13} aria-hidden="true" />
              <span>Edit</span>
            </button>
            <HoldButton
              className="btn btn-ghost btn-sm"
              action="delete this announcement"
              consequence="All its comments are deleted too."
              onConfirm={() => void handleDeleteAnnouncement()}
              aria-label={`Delete announcement${item.title?.trim() ? `: ${item.title.trim()}` : ''}`}
              disabled={announcementBusy}
            >
              <Trash2 size={13} aria-hidden="true" />
              <span>Delete</span>
            </HoldButton>
          </div>
        )}
      </div>

      {isEditingAnnouncement ? (
        <form onSubmit={(event) => void handleUpdateAnnouncement(event)} style={{ marginTop: '14px' }}>
          <label className="field">
            <span className="field-label">Announcement title</span>
            <input
              className="input"
              value={editTitle}
              onChange={(event) => setEditTitle(event.target.value)}
            />
          </label>
          <label className="field" style={{ marginTop: '10px' }}>
            <span className="field-label">Announcement message</span>
            <textarea
              className="textarea"
              value={editContent}
              onChange={(event) => setEditContent(event.target.value)}
              rows={4}
              required
            />
          </label>
          <AttachmentPicker
            files={editFiles}
            onChange={setEditFiles}
            existing={item.attachments ?? []}
            onPreview={(file) => setPreview({
              fileName: file.name,
              blob: file,
              onDownload: () => {
                saveDownload(file, file.name);
              },
            })}
            onPreviewExisting={(file) => {
              void openAnnouncementFile(file);
            }}
            onRemoveExisting={(file) => {
              void removeAnnouncementFile(file);
            }}
            disabled={announcementBusy}
            label="Announcement attachments"
          />
          <div className="modal-actions">
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setIsEditingAnnouncement(false)}
              disabled={announcementBusy}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={announcementBusy || !editContent.trim()}
            >
              {announcementBusy ? 'Saving…' : 'Save announcement'}
            </button>
          </div>
        </form>
      ) : (
        <>
          {item.title?.trim() && (
            <h3 className="post-title" id={`announcement-detail-${item.id}`}>{item.title.trim()}</h3>
          )}
          <p className="post-body">{item.content}</p>
          {item.materialId != null && item.materialFiles && item.materialFiles.length > 0 && (
            <ul className="file-rows material-announcement-files">
              {item.materialFiles.map((file) => (
                <li className="file-link-actions" key={file.file_id}>
                  <button
                    type="button"
                    className="file-row file-link"
                    disabled={announcementBusy}
                    onClick={() => void openMaterialFile(file.file_id, file.file_name)}
                    aria-label={`Preview ${file.file_name}, ${formatBytes(file.file_size)}`}
                  >
                    <FileText size={16} aria-hidden="true" className="file-row-icon" />
                    <span className="file-row-name truncate">{file.file_name}</span>
                    <span className="file-row-meta num">{formatBytes(file.file_size)}</span>
                    <Eye size={16} aria-hidden="true" className="file-row-icon" />
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm btn-icon"
                    disabled={announcementBusy}
                    aria-label={`Download ${file.file_name}`}
                    onClick={() => void openMaterialFile(file.file_id, file.file_name, true)}
                  >
                    <Download size={16} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {item.attachments && item.attachments.length > 0 && (
            <ul className="file-rows" aria-label="Announcement attachments">
              {item.attachments.map((file) => (
                <li className="file-link-actions" key={file.file_id}>
                  <button
                    type="button"
                    className="file-row file-link"
                    disabled={announcementBusy}
                    onClick={() => void openAnnouncementFile(file)}
                    aria-label={`Preview ${file.file_name}, ${formatBytes(file.file_size)}`}
                  >
                    <FileText size={16} aria-hidden="true" className="file-row-icon" />
                    <span className="file-row-name truncate">{file.file_name}</span>
                    <span className="file-row-meta num">{formatBytes(file.file_size)}</span>
                    <Eye size={16} aria-hidden="true" className="file-row-icon" />
                  </button>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm btn-icon"
                    disabled={announcementBusy}
                    aria-label={`Download ${file.file_name}`}
                    onClick={() => void openAnnouncementFile(file, true)}
                  >
                    <Download size={16} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {announcementActionError && (
        <p className="notice notice-negative" role="alert" style={{ marginTop: '8px' }}>
          {announcementActionError}
        </p>
      )}

      {item.streamedToDiscord && (
        <div className="post-foot">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', whiteSpace: 'nowrap' }}>
            <ExternalLink size={12} aria-hidden="true" />
            Also posted to Discord
          </span>
        </div>
      )}

      {preview && <FilePreview {...preview} onClose={() => setPreview(null)} />}

      <section aria-label={`Comments on ${item.title?.trim() || 'announcement'}`} className="post-comments">
        {comments.length > 0 && (
          <>
            <div className="post-comments-head">
              <h4 className="post-comments-title num">
                {comments.length} {comments.length === 1 ? 'class comment' : 'class comments'}
              </h4>
              {hiddenCommentCount > 0 && (
                <button
                  type="button"
                  className="link-button"
                  onClick={() => setShowAllComments(true)}
                >
                  Show {hiddenCommentCount} earlier
                </button>
              )}
              {showAllComments && comments.length > INITIAL_VISIBLE_COMMENTS && (
                <button
                  type="button"
                  className="link-button"
                  onClick={() => setShowAllComments(false)}
                >
                  Show fewer
                </button>
              )}
            </div>

            {visibleComments.map((comment) => (
              <div key={comment.comment_id} className="post-author" style={{ alignItems: 'flex-start', marginBottom: '10px' }}>
                <span className="avatar avatar-sm" style={{ backgroundColor: getPersonTint(comment.author_name) }} aria-hidden="true">
                  {getInitials(comment.author_name)}
                </span>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', flexWrap: 'wrap' }}>
                    <span className="row-title">{comment.author_name}</span>
                    <span className="row-meta" style={{ marginTop: 0 }}>
                      {comment.author_role} · {comment.created_at ? new Date(comment.created_at).toLocaleString() : 'Just now'}
                    </span>
                  </div>
                  {editingCommentId === comment.comment_id ? (
                    <form
                      onSubmit={(event) => void handleUpdateComment(event, comment.comment_id)}
                      style={{ marginTop: '6px' }}
                    >
                      <label className="field">
                        <span className="field-label">Edit comment</span>
                        <textarea
                          className="textarea"
                          value={editingCommentText}
                          onChange={(event) => setEditingCommentText(event.target.value)}
                          rows={2}
                          maxLength={5000}
                          aria-label={`Edit comment by ${comment.author_name}`}
                          required
                        />
                      </label>
                      <div className="modal-actions">
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => {
                            setEditingCommentId(null);
                            setEditingCommentText('');
                          }}
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          className="btn btn-primary btn-sm"
                          disabled={!editingCommentText.trim()}
                        >
                          Save edit
                        </button>
                      </div>
                    </form>
                  ) : (
                    <p className="post-body" style={{ marginTop: '2px', whiteSpace: 'pre-wrap' }}>{comment.comment_text}</p>
                  )}
                  {commentActionError[comment.comment_id] && (
                    <p className="notice notice-negative" role="alert" style={{ marginTop: '6px' }}>
                      {commentActionError[comment.comment_id]}
                    </p>
                  )}
                  {editingCommentId !== comment.comment_id && (
                    <div style={{ display: 'flex', gap: '6px', marginTop: '4px' }}>
                      {isOwnComment(comment) && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => {
                            setEditingCommentId(comment.comment_id);
                            setEditingCommentText(comment.comment_text);
                            setCommentActionError((current) => ({ ...current, [comment.comment_id]: '' }));
                          }}
                          aria-label="Edit your comment"
                        >
                          <Pencil size={13} aria-hidden="true" />
                          <span>Edit</span>
                        </button>
                      )}
                      {(isOwnComment(comment) || isCourseTeacher) && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => setPendingDeleteCommentId(comment.comment_id)}
                          disabled={deletingCommentId === comment.comment_id}
                          aria-label={isCourseTeacher && !isOwnComment(comment)
                            ? `Delete ${comment.author_name}'s comment`
                            : 'Delete your comment'}
                        >
                          <Trash2 size={13} aria-hidden="true" />
                          <span>Delete</span>
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </>
        )}
        {canComment && (
          <form onSubmit={(event) => void handleComment(event)} className="post-comment-form">
            <input
              className="input post-comment-input"
              type="text"
              name={`comment-${item.id}`}
              autoComplete="off"
              value={commentDraft}
              onChange={(event) => setCommentDraft(event.target.value)}
              maxLength={5000}
              placeholder="Add class comment…"
              aria-label={`Add a comment to ${item.title?.trim() || 'announcement'}`}
              required
            />
            <button
              type="submit"
              className="btn btn-primary btn-sm btn-icon"
              aria-label="Post comment"
              disabled={!commentDraft.trim() || submittingComment}
            >
              <Send size={14} aria-hidden="true" />
            </button>
          </form>
        )}
        {commentFeedback && (
          <p className="notice notice-negative" role="alert" style={{ marginTop: '8px' }}>
            {commentFeedback}
          </p>
        )}
      </section>
            </article>
          </section>
        </div>
      )}
      {pendingDeleteCommentId !== null && (
        <div
          className="modal-overlay"
          onClick={() => setPendingDeleteCommentId(null)}
        >
          <section
            className="modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-comment-title"
            aria-describedby="delete-comment-description"
            onClick={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setPendingDeleteCommentId(null);
            }}
            style={{ maxWidth: '440px' }}
          >
            <h2 id="delete-comment-title" className="modal-title">
              Delete comment?
            </h2>
            <p id="delete-comment-description" className="modal-desc">
              Are you sure you want to delete this comment? This action cannot be undone.
            </p>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setPendingDeleteCommentId(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-destructive"
                onClick={() => {
                  const commentId = pendingDeleteCommentId;
                  setPendingDeleteCommentId(null);
                  void handleDeleteComment(commentId);
                }}
              >
                Delete
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
});
