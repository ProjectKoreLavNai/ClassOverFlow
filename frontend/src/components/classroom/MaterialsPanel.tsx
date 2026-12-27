import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Download, Eye, FileText, Link2, Pencil, Plus, Trash2, X } from 'lucide-react';
import api, {
  type BackendMaterial,
  type BackendMaterialFile,
  type BackendMaterialType,
  type BackendTopic,
} from '../../services/api';
import {
  ATTACHMENT_ACCEPT,
  ATTACHMENT_TYPES_LABEL,
  MAX_ATTACHMENT_FILE_MB,
  MAX_ATTACHMENT_FILES,
  MAX_ATTACHMENT_TOTAL_MB,
  formatBytes,
  stageFiles,
} from '../../utils/assignmentFormat';
import { FilePreview } from './FilePreview';
import { downloadFileUrl } from '../../utils/fileDownload';
import { HoldButton } from '../ui/HoldButton';
import { ProgressButton } from '../ui/ProgressButton';

function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? url : null;
  } catch {
    return null;
  }
}

interface Props {
  courseId?: number;
  topics: BackendTopic[];
  canManage: boolean;
  readOnly?: boolean;
  onMaterialsChanged?: () => void;
}

interface MaterialForm {
  title: string;
  description: string;
  topic_id: number | null;
  material_type: BackendMaterialType;
  external_url: string;
}

const EMPTY_FORM: MaterialForm = {
  title: '',
  description: '',
  topic_id: null,
  material_type: 'RESOURCES',
  external_url: '',
};

const MATERIAL_TYPES: Array<{ value: BackendMaterialType; label: string }> = [
  { value: 'LECTURE_SLIDES', label: 'Lecture Slides' },
  { value: 'BOOKS', label: 'Books' },
  { value: 'COURSE_OUTLINE', label: 'Course Outline' },
  { value: 'RESOURCES', label: 'Resources' },
];

const errorText = (error: unknown, fallback: string) =>
  error instanceof Error ? error.message : fallback;

const publicationTime = (material: BackendMaterial) => {
  const timestamp = Date.parse(material.created_at ?? '');
  return Number.isFinite(timestamp) ? timestamp : 0;
};

export const MaterialsPanel: React.FC<Props> = ({
  courseId,
  topics,
  canManage,
  readOnly = false,
  onMaterialsChanged,
}) => {
  const [materials, setMaterials] = useState<BackendMaterial[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [savingAs, setSavingAs] = useState<'DRAFT' | 'PUBLISHED' | null>(null);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [composerOpen, setComposerOpen] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState<MaterialForm>(EMPTY_FORM);
  const [stagedFiles, setStagedFiles] = useState<File[]>([]);
  const [fileError, setFileError] = useState<string | null>(null);
  const [selectedMaterialId, setSelectedMaterialId] = useState<number | null>(null);
  const [preview, setPreview] = useState<{
    fileName: string;
    sourceUrl: string;
    onDownload: () => void;
  } | null>(null);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});

  const refresh = useCallback(async (bypassCache = false) => {
    if (!courseId) return;
    setLoading(true);
    try {
      setMaterials(await api.listCourseMaterials(courseId, bypassCache));
      setError(null);
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to load classwork materials'));
    } finally {
      setLoading(false);
    }
  }, [courseId]);

  useEffect(() => {
    setMaterials([]);
    setError(null);
    setLoading(Boolean(courseId));
    const timer = window.setTimeout(() => void refresh(), 0);
    return () => window.clearTimeout(timer);
  }, [courseId, refresh]);

  const orderedTopics = useMemo(
    () => [...topics].sort((a, b) => a.sequence_no - b.sequence_no),
    [topics]
  );

  const materialGroups = useMemo(() => {
    const sortByPublicationTime = (left: BackendMaterial, right: BackendMaterial) => (
      publicationTime(right) - publicationTime(left)
      || right.material_id - left.material_id
    );
    const groups = orderedTopics.map((topic) => ({
      id: String(topic.topic_id),
      label: topic.topic_name,
      items: materials
        .filter((material) => material.topic_id === topic.topic_id)
        .sort(sortByPublicationTime),
    }));
    const knownTopicIds = new Set(orderedTopics.map((topic) => topic.topic_id));
    const additionalTopicIds = [...new Set(materials
      .map((material) => material.topic_id)
      .filter((topicId): topicId is number => topicId !== null && !knownTopicIds.has(topicId)))];
    additionalTopicIds.forEach((topicId) => {
      const items = materials
        .filter((material) => material.topic_id === topicId)
        .sort(sortByPublicationTime);
      groups.push({
        id: String(topicId),
        label: items[0]?.topic_name || 'Other topic',
        items,
      });
    });
    const ungrouped = materials
      .filter((material) => material.topic_id === null)
      .sort(sortByPublicationTime);
    if (ungrouped.length) groups.unshift({ id: 'no-topic', label: 'No topic', items: ungrouped });
    return groups
      .filter((group) => group.items.length > 0)
      .sort((left, right) => publicationTime(right.items[0]) - publicationTime(left.items[0]));
  }, [materials, orderedTopics]);
  const selectedMaterial = materials.find((material) => material.material_id === selectedMaterialId) ?? null;

  const resetComposer = () => {
    setComposerOpen(false);
    setEditingId(null);
    setForm(EMPTY_FORM);
    setStagedFiles([]);
    setFileError(null);
  };

  const beginEdit = (material: BackendMaterial) => {
    setEditingId(material.material_id);
    setComposerOpen(true);
    setForm({
      title: material.title,
      description: material.description ?? '',
      topic_id: material.topic_id,
      material_type: material.material_type,
      external_url: material.external_url ?? '',
    });
    setStagedFiles([]);
    setFileError(null);
    setNotice(null);
  };

  const payload = () => ({
    title: form.title.trim(),
    description: form.description.trim() || null,
    topic_id: form.topic_id,
    material_type: form.material_type,
    external_url: form.material_type === 'RESOURCES' && form.external_url.trim()
      ? form.external_url.trim()
      : null,
  });

  const save = async (publish: boolean) => {
    if (!courseId || !form.title.trim()) return;
    setSavingAs(publish ? 'PUBLISHED' : 'DRAFT');
    setBusyId(editingId ?? 0);
    setError(null);
    setNotice(null);
    try {
      let materialId = editingId;
      if (materialId === null) {
        const created = await api.createMaterial(courseId, payload());
        materialId = created.material_id;
      } else {
        await api.updateMaterial(materialId, payload());
      }
      if (stagedFiles.length > 0) {
        await api.uploadMaterialFiles(materialId, stagedFiles, setUploadProgress);
        setUploadProgress(null);
      }
      if (publish) {
        await api.publishMaterial(materialId);
      }
      await refresh(true);
      onMaterialsChanged?.();
      resetComposer();
      setNotice(publish ? 'Material published to Classwork and Stream.' : 'Material saved as a draft.');
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to save the material'));
    } finally {
      setSavingAs(null);
      setUploadProgress(null);
      setBusyId(null);
    }
  };

  const publish = async (materialId: number) => {
    setBusyId(materialId);
    setError(null);
    try {
      await api.publishMaterial(materialId);
      await refresh(true);
      onMaterialsChanged?.();
      setNotice('Material published to Classwork and Stream.');
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to publish the material'));
    } finally {
      setBusyId(null);
    }
  };

  const discard = async (material: BackendMaterial) => {
    setBusyId(material.material_id);
    setError(null);
    try {
      await api.discardMaterial(material.material_id);
      await refresh(true);
      onMaterialsChanged?.();
      setNotice('Draft discarded.');
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to discard the draft'));
    } finally {
      setBusyId(null);
    }
  };

  const removeFile = async (material: BackendMaterial, file: BackendMaterialFile) => {
    setBusyId(material.material_id);
    setError(null);
    try {
      await api.deleteMaterialFile(material.material_id, file.file_id);
      await refresh(true);
      onMaterialsChanged?.();
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to delete the file'));
    } finally {
      setBusyId(null);
    }
  };

  const openFile = async (
    material: BackendMaterial,
    file: BackendMaterialFile,
    download = false,
  ) => {
    setBusyId(material.material_id);
    setError(null);
    try {
      const { url } = await api.getMaterialFileUrl(
        material.material_id,
        file.file_id,
        download,
      );
      if (download) {
        downloadFileUrl(url);
      } else {
        setPreview({
          fileName: file.file_name,
          sourceUrl: url,
          onDownload: () => {
            void openFile(material, file, true);
          },
        });
      }
    } catch (requestError) {
      setError(errorText(requestError, 'Unable to open the file'));
    } finally {
      setBusyId(null);
    }
  };

  if (!courseId) return null;

  return (
    <section className="materials-panel" aria-labelledby="materials-title">
      <div className="page-head page-head-compact classwork-head">
        <div>
          <h2 id="materials-title" className="section-title-compact">Materials</h2>
          <p className="page-sub">
            {loading ? 'Loading materials…' : `${materials.length} ${materials.length === 1 ? 'item' : 'items'}`}
          </p>
        </div>
        {canManage && !readOnly && !composerOpen && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setForm(EMPTY_FORM);
              setComposerOpen(true);
              setNotice(null);
              setError(null);
            }}
          >
            <Plus size={15} aria-hidden="true" />
            Add material
          </button>
        )}
      </div>

      {error && <p className="notice notice-negative" role="alert">{error}</p>}
      {notice && <p className="inline-note is-positive" role="status">{notice}</p>}

      {composerOpen && canManage && !readOnly && (
        <form className="panel composer-form" onSubmit={(event) => {
          event.preventDefault();
          void save(false);
        }}>
          <div className="composer-head">
            <h3 className="composer-title">{editingId === null ? 'New material' : 'Edit material'}</h3>
            <button type="button" className="btn btn-ghost btn-sm btn-icon" onClick={resetComposer}>
              <X size={16} aria-hidden="true" />
            </button>
          </div>
          <div className="composer-grid">
            <div className="composer-main">
              <label className="field">
                <span className="field-label">Title</span>
                <input
                  className="input"
                  value={form.title}
                  maxLength={200}
                  onChange={(event) => setForm({ ...form, title: event.target.value })}
                  required
                />
              </label>
              <label className="field">
                <span className="field-label">Description <span className="field-optional">(optional)</span></span>
                <textarea
                  className="textarea"
                  rows={5}
                  maxLength={20000}
                  value={form.description}
                  onChange={(event) => setForm({ ...form, description: event.target.value })}
                />
              </label>
              {form.material_type === 'RESOURCES' && (
                <label className="field">
                  <span className="field-label">External URL <span className="field-optional">(optional)</span></span>
                  <input
                    className="input"
                    type="url"
                    value={form.external_url}
                    maxLength={2048}
                    placeholder="https://..."
                    onChange={(event) => setForm({ ...form, external_url: event.target.value })}
                  />
                </label>
              )}
            </div>
            <div className="composer-side">
              <label className="field">
                <span className="field-label">Material type</span>
                <select
                  className="input"
                  value={form.material_type}
                  onChange={(event) => setForm({
                    ...form,
                    material_type: event.target.value as BackendMaterialType,
                    external_url: event.target.value === 'RESOURCES' ? form.external_url : '',
                  })}
                >
                  {MATERIAL_TYPES.map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field-label">Topic <span className="field-optional">(optional)</span></span>
                <select
                  className="input"
                  value={form.topic_id ?? ''}
                  onChange={(event) => setForm({
                    ...form,
                    topic_id: event.target.value ? Number(event.target.value) : null,
                  })}
                >
                  <option value="">No topic</option>
                  {orderedTopics.map((topic) => (
                    <option key={topic.topic_id} value={topic.topic_id}>
                      {topic.sequence_no}. {topic.topic_name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="attach">
                  <div className="attach-head">
                    <span className="field-label">Files</span>
                    <span className="attach-usage num">
                      {stagedFiles.length} of {MAX_ATTACHMENT_FILES}
                    </span>
                  </div>
                  {stagedFiles.length > 0 && (
                    <ul className="file-rows">
                      {stagedFiles.map((file) => (
                        <li className="file-row" key={`${file.name}-${file.size}-${file.lastModified}`}>
                          <FileText size={16} aria-hidden="true" />
                          <span className="file-row-name truncate">{file.name}</span>
                          <span className="file-row-meta num">{formatBytes(file.size)}</span>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm btn-icon"
                            aria-label={`Remove ${file.name}`}
                            onClick={() => setStagedFiles((current) => current.filter((item) => item !== file))}
                          >
                            <X size={15} aria-hidden="true" />
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  <label className="attach-drop">
                    <FileText size={16} aria-hidden="true" />
                    <span className="attach-drop-action">Attach files</span>
                    <input
                      className="visually-hidden"
                      type="file"
                      multiple
                      accept={ATTACHMENT_ACCEPT}
                      disabled={stagedFiles.length >= MAX_ATTACHMENT_FILES}
                      onChange={(event) => {
                        const result = stageFiles(stagedFiles, Array.from(event.target.files ?? []));
                        setStagedFiles(result.files);
                        setFileError(result.error);
                        event.target.value = '';
                      }}
                    />
                  </label>
                  <span className="field-hint">
                    {ATTACHMENT_TYPES_LABEL}, up to {MAX_ATTACHMENT_FILE_MB} MB per file, {MAX_ATTACHMENT_FILES} files and {MAX_ATTACHMENT_TOTAL_MB} MB total.
                  </span>
                  {fileError && <span className="field-error" role="alert">{fileError}</span>}
              </div>
            </div>
          </div>
          <div className="modal-actions">
            <button type="button" className="btn btn-ghost" onClick={resetComposer}>Cancel</button>
            <ProgressButton
              type="submit"
              className="btn btn-secondary"
              busy={savingAs === 'DRAFT'}
              busyLabel={uploadProgress === null ? 'Saving…' : 'Uploading…'}
              progress={uploadProgress}
              disabled={busyId !== null || !form.title.trim()}
            >
              Save draft
            </ProgressButton>
            <ProgressButton
              type="button"
              className="btn btn-primary"
              busy={savingAs === 'PUBLISHED'}
              busyLabel={uploadProgress === null ? 'Publishing…' : 'Uploading…'}
              progress={uploadProgress}
              disabled={busyId !== null || !form.title.trim()}
              onClick={() => void save(true)}
            >
              Publish
            </ProgressButton>
          </div>
        </form>
      )}

      {loading ? (
        <p className="block-empty">Loading materials…</p>
      ) : materials.length === 0 ? (
        <section className="panel classwork-empty" aria-label="Materials">
          <p>No materials have been added yet.</p>
        </section>
      ) : (
        <div className="material-groups">
          {materialGroups.map((group) => {
            const collapsed = collapsedGroups[group.id] ?? false;
            return (
              <section className="panel material-group" key={group.id} aria-labelledby={`material-group-${group.id}`}>
                <button
                  type="button"
                  className="material-group-head"
                  aria-expanded={!collapsed}
                  aria-controls={`material-group-${group.id}-items`}
                  onClick={() => setCollapsedGroups((current) => ({ ...current, [group.id]: !current[group.id] }))}
                >
                  <span id={`material-group-${group.id}`}>{group.label}</span>
                  <span className="material-group-count">{group.items.length}</span>
                  <ChevronDown size={18} aria-hidden="true" data-open={!collapsed || undefined} />
                </button>
                {!collapsed && (
                  <ul className="material-group-items" id={`material-group-${group.id}-items`}>
                    {group.items.map((material) => {
                      return (
                        <li
                          key={material.material_id}
                          id={`material-${material.material_id}`}
                          className="material-group-row"
                        >
                          <button
                            type="button"
                            className="material-preview"
                            aria-haspopup="dialog"
                            aria-label={`Open material: ${material.title}`}
                            onClick={() => setSelectedMaterialId(material.material_id)}
                          >
                            <span className="material-preview-mark" aria-hidden="true"><FileText size={18} /></span>
                            <span className="material-preview-copy">
                              <strong>{material.title}</strong>
                              <span className="row-meta">
                                {MATERIAL_TYPES.find((type) => type.value === material.material_type)?.label ?? 'Material'} ·{' '}
                                {material.status === 'DRAFT'
                                  ? 'Draft'
                                  : `Posted ${material.published_at ? new Date(material.published_at).toLocaleDateString() : ''}`}
                              </span>
                              {material.description && <span className="material-preview-excerpt">{material.description}</span>}
                              {(material.files.length > 0 || material.external_url) && (
                                <span className="material-preview-attachments">
                                  {material.files.length > 0 && `${material.files.length} ${material.files.length === 1 ? 'attachment' : 'attachments'}`}
                                  {material.files.length > 0 && material.external_url && ' · '}
                                  {material.external_url && 'Link included'}
                                </span>
                              )}
                            </span>
                            <ChevronRight className="material-preview-arrow" size={18} aria-hidden="true" />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      )}

      {selectedMaterial && (
        <div className="modal-overlay" onClick={() => setSelectedMaterialId(null)}>
          <section
            className="modal material-detail-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby={`material-detail-${selectedMaterial.material_id}`}
            onClick={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setSelectedMaterialId(null);
            }}
          >
            <button type="button" className="btn btn-ghost btn-sm btn-icon modal-close" aria-label="Close material details" onClick={() => setSelectedMaterialId(null)}>
              <X size={18} aria-hidden="true" />
            </button>
            <h2 className="modal-title" id={`material-detail-${selectedMaterial.material_id}`}>{selectedMaterial.title}</h2>
            <p className="modal-desc">
              {MATERIAL_TYPES.find((type) => type.value === selectedMaterial.material_type)?.label ?? 'Material'}
              {' · '}{selectedMaterial.status === 'DRAFT' ? 'Draft' : `Posted ${selectedMaterial.published_at ? new Date(selectedMaterial.published_at).toLocaleDateString() : ''}`}
            </p>
            {selectedMaterial.description && <p className="material-detail-description">{selectedMaterial.description}</p>}
            {selectedMaterial.material_type === 'RESOURCES' && (() => {
              const safeUrl = safeExternalUrl(selectedMaterial.external_url);
              if (!safeUrl) return null;
              return (
                <a className="file-row file-link material-link" href={safeUrl} target="_blank" rel="noopener noreferrer">
                  <Link2 size={14} aria-hidden="true" />
                  <span className="file-row-name truncate">{safeUrl}</span>
                </a>
              );
            })()}
            {selectedMaterial.files.length > 0 && (
              <section className="material-detail-files" aria-label="Attached files">
                <h3 className="block-title">Attachments</h3>
                <ul className="file-rows">
                  {selectedMaterial.files.map((file) => (
                    <li className="file-link-actions" key={file.file_id}>
                              <button
                                type="button"
                                className="file-row file-link"
                                disabled={busyId === selectedMaterial.material_id}
                                onClick={() => void openFile(selectedMaterial, file)}
                                aria-label={`Preview ${file.file_name}, ${formatBytes(file.file_size)}`}
                              >
                                <FileText size={16} aria-hidden="true" />
                                <span className="file-row-name truncate">{file.file_name}</span>
                                <span className="file-row-meta num">{formatBytes(file.file_size)}</span>
                                <Eye size={16} aria-hidden="true" className="file-row-icon" />
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm btn-icon"
                                aria-label={`Download ${file.file_name}`}
                                disabled={busyId === selectedMaterial.material_id}
                                onClick={() => void openFile(selectedMaterial, file, true)}
                              >
                                <Download size={16} aria-hidden="true" />
                              </button>
                              {canManage && !readOnly && (
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm btn-icon"
                                  aria-label={`Delete ${file.file_name}`}
                                  disabled={busyId === selectedMaterial.material_id}
                                  onClick={() => void removeFile(selectedMaterial, file)}
                                >
                                  <Trash2 size={15} aria-hidden="true" />
                                </button>
                              )}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <div className="modal-actions material-detail-actions">
              {canManage && !readOnly && (
                <>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busyId === selectedMaterial.material_id} onClick={() => {
                    beginEdit(selectedMaterial);
                    setSelectedMaterialId(null);
                  }}>
                    <Pencil size={14} aria-hidden="true" /> Edit
                  </button>
                  {selectedMaterial.status === 'DRAFT' && (
                    <>
                      <HoldButton
                        className="btn btn-ghost btn-sm"
                        action="discard this draft"
                        consequence="Its attached files are deleted too."
                        disabled={busyId === selectedMaterial.material_id}
                        onConfirm={() => void discard(selectedMaterial)}
                      >
                        <Trash2 size={14} aria-hidden="true" /> Discard draft
                      </HoldButton>
                      <button type="button" className="btn btn-primary btn-sm" disabled={busyId === selectedMaterial.material_id} onClick={() => void publish(selectedMaterial.material_id)}>
                        Publish
                      </button>
                    </>
                  )}
                </>
              )}
            </div>
          </section>
        </div>
      )}
      {preview && <FilePreview {...preview} onClose={() => setPreview(null)} />}
    </section>
  );
};
