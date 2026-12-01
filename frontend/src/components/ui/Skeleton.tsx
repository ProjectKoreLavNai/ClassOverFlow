import React from 'react';

export const PageSkeleton: React.FC<{ title?: string }> = ({ title }) => (
  <div className="page" aria-busy="true" aria-live="polite" aria-label={title ? `Loading ${title}` : 'Loading content'}>
    <div className="page-head">
      <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', flex: 1 }}>
        <div className="skeleton skeleton-title" style={{ width: '220px' }} />
        <div className="skeleton skeleton-text" style={{ width: '160px' }} />
      </div>
    </div>
    <div className="stack">
      <div className="panel" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div className="skeleton skeleton-text" style={{ width: '40%' }} />
        <div className="skeleton skeleton-text" style={{ width: '85%' }} />
        <div className="skeleton skeleton-text" style={{ width: '70%' }} />
      </div>
      <div className="panel" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div className="skeleton skeleton-text" style={{ width: '35%' }} />
        <div className="skeleton skeleton-text" style={{ width: '90%' }} />
        <div className="skeleton skeleton-text" style={{ width: '60%' }} />
      </div>
    </div>
  </div>
);

export const CourseGridSkeleton: React.FC<{ count?: number }> = ({ count = 4 }) => (
  <ul className="course-grid" style={{ listStyle: 'none' }} aria-busy="true" aria-label="Loading classrooms">
    {Array.from({ length: count }).map((_, index) => (
      <li key={index} className="course-card" style={{ cursor: 'default' }}>
        <div className="course-banner" style={{ backgroundColor: 'var(--raised)' }}>
          <div className="skeleton skeleton-text" style={{ width: '76px', height: '14px' }} />
          <div className="skeleton skeleton-title" style={{ width: '78%', height: '24px', marginTop: '10px' }} />
          <div className="skeleton skeleton-text" style={{ width: '55%', height: '14px', marginTop: '8px' }} />
        </div>
        <div className="course-body">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '16px' }}>
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '6px' }}>
              <div className="skeleton skeleton-text" style={{ width: '130px', height: '16px' }} />
              <div className="skeleton skeleton-text" style={{ width: '160px', height: '13px' }} />
            </div>
            <div className="skeleton" style={{ width: '68px', height: '68px', borderRadius: '50%' }} />
          </div>
          <div className="skeleton" style={{ width: '100%', height: '42px', borderRadius: 'var(--radius-card)' }} />
        </div>
        <div className="course-foot">
          <div className="skeleton skeleton-text" style={{ width: '80px', height: '14px' }} />
        </div>
      </li>
    ))}
  </ul>
);

export const ListRowsSkeleton: React.FC<{ rows?: number }> = ({ rows = 5 }) => (
  <div className="panel" aria-busy="true" aria-label="Loading items">
    <ul className="rows">
      {Array.from({ length: rows }).map((_, index) => (
        <li key={index} className="row">
          <div className="row-main" style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '8px' }}>
            <div className="skeleton skeleton-text" style={{ width: `${55 + (index % 3) * 12}%`, height: '16px' }} />
            <div className="skeleton skeleton-text" style={{ width: `${35 + (index % 2) * 15}%`, height: '12px' }} />
          </div>
          <div className="skeleton" style={{ width: '76px', height: '28px', borderRadius: 'var(--radius-control)' }} />
        </li>
      ))}
    </ul>
  </div>
);
