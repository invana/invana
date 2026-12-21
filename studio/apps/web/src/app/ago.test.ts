import { describe, expect, it } from "vitest";
import { when } from "./ago";

describe("when", () => {
	const now = new Date(2026, 11, 18, 12, 0);

	it("says today, yesterday and a weekday with the time, else the date", () => {
		expect(when(new Date(2026, 11, 18, 10, 2).toISOString(), now)).toBe(
			"Today 10:02",
		);
		expect(when(new Date(2026, 11, 17, 17, 12).toISOString(), now)).toBe(
			"Yesterday 17:12",
		);
		expect(when(new Date(2026, 11, 14, 16, 20).toISOString(), now)).toBe(
			"Mon 16:20",
		);
		expect(when(new Date(2026, 10, 12, 9, 0).toISOString(), now)).toBe(
			"12 Nov 2026",
		);
	});
});
