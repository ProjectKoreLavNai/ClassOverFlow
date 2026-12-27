/** Attendance below this share of classes held is flagged, matching the backend gradebook. */
export const ATTENDANCE_MINIMUM = 75;

/** One decimal place, like the backend, so a figure here never disagrees with the gradebook. */
export const attendancePercent = (attended: number, held: number): number =>
  held > 0 ? Math.round((attended * 1000) / held) / 10 : 100;

const meetsMinimum = (attended: number, held: number): boolean =>
  attendancePercent(attended, held) >= ATTENDANCE_MINIMUM;

export interface SkipOutlook {
  percentNow: number;
  percentIfMissed: number;
  canSkip: boolean;
  /** Classes that can be missed in a row, starting with the next one. */
  missesLeft: number;
  /** When the next class cannot be missed: how many to attend first before one can. */
  classesToAttend: number;
}

/** Answers "can I miss the next class?" for a student who attended `attended` of `held`. */
export const getSkipOutlook = (attended: number, held: number): SkipOutlook => {
  const canSkip = meetsMinimum(attended, held + 1);

  let missesLeft = 0;
  while (attended > 0 && meetsMinimum(attended, held + missesLeft + 1)) missesLeft += 1;

  let classesToAttend = 0;
  while (!meetsMinimum(attended + classesToAttend, held + classesToAttend + 1)) classesToAttend += 1;

  return {
    percentNow: attendancePercent(attended, held),
    percentIfMissed: attendancePercent(attended, held + 1),
    canSkip,
    missesLeft,
    classesToAttend,
  };
};
