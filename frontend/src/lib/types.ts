export type AssetType = "image" | "video" | "audio" | "text";
export interface Identity {
  tenant_id: string;
  tenant_name: string;
  project_id: string;
  project_name: string;
  credential_id: string;
  role: string;
  is_admin: boolean;
}
export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
export interface Job {
  job_id: string;
  asset_id: string;
  title: string | null;
  type: AssetType;
  version_id: string;
  version_no: number;
  status: string;
  current_stage: string | null;
  progress: number;
  attempt_count: number;
  next_attempt_at: string | null;
  error: Record<string, unknown> | null;
  operation_type: string;
  created_at: string;
  is_latest: boolean;
  active_version_id: string | null;
}
export interface Asset {
  asset_id: string;
  type: AssetType;
  title: string | null;
  original_name: string;
  size_bytes: number;
  content_type: string;
  status: string;
  active_version_id: string | null;
  created_at: string;
  updated_at: string;
  tag_ids: string[];
  latest_job: Job | null;
}
export interface Overview {
  total_assets: number;
  ready_assets: number;
  processing_assets: number;
  failed_assets: number;
  total_bytes: number;
  by_type: Record<AssetType, number>;
  recent_jobs: Job[];
}
export interface AssetDetail {
  asset_id: string;
  type: AssetType;
  title: string | null;
  tag_ids: string[];
  status: string;
  version: string | null;
  content: Record<string, unknown>;
  metadata: Record<string, unknown>;
}
export interface Tag {
  tag_id: string;
  name: string;
  parent_tag_id?: string | null;
  type?: AssetType;
  is_active?: boolean;
  order_index?: number;
}
export interface Version {
  version_id: string;
  version_no: number;
  status: string;
  is_active: boolean;
  created_at: string;
}
export interface SearchItem {
  asset_id: string;
  type: AssetType;
  title: string | null;
  version: string | null;
  tag_ids: string[];
  score: number | null;
  target_type: string | null;
  excerpt: string | null;
  start_ms?: number | null;
  end_ms?: number | null;
  parent_id?: string | null;
  child_id?: string | null;
  heading_path?: string | null;
  start_char?: number | null;
  end_char?: number | null;
  metadata: Record<string, unknown>;
}
export const assetTypes: AssetType[] = ["image", "video", "audio", "text"];
export const typeNames: Record<AssetType, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
  text: "文本",
};
