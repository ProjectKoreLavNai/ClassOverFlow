import React, { useEffect, useRef } from 'react';
import { Check } from 'lucide-react';
import { BrandMark } from '../layout/BrandMark';
import { DEFAULT_MARKS_DISTRIBUTION } from '../../utils/marksDistribution';
import { ThemeToggle } from '../ui/ThemeToggle';
import { AttendanceCheck } from './AttendanceCheck';
import { useReveal } from './useReveal';
import benches from '../../assets/home/benches.webp';
import benchesSmall from '../../assets/home/benches-960.webp';
import blackboard from '../../assets/home/blackboard.webp';
import campusBuses from '../../assets/home/campus-buses.webp';
import examHall from '../../assets/home/exam-hall.webp';
import examHallSmall from '../../assets/home/exam-hall-960.webp';
import register1880 from '../../assets/home/register-1880.webp';
import './home.css';

// Every section answers a question the class group chat asks. The course data is an example.
const NAV = [
  ['Attendance', '#attendance'],
  ['Syllabus', '#syllabus'],
  ['Notices', '#notices'],
  ['Marks', '#marks'],
  ['Questions', '#questions'],
];

const TOPICS: Array<[name: string, status: 'Taught' | 'Next class' | 'To come']> = [
  ['Symmetric ciphers', 'Taught'],
  ['Hash functions', 'Taught'],
  ['Number theory', 'Taught'],
  ['Key exchange', 'Next class'],
  ['Digital signatures', 'To come'],
  ['TLS', 'To come'],
];
const STATUS_PILL = { Taught: 'pill-positive', 'Next class': 'pill-warning', 'To come': '' };
const TAUGHT_COUNT = TOPICS.filter(([, status]) => status === 'Taught').length;

const NOTICE_STEPS = [
  ['The CR writes it once', 'From the CR desk, for the course they represent. Teachers can post too.'],
  ['It’s posted in the course', 'Everyone enrolled sees it in the stream, and can ask about it underneath.'],
  ['It reaches their phones', 'On Telegram or Discord, whichever each student has connected, and on WhatsApp where the department has set it up.'],
  ['It’s in their inbox', 'Announcements and deadline alerts go out by email as well.'],
];

const POLL = [
  { day: 'Sunday', votes: 9 },
  { day: 'Tuesday', votes: 26 },
  { day: 'Thursday', votes: 7 },
];
const POLL_TOTAL = POLL.reduce((sum, option) => sum + option.votes, 0);
const POLL_LEAD = Math.max(...POLL.map((option) => option.votes));

/** Whole percent, for bar widths and the labels beside them. */
const percent = (part: number, whole: number) => Math.round((part / whole) * 100);

const MARK_LABELS: Record<string, string> = { CT: 'Class tests', 'Mid term': 'Midterm' };
const MARKS_TOTAL = DEFAULT_MARKS_DISTRIBUTION.reduce((sum, item) => sum + item.total_marks, 0);

const QUESTIONS = [
  ['How do I get into a course?', 'Register with your university email, confirm the six-digit code we send, then enter the class code your teacher shares.'],
  ['Who can change my marks?', 'Only the teacher of that course. Each change is written to an audit log, and administrators read that log with the marks hidden.'],
  ['What can a CR do?', 'Post notices and run polls, in the course a teacher appointed them to. Marks and attendance stay with the teacher.'],
  ['Can admins read our announcements?', 'No. Announcements and comments are visible to the course teacher and the enrolled students.'],
  ['I missed the lecture. Now what?', 'The slides are in Classwork, sorted by topic. You can ask for an AI summary of a file and revise from that.'],
  ['I teach. Where do I start?', 'Create the course, list its topics and share the class code. Students join themselves.'],
];

const CREDITS = [
  ['Rows of Desks in Lecture Theatre', 'https://commons.wikimedia.org/wiki/File:Rows_of_Desks_in_Lecture_Theatre.jpg', 'Paul The Writer', 'CC0', 'https://creativecommons.org/publicdomain/zero/1.0/deed.en'],
  ['Ten Hatfield School registers, 1880–1881', 'https://commons.wikimedia.org/wiki/File:Ten_Hatfield_School_registers,_1880-1881_(1880)_(14778895585).jpg', 'Internet Archive Book Images', 'no known copyright restrictions', 'https://www.flickr.com/commons/usage/'],
  ['Mathematics (cryptography) on a blackboard', 'https://commons.wikimedia.org/w/index.php?curid=74912011', 'David Malone', 'CC BY 4.0', 'https://creativecommons.org/licenses/by/4.0/'],
  ['BUET Campus (07)', 'https://commons.wikimedia.org/w/index.php?curid=169229267', 'Yahya', 'CC BY-SA 4.0', 'https://creativecommons.org/licenses/by-sa/4.0/'],
  ['Inside the central hallroom of Curzon Hall', 'https://commons.wikimedia.org/w/index.php?curid=127039089', 'Ifteebd10', 'CC BY-SA 4.0', 'https://creativecommons.org/licenses/by-sa/4.0/'],
];

export const HomePage: React.FC = () => {
  const root = useRef<HTMLDivElement>(null);
  useReveal(root);

  // The page is loaded lazily, after the browser has already looked for the anchor in the URL.
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView();
  }, []);

  return (
    <div className="home" id="home" ref={root}>
      <a className="btn btn-secondary home-skip" href="#content">Skip to content</a>

      <header className="app-top">
        <a className="app-brand" href="#home">
          <BrandMark />
          <span translate="no">ClassOverflow</span>
        </a>
        <nav className="home-nav" aria-label="Sections">
          {NAV.map(([label, href]) => (
            <a key={href} href={href}>{label}</a>
          ))}
        </nav>
        <div className="home-account">
          <ThemeToggle />
          <a className="btn btn-ghost btn-sm" href="#signin">Sign in</a>
          <a className="btn btn-primary btn-sm home-top-register" href="#register">Create account</a>
        </div>
      </header>

      <main id="content">
        <div className="home-card hero">
          <div className="hero-text">
            <h1>Can I skip tomorrow?</h1>
            <p className="home-lead">
              ClassOverflow keeps your department’s attendance, syllabus, notices and marks in one place, so the answer is already there.
            </p>
            <div className="home-actions">
              <a className="btn btn-primary" href="#register">Create account</a>
              <a className="btn btn-secondary" href="#signin">Sign in</a>
            </div>
          </div>
          <img className="home-photo" src={benches} srcSet={`${benchesSmall} 960w, ${benches} 1920w`} sizes="(max-width: 900px) 100vw, 600px" width={1920} height={1446} alt="" fetchPriority="high" />
        </div>

        <AttendanceCheck />

        <section className="home-card split" data-reveal="" id="attendance" aria-labelledby="ticks-title">
          <div className="split-text">
            <h2 id="ticks-title">The same ticks since 1880</h2>
            <p className="home-lead">The teacher marks who is there. ClassOverflow does the counting.</p>
            <ul className="home-points">
              <li>Mark everyone present, then tap the few who aren’t.</li>
              <li>Every percentage is recalculated when the teacher saves.</li>
              <li>Anyone who falls under 75% is flagged by name, that same day.</li>
            </ul>
          </div>
          <figure>
            <img className="home-photo photo-register" src={register1880} width={1600} height={1750} loading="lazy" decoding="async" alt="Handwritten school register: a column of pupils’ names, then a grid of ink ticks for each week of term" />
            <figcaption>Record of attendance, West Brook School, Hatfield, 1880</figcaption>
          </figure>
        </section>

        <section className="home-card" data-reveal="" id="syllabus" aria-labelledby="syllabus-title">
          <h2 id="syllabus-title">What’s left before the final?</h2>
          <div className="split split-top">
            <div>
              <div className="panel-head">
                <h3 className="panel-title">Topics</h3>
                <span className="panel-note num">{TAUGHT_COUNT} of {TOPICS.length} taught</span>
              </div>
              <div className="bar" aria-hidden="true">
                <div className="bar-fill" style={{ width: `${percent(TAUGHT_COUNT, TOPICS.length)}%` }} />
              </div>
              <ul className="home-rows topics">
                {TOPICS.map(([name, status]) => (
                  <li key={name} data-taught={status === 'Taught' || undefined}>
                    <span className="topic-check" aria-hidden="true">
                      {status === 'Taught' && <Check size={13} strokeWidth={3} />}
                    </span>
                    <span className="topic-name">{name}</span>
                    <span className={`pill ${STATUS_PILL[status]}`}>{status}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="split-text">
              <img className="home-photo" src={blackboard} width={1400} height={948} loading="lazy" decoding="async" alt="Blackboard with a Diffie–Hellman key exchange between Alice and Bob, intercepted by Mallory" />
              <p>
                Three of six topics taught, three to go. The teacher ticks one off after class and the whole course sees it, so nobody revises a chapter that hasn’t been covered.
              </p>
            </div>
          </div>
        </section>

        <section className="home-card" data-reveal="" id="notices" aria-labelledby="notices-title">
          <h2 id="notices-title">Did everyone get the notice?</h2>
          <div className="split split-photo-first">
            <img className="home-photo photo-fill" src={campusBuses} width={1200} height={900} loading="lazy" decoding="async" alt="University buses parked under wet trees on a campus road in Dhaka after rain" />
            <ol className="home-rows notice-steps">
              {NOTICE_STEPS.map(([step, text]) => (
                <li key={step}>
                  <h3>{step}</h3>
                  <p>{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="home-card split" data-reveal="" aria-labelledby="poll-title">
          <div className="split-text">
            <h2 id="poll-title">Which day for the makeup class?</h2>
            <p className="home-lead">
              The CR asks once, each student votes once, and the CR emails the result to the teacher. Tuesday it is.
            </p>
          </div>
          <div>
            <ul className="poll-result-list home-poll">
              {POLL.map(({ day, votes }) => (
                <li key={day} className="poll-result-item">
                  <div className="poll-result-line">
                    <span className="poll-result-label">{day}</span>
                    <span className="poll-result-stats num">{votes} votes ({percent(votes, POLL_TOTAL)}%)</span>
                  </div>
                  <div className="poll-bar-track" aria-hidden="true">
                    <div
                      className={`poll-bar-fill${votes === POLL_LEAD ? ' is-leading' : ''}`}
                      style={{ width: `${percent(votes, POLL_TOTAL)}%` }}
                    />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="home-card" data-reveal="" id="marks" aria-labelledby="marks-title">
          <div className="split split-top">
            <div className="split-text">
              <h2 id="marks-title">Where do my marks come from?</h2>
              <p className="home-lead">
                From a split the teacher sets for the course and everyone can see. A new course starts with this one, out of {MARKS_TOTAL}.
              </p>
              <ul className="home-points">
                <li>Quizzes can count as an average, as the latest score, or as a capped total.</li>
                <li>You see your own marks. Your classmates don’t.</li>
                <li>Teachers can email each student their result.</li>
              </ul>
            </div>
            <div className="marks-side">
              <img className="home-photo photo-hall" src={examHall} srcSet={`${examHallSmall} 960w, ${examHall} 1920w`} sizes="(max-width: 900px) 100vw, 600px" width={1920} height={1110} loading="lazy" decoding="async" alt="Rows of empty wooden exam desks under strip lights in the central hall of Curzon Hall, Dhaka" />
              <div>
                <ul className="marks-list" aria-label="Default marks distribution">
                  {DEFAULT_MARKS_DISTRIBUTION.map(({ name, total_marks }) => (
                    <li key={name}>
                      <span>{MARK_LABELS[name] ?? name}</span>
                      <span className="bar" aria-hidden="true">
                        <span className="bar-fill" style={{ width: `${percent(total_marks, MARKS_TOTAL)}%` }} />
                      </span>
                      <strong className="num">{total_marks}</strong>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </section>

        <section className="home-card" data-reveal="" id="questions" aria-labelledby="questions-title">
          <h2 id="questions-title">Before you join</h2>
          <dl className="home-rows questions">
            {QUESTIONS.map(([question, answer]) => (
              <div key={question}>
                <dt>{question}</dt>
                <dd>{answer}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="home-card closing" data-reveal="" aria-labelledby="closing-title">
            <div className="closing-text">
              <h2 id="closing-title">See you in class tomorrow</h2>
              <div className="home-actions">
                <a className="btn btn-primary" href="#register">Create account</a>
                <a className="link-button" href="#signin">I already have one</a>
              </div>
            </div>
            <img src={benches} srcSet={`${benchesSmall} 960w, ${benches} 1920w`} sizes="(max-width: 900px) 100vw, 780px" width={1920} height={1446} loading="lazy" decoding="async" alt="Empty lecture room with rows of wooden benches, barred windows and ceiling fans" />
        </section>
      </main>

      <footer className="home-footer">
        <div>
          <p>Semester 3-1 · Computer Science &amp; Engineering</p>
          <p className="credits">
            Photographs, cropped:{' '}
            {CREDITS.map(([title, page, creator, licence, licenceUrl], index) => (
              <React.Fragment key={page}>
                <a href={page}>{title}</a> by {creator}, <a href={licenceUrl}>{licence}</a>
                {index < CREDITS.length - 1 ? '; ' : ', all via Wikimedia Commons.'}
              </React.Fragment>
            ))}
          </p>
        </div>
      </footer>
    </div>
  );
};
