export const QUIZ_TIME_ZONE = 'Asia/Dhaka';

const quizDateTimeFormatter = new Intl.DateTimeFormat('en-CA', {
  timeZone: QUIZ_TIME_ZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
});

const quizDueFormatter = new Intl.DateTimeFormat(undefined, {
  timeZone: QUIZ_TIME_ZONE,
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});

const dateTimeParts = (date: Date) => {
  const parts: Record<string, number> = {};
  quizDateTimeFormatter.formatToParts(date).forEach(({ type, value }) => {
    if (type !== 'literal') parts[type] = Number(value);
  });
  return parts;
};

export const formatQuizDue = (value: string | null | undefined): string => {
  if (!value) return 'No due date';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'No due date' : quizDueFormatter.format(date);
};

export const quizDateTimeFromIso = (value: string | null | undefined): string => {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const parts = dateTimeParts(date);
  return `${parts.year}-${String(parts.month).padStart(2, '0')}-${String(parts.day).padStart(2, '0')}T${String(parts.hour).padStart(2, '0')}:${String(parts.minute).padStart(2, '0')}`;
};

export const quizDateTimeToIso = (value: string): string | null => {
  if (!value) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!match) throw new Error('Enter a valid quiz date and time.');

  const [, yearText, monthText, dayText, hourText, minuteText] = match;
  const localParts = {
    year: Number(yearText),
    month: Number(monthText),
    day: Number(dayText),
    hour: Number(hourText),
    minute: Number(minuteText),
    second: 0,
  };
  const targetAsUtc = Date.UTC(
    localParts.year,
    localParts.month - 1,
    localParts.day,
    localParts.hour,
    localParts.minute,
  );
  let timestamp = targetAsUtc;

  for (let iteration = 0; iteration < 4; iteration += 1) {
    const displayed = dateTimeParts(new Date(timestamp));
    const displayedAsUtc = Date.UTC(
      displayed.year,
      displayed.month - 1,
      displayed.day,
      displayed.hour,
      displayed.minute,
      displayed.second,
    );
    const adjusted = timestamp + targetAsUtc - displayedAsUtc;
    if (adjusted === timestamp) break;
    timestamp = adjusted;
  }

  const resolved = dateTimeParts(new Date(timestamp));
  if (
    resolved.year !== localParts.year
    || resolved.month !== localParts.month
    || resolved.day !== localParts.day
    || resolved.hour !== localParts.hour
    || resolved.minute !== localParts.minute
  ) {
    throw new Error(`That local time is invalid in ${QUIZ_TIME_ZONE}.`);
  }

  return new Date(timestamp).toISOString();
};
