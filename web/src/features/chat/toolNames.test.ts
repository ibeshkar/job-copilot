import { IconCoin, IconTool } from "@tabler/icons-react";
import { describe, expect, it } from "vitest";

import { plainToolLabel, toolIcon, toolNoun, toolNouns } from "./toolNames";

describe("tool names", () => {
  it("drops the server's leading emoji, keeps digits and plain labels", () => {
    expect(plainToolLabel("💰 Estimate salaries")).toBe("Estimate salaries");
    expect(plainToolLabel("🗂️ Read and update my tracker")).toBe("Read and update my tracker");
    expect(plainToolLabel("3D tools")).toBe("3D tools");
    expect(plainToolLabel("Search job ads")).toBe("Search job ads");
    expect(plainToolLabel("💰")).toBe("💰");
  });

  it("names each tool once with a short noun, in the order they ran", () => {
    expect(
      toolNouns([
        { name: "get_applications", label: "🗂️ Read and update my tracker" },
        { name: "estimate_salary", label: "💰 Estimate salaries" },
        { name: "update_tracker", label: "🗂️ Read and update my tracker" },
      ]),
    ).toEqual(["application tracker", "salary estimate"]);
    expect(toolNoun("brand_new_tool", "🧪 Try Things")).toBe("try Things");
    expect(toolNoun("brand_new_tool", "")).toBe("brand new tool");
  });

  it("chooses a Tabler icon by name, a generic one when unknown", () => {
    expect(toolIcon("estimate_salary")).toBe(IconCoin);
    expect(toolIcon("salary")).toBe(IconCoin);
    expect(toolIcon("unknown")).toBe(IconTool);
  });
});
