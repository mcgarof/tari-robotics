import { describe, expect, it } from "vitest";

import type { components } from "../api/schema.generated";
import { collectDraft, parseDraft } from "./parameterDraft";

type Descriptor = components["schemas"]["ParameterDescriptor"];
const descriptor: Descriptor = {
  name: "gain", unit: "-", value_type: "FLOAT32", boot_default: 1,
  minimum: { kind: "EXCLUSIVE", value: 0 },
  maximum: { kind: "INCLUSIVE", value: 2 },
};

describe("parameter draft validation", () => {
  it("accepts decimal and scientific notation within advertised bounds", () => {
    expect(parseDraft("1.5", descriptor)).toEqual({ value: 1.5 });
    expect(parseDraft("2e0", descriptor)).toEqual({ value: 2 });
  });
  it.each(["", " ", "0x10", "NaN", "Infinity", "1,5", "1e999", "1e-999", "1e-40", "0", "2.1"])(
    "rejects invalid, unrepresentable or out of bounds draft %s", (draft) => {
      expect(parseDraft(draft, descriptor)).toHaveProperty("error");
    },
  );
  it("checks exclusive bounds after FLOAT32 rounding", () => {
    const exclusive: Descriptor = { ...descriptor, maximum: { kind: "EXCLUSIVE", value: 2 } };
    expect(parseDraft("1.999999999", exclusive)).toHaveProperty("error");
  });
  it("collects only explicit changed assignments and keeps validation errors separate", () => {
    const descriptors = [descriptor, { ...descriptor, name: "__proto__" }, { ...descriptor, name: "other" }];
    const observed = new Map([["gain", 1], ["__proto__", 1], ["other", 1]]);
    const edits = new Map([["gain", "1"], ["__proto__", "1.5"], ["other", ""]]);
    const result = collectDraft(descriptors, observed, edits);
    expect(result.updates).toEqual([{ name: "__proto__", value: 1.5 }]);
    expect(result.errors.has("other")).toBe(true);
  });
  it("does not validate an unchanged rounded read-back against bounds", () => {
    const result = collectDraft([descriptor], new Map([["gain", 0]]), new Map([["gain", "0"]]));
    expect(result.updates).toEqual([]);
    expect(result.errors.size).toBe(0);
  });
});
