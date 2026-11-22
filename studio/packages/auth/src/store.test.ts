import { createApiClient } from "@invana-studio/api-client";
import { describe, expect, it } from "vitest";
import { createAuth } from "./store";

const user = {
	id: "0193a0c0-0000-7000-8000-000000000001",
	username: "ada",
	email: "ada@example.com",
	display_name: "Ada",
	role: "member",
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

function setUp() {
	let auth: ReturnType<typeof createAuth> | undefined;
	const api = createApiClient({
		baseUrl: "http://engine",
		fetch: engine,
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
});
