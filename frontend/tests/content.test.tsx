import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { ContentView } from "../src/pages/AssetsPage";
import type { AssetDetail, SearchItem } from "../src/lib/types";

const detail: AssetDetail = {
  asset_id: "a",
  type: "text",
  title: "测试文档",
  tag_ids: [],
  status: "ready",
  version: "v1",
  metadata: {},
  content: {
    parents: [{ parent_id: "p1", text: "甲😀乙丙", heading_path: "第一章" }],
    targets: [],
  },
};
const hit: SearchItem = {
  asset_id: "a",
  type: "text",
  title: "测试文档",
  version: "v1",
  tag_ids: [],
  score: 1,
  target_type: "text_child",
  excerpt: "😀乙",
  metadata: {},
  parent_id: "p1",
  start_char: 1,
  end_char: 3,
};
describe("text search location", () => {
  it("highlights Python character offsets correctly across non-BMP characters", () => {
    Element.prototype.scrollIntoView = () => {};
    const { container } = render(<ContentView detail={detail} hit={hit} />);
    expect(container.querySelector("mark")).toHaveTextContent("😀乙");
    expect(container.querySelector(".matched-content")).toBeTruthy();
    expect(screen.getByText("第一章")).toBeVisible();
  });
  it("shows parent text without highlights for a different parent", () => {
    const { container } = render(
      <ContentView detail={detail} hit={{ ...hit, parent_id: "missing" }} />,
    );
    expect(container.querySelector("mark")).toBeNull();
    expect(screen.getByText("甲😀乙丙")).toBeVisible();
  });
});
