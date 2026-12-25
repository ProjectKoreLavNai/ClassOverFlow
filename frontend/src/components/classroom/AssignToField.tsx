import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Search } from 'lucide-react';
import api, { type BackendCourseMember } from '../../services/api';
import { GlideGroup } from '../ui/GlideGroup';

interface Props {
  courseId: number;
  label?: string;
  /** null means everyone in the course. */
  value: number[] | null;
  onChange: (studentIds: number[] | null) => void;
  disabled?: boolean;
}

export const AssignToField: React.FC<Props> = ({ courseId, label = 'Assign to', value, onChange, disabled }) => {
  const labelId = useId();
  const [members, setMembers] = useState<BackendCourseMember[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  // Looking at "Everyone" and coming back keeps the students already picked.
  const lastSelected = useRef<number[]>(value ?? []);
  const isSelecting = value !== null;

  const loadMembers = useCallback(async () => {
    setError(null);
    try {
      setMembers(await api.listCourseMembers(courseId, true));
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : 'Unable to load students.');
    }
  }, [courseId]);

  useEffect(() => {
    if (isSelecting) void loadMembers();
  }, [isSelecting, loadMembers]);

  const query = search.trim().toLowerCase();
  const shown = (members ?? []).filter((member) => (
    `${member.full_name} ${member.username} ${member.email}`.toLowerCase().includes(query)
  ));
  const selected = new Set(value ?? []);
  const allShownSelected = shown.length > 0 && shown.every((member) => selected.has(member.student_id));

  const setChecked = (studentIds: number[], checked: boolean) => {
    const next = new Set(selected);
    studentIds.forEach((studentId) => (checked ? next.add(studentId) : next.delete(studentId)));
    lastSelected.current = [...next];
    onChange(lastSelected.current);
  };

  return (
    <div
      className="field"
      role="group"
      aria-labelledby={labelId}
      onKeyDown={(event) => {
        // Enter in the search box must not submit (and publish) the surrounding form.
        if (event.key === 'Enter' && event.target instanceof HTMLInputElement) event.preventDefault();
      }}
    >
      <span className="field-label" id={labelId}>{label}</span>
      <GlideGroup className="segmented" style={{ alignSelf: 'flex-start' }}>
        <button type="button" aria-pressed={!isSelecting} disabled={disabled} onClick={() => onChange(null)}>
          Everyone
        </button>
        <button
          type="button"
          aria-pressed={isSelecting}
          disabled={disabled}
          onClick={() => { if (!isSelecting) onChange(lastSelected.current); }}
        >
          Selected students
        </button>
      </GlideGroup>

      {isSelecting && (error ? (
        <span className="field-error" role="alert">
          {error}{' '}
          <button type="button" className="link-button" onClick={() => void loadMembers()}>Retry</button>
        </span>
      ) : members === null ? (
        <span className="field-hint" role="status">Loading students…</span>
      ) : members.length === 0 ? (
        <span className="field-hint">No students have joined this course yet.</span>
      ) : (
        <>
          <label className="search-field">
            <Search size={15} aria-hidden="true" className="search-icon" />
            <input
              className="input"
              type="search"
              autoComplete="off"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search students…"
              aria-label="Search students"
            />
          </label>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px' }}>
            <span className="field-hint num" aria-live="polite">{selected.size} of {members.length} selected</span>
            {shown.length > 0 && (
              <button
                type="button"
                className="link-button"
                style={{ fontSize: '0.82rem' }}
                disabled={disabled}
                onClick={() => setChecked(shown.map((member) => member.student_id), !allShownSelected)}
              >
                {allShownSelected ? 'Clear' : 'Select'} {query ? 'these' : 'all'}
              </button>
            )}
          </div>
          <ul className="rows rows-compact" style={{ maxHeight: '220px', overflowY: 'auto' }}>
            {shown.map((member) => (
              <li className="row" key={member.student_id}>
                <label className="check" style={{ width: '100%', minWidth: 0 }}>
                  <input
                    type="checkbox"
                    checked={selected.has(member.student_id)}
                    disabled={disabled}
                    onChange={(event) => setChecked([member.student_id], event.target.checked)}
                  />
                  <span style={{ minWidth: 0 }}>
                    <span className="row-title truncate">{member.full_name}</span>
                    <span className="row-meta truncate">{member.username}</span>
                  </span>
                </label>
              </li>
            ))}
            {shown.length === 0 && <li className="field-hint">No students match your search.</li>}
          </ul>
        </>
      ))}
    </div>
  );
};
