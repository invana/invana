import { describe, expect, it } from "vitest";
import { createApiClient, NoAnswerError } from "./client";
import { problemMessage } from "./problem";

/** A stand-in for the network: 401 until the token is "fresh", and it records every call. */
function network() {
	const calls: { path: string; authorization: string | null }[] = [];
	const fetch = async (request: Request) => {
		const path = new URL(request.url).pathname;
		const authorization = request.headers.get("Authorization");
		calls.push({ path, authorization });
		const status = authorization === "Bearer fresh" ? 200 : 401;
		return Response.json({ username: "ada" }, { status });
	};
	return { calls, fetch };
}

describe("createApiClient", () => {
	it("refreshes once for concurrent 401s, then retries each request", async () => {
		const { calls, fetch } = network();
		let token = "stale";
		let refreshes = 0;
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch,
			getAccessToken: () => token,
			refresh: async () => {
				refreshes += 1;
				token = "fresh";
				return true;
			},
		});

		const results = await Promise.all([api.GET("/health"), api.GET("/health")]);

		expect(refreshes).toBe(1);
		expect(results.map((r) => r.response.status)).toEqual([200, 200]);
		expect(
			calls.filter((c) => c.authorization === "Bearer fresh"),
		).toHaveLength(2);
	});

	it("returns the 401 without retrying when the refresh fails", async () => {
		const { calls, fetch } = network();
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch,
			getAccessToken: () => "stale",
			refresh: async () => false,
		});

		const { response } = await api.GET("/health");

		expect(response.status).toBe(401);
		expect(calls).toHaveLength(1);
	});

	it("tells onFailure of a 5xx and of a call with no answer, never of a 4xx", async () => {
		let failures = 0;
		const answers: (() => Promise<Response>)[] = [
			async () => new Response(null, { status: 503 }),
			async () => {
				throw new TypeError("Failed to fetch");
			},
			async () => Response.json({}, { status: 404 }),
		];
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch: () => (answers.shift() as () => Promise<Response>)(),
			getAccessToken: () => null,
			refresh: async () => false,
			onFailure: () => {
				failures += 1;
			},
		});

		await api.GET("/health");
		await expect(api.GET("/health")).rejects.toBeInstanceOf(NoAnswerError);
		await api.GET("/health");

		expect(failures).toBe(2);
	});
});

describe("problemMessage", () => {
	it("hides an unexpected error behind a generic line with its reference", () => {
		const message = problemMessage({
			code: "internal_error",
			detail: "secret internals",
			request_id: "r42",
		});

		expect(message).toBe("Something went wrong (reference r42). Try again.");
	});

	it("words the engine's detail from inside an error that carries it", () => {
		const taken = {
			code: "agent.name_taken",
			detail: "You already have an agent named 'A'.",
			request_id: "r1",
		};
		const wrapped = Object.assign(new Error("wrapped"), { problem: taken });

		expect(problemMessage(wrapped)).toBe(
			"You already have an agent named 'A'.",
		);
	});

	it("words a conflict an extension raised, whatever its code", () => {
		const refused = {
			code: "keep_everyone",
			status: 409,
			detail: "This person stays on.",
			request_id: "r2",
		};

		expect(problemMessage(refused)).toBe("This person stays on.");
	});
});
