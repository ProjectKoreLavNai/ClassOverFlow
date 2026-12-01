export interface MarksDistributionItem {
  name: string;
  total_marks: number;
}

export const DEFAULT_MARKS_DISTRIBUTION: MarksDistributionItem[] = [
  { name: 'Attendance', total_marks: 5 },
  { name: 'Assignment/presentation', total_marks: 5 },
  { name: 'CT', total_marks: 10 },
  { name: 'Mid term', total_marks: 20 },
  { name: 'Final', total_marks: 60 },
];

export const getStoredMarksDistribution = (courseId: number): MarksDistributionItem[] => {
  try {
    const raw = localStorage.getItem(`classoverflow_marks_dist_${courseId}`);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed.map((item) => ({
          name: String(item.name).trim(),
          total_marks: Math.max(0.01, Number(item.total_marks) || 0),
        }));
      }
    }
  } catch {
    // fallback to default
  }
  return DEFAULT_MARKS_DISTRIBUTION;
};

export const storeMarksDistribution = (courseId: number, items: MarksDistributionItem[]): void => {
  try {
    localStorage.setItem(`classoverflow_marks_dist_${courseId}`, JSON.stringify(items));
  } catch {
    // localStorage failure fallback
  }
};
