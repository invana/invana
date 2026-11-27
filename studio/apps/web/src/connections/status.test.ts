import { describe, expect, it } from "vitest";
import { short, shortMs } from "./status";

describe("short figures", () => {
	it("shortens thousands, millions and slow calls", () => {
		expect(short(15629)).toBe("15.6K");
		expect(short(1_200_000)).toBe("1.2M");
		expect(shortMs(10_000)).toBe("10 s");
		expect(shortMs(1500)).toBe("1.5 s");
		expect(shortMs(72_000)).toBe("1.2 min");
	});

	it("keeps anything under a thousand exact", () => {
		expect(short(523)).toBe("523");
		expect(short(0)).toBe("0");
		expect(shortMs(250)).toBe("250 ms");
	});
});
