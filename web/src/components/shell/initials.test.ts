import { describe, expect, it } from "vitest";

import { initials } from "./initials";

describe("initials", () => {
  it("uses only letters from the name's words", () => {
    expect(initials("Alex Novak (demo)")).toBe("AN");
    expect(initials("Ada Example")).toBe("AE");
    expect(initials("  Grace   Hopper  ")).toBe("GH");
  });

  it("keeps letters outside ASCII", () => {
    expect(initials("Łukasz Öz")).toBe("ŁÖ");
    expect(initials("élodie dupont")).toBe("ÉD");
    expect(initials("Søren")).toBe("S");
  });

  it("skips words that don't start with a letter", () => {
    expect(initials("(demo) 42 Zoë")).toBe("Z");
    expect(initials("Mary-Jane 🙂")).toBe("MJ");
  });

  it("falls back to the email's local part, then to a question mark", () => {
    expect(initials("ada.lovelace@example.com")).toBe("AL");
    expect(initials("e2e@example.com")).toBe("E");
    expect(initials("")).toBe("?");
    expect(initials("(1)")).toBe("?");
  });
});
