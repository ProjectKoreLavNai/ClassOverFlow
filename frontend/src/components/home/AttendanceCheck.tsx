import React, { useState } from 'react';
import { Minus, Plus } from 'lucide-react';
import { ATTENDANCE_MINIMUM, getSkipOutlook } from '../../utils/attendance';

const MIN_HELD = 4;
const MAX_HELD = 24;
const STARTING_HELD = 18;
const STARTING_ABSENCES = [3, 9, 10, 15];

const plural = (count: number, one: string, many: string) => (count === 1 ? one : many);

/** A row of a class register the visitor can fill in. It answers the headline above it. */
export const AttendanceCheck: React.FC = () => {
  const [held, setHeld] = useState(STARTING_HELD);
  // Kept at full length so lowering and raising the class count does not lose a mark.
  const [present, setPresent] = useState<boolean[]>(() =>
    Array.from({ length: MAX_HELD }, (_, index) => !STARTING_ABSENCES.includes(index))
  );

  const marks = present.slice(0, held);
  const attended = marks.filter(Boolean).length;
  const outlook = getSkipOutlook(attended, held);

  const toggle = (index: number) =>
    setPresent((current) => current.map((value, i) => (i === index ? !value : value)));

  const verdict = outlook.canSkip
    ? `Yes. You’d still be at ${outlook.percentIfMissed}%.`
    : outlook.percentNow < ATTENDANCE_MINIMUM
      ? `No. You’re already down to ${outlook.percentNow}%.`
      : `No. You’d drop to ${outlook.percentIfMissed}%.`;

  const detail = outlook.canSkip
    ? outlook.missesLeft === 1
      ? `That’s your last one. Miss two in a row and you’re under ${ATTENDANCE_MINIMUM}%.`
      : `You could miss ${outlook.missesLeft} in a row before falling under ${ATTENDANCE_MINIMUM}%.`
    : `The minimum is ${ATTENDANCE_MINIMUM}%. Attend the next ${plural(outlook.classesToAttend, 'class', `${outlook.classesToAttend} classes`)} and you can miss one.`;

  return (
    <div className="panel skip-check" role="group" aria-label="Try it with your own attendance">
      <div className="register-head">
        <div>
          <h2 className="panel-title">Software Engineering</h2>
          <p className="register-count num">
            {attended} of {held} attended, {outlook.percentNow}%
          </p>
        </div>
        <div className="register-held" role="group" aria-label="Classes held so far">
          <span aria-hidden="true">Classes held</span>
          <button
            type="button"
            className="btn btn-secondary btn-icon"
            onClick={() => setHeld((count) => count - 1)}
            disabled={held <= MIN_HELD}
            aria-label="One class fewer"
          >
            <Minus size={16} aria-hidden="true" />
          </button>
          <output className="num">{held}</output>
          <button
            type="button"
            className="btn btn-secondary btn-icon"
            onClick={() => setHeld((count) => count + 1)}
            disabled={held >= MAX_HELD}
            aria-label="One class more"
          >
            <Plus size={16} aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="register">
        <ol className="register-cells">
          {marks.map((isPresent, index) => (
            <li key={index}>
              <button
                type="button"
                className="register-cell"
                aria-pressed={!isPresent}
                aria-label={`Class ${index + 1}, absent`}
                onClick={() => toggle(index)}
              >
                {isPresent ? 'P' : 'A'}
              </button>
            </li>
          ))}
        </ol>
        <div className="register-next">
          <span>Tomorrow</span>
          <span className="register-cell" data-absent="">A</span>
        </div>
      </div>

      <div className="check-answer" aria-live="polite" aria-atomic="true">
        <p className="check-verdict num">{verdict}</p>
        <p className="check-detail num">{detail}</p>
      </div>
    </div>
  );
};
