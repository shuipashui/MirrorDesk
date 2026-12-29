import { describe, it, expect } from "vitest";
import { fitFrame, framePoint, useHid } from "./display";

describe("per-device input", () => {
  it("recognizes the K30 by USB name or ADB identity", () => {
    expect(useHid("auto", "Redmi K30 Pro Zoom Edition")).toBe(true);
    expect(useHid("auto", "Android", undefined, "lmipro")).toBe(true);
    expect(useHid("auto", "Redmi_K30_Pro")).toBe(true);
    expect(useHid("auto", "REDMI K100 Pro Max")).toBe(false);
    expect(useHid("auto", "K300")).toBe(false);
  });
  it("respects a manual selection", () => {
    expect(useHid("sdk", "Redmi K30")).toBe(false);
    expect(useHid("hid", "Android")).toBe(true);
  });
});
describe("rotated view", () => {
  it.each([
    [0, 25, 50],
    [1, 25, 150],
    [2, 75, 150],
    [3, 75, 50],
  ])("maps a click back at quarter-turn %i", (rotation, x, y) => {
    expect(framePoint(0.25, 0.25, 100, 200, rotation)).toEqual({ x, y });
  });
  it("keeps captured drags inside the source frame", () => {
    expect(framePoint(1.5, -0.2, 100, 200, 1)).toEqual({ x: 0, y: 0 });
    expect(framePoint(0, 0, 100, 200, 2)).toEqual({ x: 99, y: 199 });
  });
  it("fits a portrait video in a landscape pane without stretching", () => {
    expect(fitFrame(1080, 2160, 806, 406, 1)).toMatchObject({
      width: "400px",
      height: "800px",
      clipPath: "",
    });
  });
  it("centers an off-axis crop before applying rotation", () => {
    expect(fitFrame(100, 200, 206, 106, 3, [10, 20, 50, 100])).toEqual({
      width: "200px",
      height: "400px",
      transform: "translate(-50%, -50%) rotate(270deg) translate(30px, 60px)",
      clipPath: "inset(40px 80px 160px 20px)",
    });
  });
});
