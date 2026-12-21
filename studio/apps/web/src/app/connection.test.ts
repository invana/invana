import { afterEach, describe, expect, it, vi } from "vitest";
import { createConnection } from "./connection";

/** A stand-in engine whose `/health` and `/health/ready` answer as `health` says at the time. */
function engine(health: { up: boolean; ready: boolean }) {
	return async (url: string) => {
		if (!health.up) throw new TypeError("Failed to fetch");
		const ok = url.endsWith("/health/ready") ? health.ready : true;
		return new Response(null, { status: ok ? 200 : 503 });
	};
}

describe("createConnection", () => {
	afterEach(() => {
		vi.useRealTimers();
	});

	it("shows no outage when a call fails while the engine answers its health", async () => {
		const connection = createConnection({
			baseUrl: "http://engine",
			onBack: () => undefined,
			fetch: engine({ up: true, ready: true }),
		});

		connection.report();
		await vi.waitFor(() => expect(connection.get().outage).toBeNull());

		expect(connection.get().retryAt).toBeNull();
	});

	it("counts the engine down after two failed checks, and calls onBack once it answers", async () => {
		vi.useFakeTimers();
		const health = { up: false, ready: true };
		const onBack = vi.fn();
		const connection = createConnection({
			baseUrl: "http://engine",
			onBack,
			fetch: engine(health),
		});

		connection.report();
		expect(connection.get().confirming).toBe(true);
		const settled = connection.settled();
		await vi.advanceTimersByTimeAsync(1_999);
		expect(connection.get().outage).toBeNull();
		await vi.advanceTimersByTimeAsync(1);
		expect(connection.get().outage).toBe("engine");
		expect(await settled).toMatchObject({
			outage: "engine",
			confirming: false,
		});

		health.up = true;
		await vi.advanceTimersByTimeAsync(10_000);

		expect(connection.get()).toMatchObject({ outage: null, back: true });
		expect(onBack).toHaveBeenCalledOnce();
	});
});
