import { describe, expect, it } from "vitest";
import { formatCode, isCompleteCode } from "./code";

describe("formatCode", () => {
  it.each([
    ["", ""],
    ["123", "123"],
    ["1234", "1234"],
    ["12345", "1234-5"],
    ["123456789012", "1234-5678-9012"],
    ["1234 5678 9012 99", "1234-5678-9012"],
    ["12a3-4b56", "1234-56"],
    ["1234-5678-9012", "1234-5678-9012"],
  ])("formats %j as %j", (input, expected) => {
    expect(formatCode(input)).toBe(expected);
  });

  it("accepts only the full NNNN-NNNN-NNNN mask", () => {
    expect(isCompleteCode("1234-5678-9012")).toBe(true);
    expect(isCompleteCode("1234-5678-901")).toBe(false);
    expect(isCompleteCode("123456789012")).toBe(false);
  });
});
