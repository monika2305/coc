// One invented applicant, scored the way engine.py scores a real one.

export const WEIGHTS = { evidence: 0.5, assessment: 0.3, experience: 0.2 };

export const APPLICANT = {
  skillsFound: 7,
  skillsRequired: 8,
  assessment: 0.9,
  years: 5,
  yearsRequired: 4,
  name: "Kavitha R",
  college: "State university",
};

const evidence = APPLICANT.skillsFound / APPLICANT.skillsRequired;
const experience = Math.min(APPLICANT.years / APPLICANT.yearsRequired, 1);

export const PARTS = [
  { label: "Evidence", detail: "7 of 8 required skills", value: evidence, weight: WEIGHTS.evidence },
  { label: "Assessment", detail: "90% on role questions", value: APPLICANT.assessment, weight: WEIGHTS.assessment },
  { label: "Experience", detail: "5 years, 4 required", value: experience, weight: WEIGHTS.experience },
];

/** GlassBox's formula. It takes no name and no college, so neither can matter. */
export const glassBoxScore = () =>
  100 * PARTS.reduce((sum, part) => sum + part.value * part.weight, 0);

export const NAMES = ["Kavitha R", "James Miller", "Fatima Khan"];
export const COLLEGES = ["State university", "Elite institute", "Community college"];

// Invented numbers for an invented screener that looks where it should not.
const NAME_BIAS = { "James Miller": 4, "Fatima Khan": -5 };
const COLLEGE_BIAS = { "Elite institute": 6, "Community college": -8 };

export const biasedScore = ({ name, college }) =>
  glassBoxScore() + (NAME_BIAS[name] || 0) + (COLLEGE_BIAS[college] || 0);
