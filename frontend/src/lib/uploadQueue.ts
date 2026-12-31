export type UploadAssetType = "image" | "video" | "audio" | "text";

export const assetTypeLabels: Record<UploadAssetType, string> = {
  image: "图片",
  video: "视频",
  audio: "音频",
  text: "文本",
};

export const supportedExtensions = {
  text: [".txt", ".md", ".markdown", ".docx"],
  image: [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"],
  video: [".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"],
  audio: [".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus", ".webm"],
} satisfies Record<UploadAssetType, string[]>;

export interface UploadFields {
  ratioMode: "auto" | "manual";
  ratioClass: string;
  audioKind: "other" | "clone";
  voiceGender: "male" | "female";
  authorizationRef: string;
}

export const defaultUploadFields: UploadFields = {
  ratioMode: "auto",
  ratioClass: "16:9",
  audioKind: "other",
  voiceGender: "female",
  authorizationRef: "",
};

export function inferAssetType(
  file: Pick<File, "name" | "type">,
): UploadAssetType | null {
  const extension = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
  if (extension === ".webm")
    return file.type.startsWith("audio/") ? "audio" : "video";
  for (const type of Object.keys(supportedExtensions) as UploadAssetType[]) {
    if (supportedExtensions[type].includes(extension)) return type;
  }
  return null;
}

export function buildUploadFields(
  type: UploadAssetType,
  fields: UploadFields,
): Record<string, string> {
  if (type === "image" || type === "video") {
    return fields.ratioMode === "manual"
      ? { ratio_mode: "manual", ratio_class: fields.ratioClass }
      : { ratio_mode: "auto" };
  }
  if (type === "audio") {
    return fields.audioKind === "clone"
      ? {
          audio_kind: "clone",
          voice_gender: fields.voiceGender,
          authorization_ref: fields.authorizationRef.trim(),
        }
      : { audio_kind: "other" };
  }
  return {};
}

export function validateUpload(
  file: Pick<File, "size" | "name">,
  type: UploadAssetType,
  title: string,
  fields: UploadFields,
  maxBytes?: number,
): string | null {
  if (!file.size) return "文件为空，请重新选择。";
  if (maxBytes && file.size > maxBytes)
    return "文件超过当前实例配置的上传大小限制。";
  const extension = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
  if (!supportedExtensions[type].includes(extension))
    return "文件扩展名与所选素材类型不匹配。";
  if (!title.trim()) return "请输入素材标题。";
  if (title.trim().length > 500) return "标题最多 500 个字符。";
  if (
    type === "audio" &&
    fields.audioKind === "clone" &&
    !fields.authorizationRef.trim()
  ) {
    return "克隆声音必须提供当前项目中已登记且有效的声音授权引用。";
  }
  return null;
}

export function isUncertainUploadError(error: unknown): boolean {
  const status =
    typeof error === "object" && error !== null && "status" in error
      ? Number((error as { status: unknown }).status)
      : 0;
  return !(status >= 400 && status < 500 && status !== 408 && status !== 499);
}
