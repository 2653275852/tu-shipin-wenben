import { describe, expect, it } from "vitest";
import {
  buildUploadFields,
  defaultUploadFields,
  inferAssetType,
  isUncertainUploadError,
  validateUpload,
} from "../src/lib/uploadQueue";

describe("file type detection", () => {
  it.each([
    ["photo.JPG", "image/jpeg", "image"],
    ["clip.mp4", "video/mp4", "video"],
    ["speech.wav", "audio/wav", "audio"],
    ["notes.MD", "text/markdown", "text"],
    ["doc.docx", "", "text"],
    ["voice.webm", "audio/webm", "audio"],
    ["clip.webm", "video/webm", "video"],
  ])("detects %s as %s", (name, type, expected) => {
    expect(inferAssetType({ name, type })).toBe(expected);
  });
  it.each(["slides.pdf", "archive.zip", "README", "model.exe"])(
    "rejects unsupported format %s",
    (name) => {
      expect(inferAssetType({ name, type: "" })).toBeNull();
    },
  );
});

describe("upload-specific fields", () => {
  it("builds automatic and manual ratio fields only for images and video", () => {
    expect(buildUploadFields("image", defaultUploadFields)).toEqual({
      ratio_mode: "auto",
    });
    expect(
      buildUploadFields("video", {
        ...defaultUploadFields,
        ratioMode: "manual",
        ratioClass: "9:16",
      }),
    ).toEqual({ ratio_mode: "manual", ratio_class: "9:16" });
    expect(buildUploadFields("text", defaultUploadFields)).toEqual({});
  });
  it("includes explicit audio kind and trims authorization references", () => {
    expect(buildUploadFields("audio", defaultUploadFields)).toEqual({
      audio_kind: "other",
    });
    expect(
      buildUploadFields("audio", {
        ...defaultUploadFields,
        audioKind: "clone",
        authorizationRef: " consent-1 ",
      }),
    ).toEqual({
      audio_kind: "clone",
      voice_gender: "female",
      authorization_ref: "consent-1",
    });
  });
});

describe("upload validation", () => {
  const file = { name: "notes.txt", size: 1024 };
  it("accepts a supported, titled file", () => {
    expect(
      validateUpload(file, "text", "说明", defaultUploadFields, 2048),
    ).toBeNull();
  });
  it("rejects empty and oversized files", () => {
    expect(
      validateUpload({ ...file, size: 0 }, "text", "说明", defaultUploadFields),
    ).toContain("文件为空");
    expect(
      validateUpload(file, "text", "说明", defaultUploadFields, 512),
    ).toContain("上传大小限制");
  });
  it("rejects a mismatching type and missing title", () => {
    expect(
      validateUpload(file, "image", "说明", defaultUploadFields),
    ).toContain("不匹配");
    expect(validateUpload(file, "text", "  ", defaultUploadFields)).toContain(
      "标题",
    );
    expect(
      validateUpload(file, "text", "x".repeat(501), defaultUploadFields),
    ).toContain("500");
  });
  it("requires consent for clone audio and accepts ordinary audio", () => {
    const audio = { name: "voice.wav", size: 1024 };
    expect(
      validateUpload(audio, "audio", "声音", {
        ...defaultUploadFields,
        audioKind: "clone",
      }),
    ).toContain("声音授权");
    expect(
      validateUpload(audio, "audio", "声音", {
        ...defaultUploadFields,
        audioKind: "clone",
        authorizationRef: "consent-1",
      }),
    ).toBeNull();
    expect(
      validateUpload(audio, "audio", "声音", defaultUploadFields),
    ).toBeNull();
  });
  it("keeps network/server failures uncertain and treats 4xx as definite rejection", () => {
    expect(isUncertainUploadError(new Error("disconnected"))).toBe(true);
    expect(isUncertainUploadError({ status: 500 })).toBe(true);
    expect(isUncertainUploadError({ status: 0 })).toBe(true);
    expect(isUncertainUploadError({ status: 422 })).toBe(false);
    expect(isUncertainUploadError({ status: 403 })).toBe(false);
  });
});
