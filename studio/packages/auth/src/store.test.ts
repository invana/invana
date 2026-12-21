import { createApiClient } from "@invana-studio/api-client";
import { describe, expect, it } from "vitest";
import { createAuth } from "./store";

const user = {
	id: "0193a0c0-0000-7000-8000-000000000001",
	username: "ada",
	email: "ada@example.com",
	display_name: "Ada",
	must_change_password: false,
};

/** A stand-in for the engine's /api/auth: one valid password, no refresh cookie. */
async function engine(request: Request): Promise<Response> {
	const path = new URL(request.url).pathname;
	if (path === "/api/auth/login") {
		const body = await request.json();
		if (body.password === "right-password") {
			return Response.json({
				access_token: "token",
				token_type: "bearer",
				expires_in: 900,
				user,
			});
		}
	}
	return Response.json(
		{
			code: "not_authenticated",
			detail: "Invalid username or password.",
			request_id: "r1",
		},
		{ status: 401 },
	);
}

function setUp(seen: string[] = []) {
	let auth: ReturnType<typeof createAuth> | undefined;
	const api = createApiClient({
		baseUrl: "http://engine",
		fetch: (request: Request) => {
			seen.push(new URL(request.url).pathname);
			return engine(request);
		},
		getAccessToken: () => auth?.getAccessToken() ?? null,
		refresh: () => auth?.refresh() ?? Promise.resolve(false),
	});
	auth = createAuth(api);
	return auth;
}

describe("createAuth", () => {
	it("signs in and holds the user and token", async () => {
		const auth = setUp();

		expect(await auth.signIn("ada", "right-password")).toBeNull();

		expect(auth.store.getState()).toMatchObject({
			status: "signed-in",
			accessToken: "token",
			user: { username: "ada" },
		});
	});

	it("is signed out when there is no session to restore, and shows why a sign-in failed", async () => {
		const auth = setUp();

		expect(await auth.refresh()).toBe(false);
		expect(auth.store.getState().status).toBe("signed-out");
		expect(await auth.signIn("ada", "wrong")).toBe(
			"Invalid username or password.",
		);
	});

	it("says the engine can't be reached when a sign-in gets no answer", async () => {
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch: async () => {
				throw new TypeError("Failed to fetch");
			},
			getAccessToken: () => null,
			refresh: async () => false,
		});

		expect(await createAuth(api).signIn("ada", "right-password")).toBe(
			"Can't reach the Invana engine.",
		);
	});

	it("keeps the session when a refresh gets no answer or a 5xx", async () => {
		const answers: (() => Promise<Response>)[] = [
			async () =>
				Response.json({
					access_token: "token",
					token_type: "bearer",
					expires_in: 900,
					user,
				}),
			async () => new Response(null, { status: 502 }),
			async () => {
				throw new TypeError("Failed to fetch");
			},
		];
		let auth: ReturnType<typeof createAuth> | undefined;
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch: () => (answers.shift() as () => Promise<Response>)(),
			getAccessToken: () => auth?.getAccessToken() ?? null,
			refresh: () => auth?.refresh() ?? Promise.resolve(false),
		});
		auth = createAuth(api);
		await auth.signIn("ada", "right-password");

		expect(await auth.refresh()).toBe(false);
		expect(await auth.refresh()).toBe(false);
		expect(auth.store.getState()).toMatchObject({
			status: "signed-in",
			accessToken: "token",
		});
	});

	it("keeps loading and says why when a restore answers 500", async () => {
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch: async () =>
				Response.json(
					{ code: "internal_error", detail: "boom", request_id: "r9" },
					{ status: 500 },
				),
			getAccessToken: () => null,
			refresh: async () => false,
		});
		const auth = createAuth(api);

		expect(await auth.refresh()).toBe(false);

		expect(auth.store.getState()).toMatchObject({
			status: "loading",
			failure: { request_id: "r9" },
		});
	});

	it("signs out at once when the engine can't be reached, and revokes on the next load instead of restoring", async () => {
		const seen: string[] = [];
		const kept = new Map<string, string>();
		const storage = {
			getItem: (key: string) => kept.get(key) ?? null,
			setItem: (key: string, value: string) => void kept.set(key, value),
			removeItem: (key: string) => void kept.delete(key),
		};
		let down = true;
		const api = createApiClient({
			baseUrl: "http://engine",
			fetch: async (request: Request) => {
				if (down) throw new TypeError("Failed to fetch");
				seen.push(new URL(request.url).pathname);
				return new Response(null, { status: 204 });
			},
			getAccessToken: () => null,
			refresh: async () => false,
		});
		const auth = createAuth(api, storage);
		auth.store.setState({ status: "signed-in", user, accessToken: "token" });

		await auth.signOut();
		expect(auth.store.getState().status).toBe("signed-out");

		down = false;
		const reloaded = createAuth(api, storage);
		expect(await reloaded.refresh()).toBe(false);

		expect(seen).toEqual(["/api/auth/logout"]);
		expect(reloaded.store.getState().status).toBe("signed-out");
		expect(kept.size).toBe(0);
	});

	it("sends one refresh when two are asked for at once, as React's StrictMode does on load", async () => {
		const seen: string[] = [];
		const auth = setUp(seen);

		const results = await Promise.all([auth.refresh(), auth.refresh()]);

		expect(results).toEqual([false, false]);
		expect(seen.filter((path) => path === "/api/auth/refresh")).toHaveLength(1);
	});
});
