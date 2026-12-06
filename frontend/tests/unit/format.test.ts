import { describe, expect, it } from "vitest";

import { clock, duration, shortDuration } from "@/lib/format";

describe("format", () => {
  it("duration keeps the two largest units", () => {
    expect(duration(121358)).toBe("1d 9h");
    expect(duration(3725)).toBe("1h 2m");
    expect(duration(0)).toBe("0s");
    expect(duration(null)).toBe("—");
  });

  it("shortDuration fits on one axis tick", () => {
    expect(shortDuration(121358)).toBe("1d");
    expect(shortDuration(70000)).toBe("19h");
    expect(shortDuration(1560)).toBe("26m");
    expect(shortDuration(12)).toBe("12s");
  });

  it("clock cites call time as mm:ss", () => {
    expect(clock(102)).toBe("01:42");
    expect(clock(5.9)).toBe("00:05");
  });
});
