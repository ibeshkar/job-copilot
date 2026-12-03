// What: short names for the generated API types the ATS CV review uses.
// Why: `Schemas["CvReviewOut"]` in every signature is noise. These are aliases only — the
//      shapes come from the API schema (src/lib/api/schema.d.ts), never hand-written copies.

import type { Schemas } from "@/lib/api";

export type CvReview = Schemas["CvReviewOut"];
export type CvDocument = Schemas["CvDocumentOut"];
export type CvLine = Schemas["CvLine"];
export type CvFinding = Schemas["CvFinding"];
export type CvFindingLocation = Schemas["CvFindingLocation"];
export type CvMeasurements = Schemas["CvMeasurements"];
export type CvSectionReport = Schemas["CvSectionReport"];
export type CvSectionSpan = Schemas["CvSectionSpan"];
export type CvSuggestion = Schemas["CvSuggestionOut"];
export type CvGrounding = Schemas["CvGrounding"];
export type CvDecision = Schemas["CvDecisionOut"];
export type CvRevision = Schemas["CvRevisionOut"];
export type CvRevisionSummary = Schemas["CvRevisionSummaryOut"];
export type CvTailoring = Schemas["CvTailoringOut"];
export type CvTailoringQuestion = Schemas["CvTailoringQuestionOut"];
export type CvTailoringAnswer = Schemas["CvTailoringAnswerOut"];
export type CvExportReport = Schemas["CvExportReportOut"];
export type CvExportFile = Schemas["CvExportFileOut"];
export type CvExportVerification = Schemas["CvExportVerification"];
export type CvJobLink = Schemas["CvJobLinkOut"];
export type CvFixture = Schemas["CvFixtureOut"];
export type CvInsufficientText = Schemas["CvInsufficientTextOut"];
export type AtsRubric = Schemas["AtsRubricOut"];
export type AtsRubricCheck = Schemas["AtsRubricCheck"];
export type JobCard = Schemas["JobCard"];

export type FileType = CvDocument["file_type"];
export type Severity = CvFinding["severity"];
export type Confidence = CvFinding["confidence"];
export type FixKind = CvFinding["fix_kind"];
export type Region = CvLine["region"];
export type SectionKind = CvSectionSpan["kind"];
