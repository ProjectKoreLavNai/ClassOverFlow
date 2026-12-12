import React, { useState } from 'react';
import { Check, Lock, Send } from 'lucide-react';
import api, { type BackendPoll } from '../../services/api';
import { formatDue } from '../../utils/assignmentFormat';

interface Props {
  poll: BackendPoll;
  canVote: boolean;
  showCourseTag?: boolean;
  isCreator?: boolean;
  onUpdated: (updated: BackendPoll) => void;
  onSendResultsToTeacher?: (poll: BackendPoll) => void;
}

export const PollCard: React.FC<Props> = ({
  poll,
  canVote,
  showCourseTag = false,
  isCreator = false,
  onUpdated,
  onSendResultsToTeacher,
}) => {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const hasVoted = poll.my_vote !== null && poll.my_vote !== undefined;
  const showVoteButtons = canVote && poll.is_open && !hasVoted;

  const maxVotes = Math.max(0, ...poll.options.map((opt) => opt.votes));

  const handleVote = async (optionIndex: number) => {
    if (busy || !showVoteButtons) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.votePoll(poll.poll_id, optionIndex);
      onUpdated(updated);
    } catch (voteError) {
      setError(voteError instanceof Error ? voteError.message : 'Unable to record your vote');
    } finally {
      setBusy(false);
    }
  };

  const handleClose = async () => {
    if (busy || !isCreator || !poll.is_open) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.closePoll(poll.poll_id);
      onUpdated(updated);
    } catch (closeError) {
      setError(closeError instanceof Error ? closeError.message : 'Unable to close poll');
    } finally {
      setBusy(false);
    }
  };

  const votedLabel = hasVoted
    ? poll.options.find((opt) => opt.index === poll.my_vote)?.label ?? null
    : null;

  return (
    <article className="poll-card" aria-labelledby={`poll-${poll.poll_id}-question`}>
      <div className="poll-card-head">
        <div className="poll-card-badges">
          {showCourseTag && <span className="pill">{poll.course_code}</span>}
          <span className={`pill ${poll.is_open ? 'pill-positive' : ''}`}>
            {poll.is_open ? 'Open' : 'Closed'}
          </span>
          {hasVoted && (
            <span className="pill pill-data">
              <Check size={11} aria-hidden="true" />
              Voted
            </span>
          )}
        </div>
        {poll.closes_at && (
          <span className="block-note num">
            {poll.is_open ? `Closes ${formatDue(poll.closes_at)}` : `Closed ${formatDue(poll.closes_at)}`}
          </span>
        )}
      </div>

      <h3 id={`poll-${poll.poll_id}-question`} className="poll-question">
        {poll.question}
      </h3>

      {error && (
        <p className="notice notice-negative" role="alert" style={{ margin: 0 }}>
          {error}
        </p>
      )}

      {showVoteButtons ? (
        <div className="poll-vote-list" role="group" aria-label={`Vote on ${poll.question}`}>
          {poll.options.map((option) => (
            <button
              key={option.index}
              type="button"
              className="poll-vote-btn"
              disabled={busy}
              onClick={() => void handleVote(option.index)}
            >
              <span>{option.label}</span>
              <span className="muted" style={{ fontSize: '0.75rem' }}>
                {busy ? 'Saving…' : 'Vote'}
              </span>
            </button>
          ))}
        </div>
      ) : (
        <div className="poll-result-list">
          {poll.options.map((option) => {
            const isMine = poll.my_vote === option.index;
            const isLeading = poll.total_votes > 0 && option.votes === maxVotes;
            return (
              <div key={option.index} className="poll-result-item">
                <div className="poll-result-line">
                  <span className="poll-result-label">
                    <span>{option.label}</span>
                    {isMine && (
                      <span className="pill pill-positive" style={{ height: '18px', fontSize: '0.68rem' }}>
                        Your vote
                      </span>
                    )}
                  </span>
                  <span className="poll-result-stats num">
                    {option.votes} ({option.percentage.toFixed(0)}%)
                  </span>
                </div>
                <div
                  className="poll-bar-track"
                  role="img"
                  aria-label={`${option.label}: ${option.votes} votes (${option.percentage.toFixed(0)}%)`}
                >
                  <div
                    className={`poll-bar-fill${isMine ? ' is-mine' : isLeading ? ' is-leading' : ''}`}
                    style={{ width: `${option.percentage}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="poll-card-foot">
        <span className="num">
          {poll.total_votes} {poll.total_votes === 1 ? 'vote' : 'votes'}
          {votedLabel ? ` · Your vote: ${votedLabel}` : showVoteButtons ? ' · 1 vote per student' : ''}
        </span>

        {(isCreator || onSendResultsToTeacher) && (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
            {isCreator && poll.is_open && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() => void handleClose()}
              >
                <Lock size={12} aria-hidden="true" />
                <span>Close poll</span>
              </button>
            )}
            {onSendResultsToTeacher && !poll.is_open && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={busy}
                onClick={() => onSendResultsToTeacher(poll)}
              >
                <Send size={12} aria-hidden="true" />
                <span>Send results to teacher</span>
              </button>
            )}
          </div>
        )}
      </div>
    </article>
  );
};
