export interface CourseTheme {
  banner: string;     // the course's colour behind its name, with white text on it (flat, never a gradient)
  accent: string;     // the same colour, for marks that belong to the course; lighter in dark mode
  textAccent: string; // a deeper shade of it, for text on the page surface (4.5:1 or better in both themes)
}

// Mixes in white by an amount index.css sets per theme: none in light mode.
const lift = (color: string, amount: '--course-text-lift' | '--course-mark-lift'): string =>
  `color-mix(in srgb, #ffffff var(${amount}), ${color})`;

// The original sage / clay / forest / slate course colours. Each banner holds white text at 4.5:1 or better.
const PALETTE: Record<string, CourseTheme> = {
  sage:   { banner: '#65745F', accent: lift('#65745F', '--course-mark-lift'), textAccent: lift('#4D5C48', '--course-text-lift') },
  clay:   { banner: '#9C6755', accent: lift('#9C6755', '--course-mark-lift'), textAccent: lift('#855241', '--course-text-lift') },
  forest: { banner: '#2C382F', accent: lift('#2C382F', '--course-mark-lift'), textAccent: lift('#1A241D', '--course-text-lift') },
  slate:  { banner: '#42556A', accent: lift('#42556A', '--course-mark-lift'), textAccent: lift('#263845', '--course-text-lift') },
};

const KNOWN: Record<string, keyof typeof PALETTE> = {
  '3102': 'sage',   // Software Design & Development
  '3101': 'clay',   // Database Systems
  '3104': 'clay',   // Operating Systems
  '3106': 'forest', // Machine Learning
};

const ORDER: Array<keyof typeof PALETTE> = ['sage', 'clay', 'forest', 'slate'];

const hash = (text: string): number => {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) >>> 0;
  return h;
};

// The colour is chosen from the course code, so a course looks the same on its card and its page.
// The second argument is kept for older callers and no longer changes the result.
export const getCourseTheme = (course: { code: string; bannerBg?: string }, _index: number = 0): CourseTheme => {
  const code = (course.code || '').toUpperCase();
  const known = Object.keys(KNOWN).find((k) => code.includes(k));
  if (known) return PALETTE[KNOWN[known]];
  return PALETTE[ORDER[hash(code) % ORDER.length]];
};

// People: a stable quiet tint per person, hues about 60 degrees apart. index.css sets its strength per theme.
const PERSON_HUES = [20, 80, 140, 190, 230, 340];

export const getPersonTint = (name: string): string =>
  `hsl(${PERSON_HUES[hash((name || '').toLowerCase()) % PERSON_HUES.length]} var(--person-saturation) var(--person-lightness))`;

export const getInitials = (name: string): string =>
  (name || '')
    .replace(/^(dr|prof)\.?\s+/i, '')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('');
