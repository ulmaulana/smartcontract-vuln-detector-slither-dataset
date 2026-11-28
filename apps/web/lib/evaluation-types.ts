export type RunSummary = {
  id: string; title: string; created_at: string; published: boolean;
  contract_count: number; manifest_sha256: string;
}
export type Confusion = {
  tp: number; fn: number; fp: number; tn: number; support: number;
  accuracy: number | null; precision: number | null; recall: number | null; f1: number | null;
}
export type CategoryMetrics = {
  positive: number; negative: number; unknown: number; failed_labeled: number; valid_labeled: number;
  operational_tp: number; operational_fn: number; operational_recall: number | null;
  decision_success: number | null; classification: Confusion | null;
}
export type SystemMetrics = {
  assigned: number; processed: number; coverage: number | null; duration_ms: number;
  failures: { contract_id: string; error_code: string }[];
  categories: Record<string, CategoryMetrics>; micro: Confusion | null;
  macro: Record<string, { value: number | null; categories: number }>; eligible_categories: number;
}
export type RunDetail = RunSummary & {
  mapping: { category: string; capstone_label: string; eh_label: string; definition: string }[];
  metrics: Record<'capstone' | 'eh', SystemMetrics>;
  audit: { included_count: number; excluded_count: number; policy: string;
    split_manifests: { split: string; records: number; sha256: string; source_record: string }[] };
  provenance: { annotation: string; capstone: RunnerVersion; eh: RunnerVersion };
  samples: {
    contract_id: string; source_sha256: string; exclusion: string | null;
    annotation: Record<string, string>; annotation_source: string;
    predictions: { system: string; label: string; predicted: boolean | null;
      status: string; score: number | null; error_code: string | null; duration_ms: number }[];
  }[];
  page: number; limit: number;
}
type RunnerVersion = { artifact_sha256: string; runner_version: string; preprocessing: string }

export type ReviewSummary = {
  rag: { cases: number; target_cases: number; target_per_dimension: number;
    technical: number | null; grounding: number | null; relevance: number | null };
  uat: { version: string; recorded: number; accepted: number; participants: number; expected: number; acceptance: number | null }[];
  scenarios: Record<string, string>;
}
