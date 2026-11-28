export type User = { id: string; name: string; email: string; role: 'user' | 'researcher' }
export type Prediction = { label: string; label_index: number; score: number; threshold: number; detected: boolean }
export type Citation = { label: string; chunk_id: string; title: string; url: string; excerpt: string; content_sha256: string }
export type Mitigation = { text: string; citation_ids: string[] }
export type Finding = { label: string; explanation: string; citation_ids: string[]; mitigations: Mitigation[] }
export type Explanation = {
  id: string; revision: number; status: string; stage: string | null; stage_at: string | null;
  items: Finding[]; citations: Citation[];
  provenance: { requested_model?: string; response_model?: string; corpus_sha256?: string; source_truncated?: boolean };
  created_at: string; error_code: string | null;
}
export type Summary = {
  id: string; filename: string; parent_id: string | null; created_at: string; updated_at: string;
  classification_status: string; rag_status: string;
}
export type Analysis = Summary & {
  source_code: string; source_sha256: string; input_method: 'paste' | 'upload';
  model_sha256: string; model_snapshot: { name: string; schema_version: string; labels: Prediction[] };
  predictions: Prediction[]; explanations: Explanation[]; error_code: string | null;
}
export type HistoryResponse = {
  items: (Summary & { detected_count: number })[]; total: number; page: number; limit: number;
}
