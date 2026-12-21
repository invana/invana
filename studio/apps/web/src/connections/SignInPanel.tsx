/**
 * The sign-in panel of a connection whose kind signs in with OAuth: Invana
 * never asks for a token. **Sign in** opens the server's sign-in page in a new
 * window (opened inside the click, so no popup blocker stops it), and the panel
 * asks the engine where the sign-in stands until it is signed in or failed.
 * A server that takes no client registration asks for a client ID and secret
 * first. A saved connection takes the tokens at once; unsaved settings hand the
 * finished sign-in to the form, which saves it with them.
 *
 * | State               | Shows                                         |
 * |---------------------|-----------------------------------------------|
 * | not signed in       | Sign in                                       |
 * | waiting             | "Waiting for the sign-in window…"             |
 * | signed in           | Signed in as {account} · scopes; Sign out     |
 * | failed, or expired  | why; Sign in again                            |
 */

import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	Label,
	useForm,
} from "@invana/forms";
import { Button, CheckResult } from "@invana/ui";
import { useEffect, useState } from "react";
import { useProblemWords } from "@/app/Disconnected";
import {
	type Connection,
	useSignInState,
	useSignOut,
	useStartSignIn,
} from "./queries";

export function SignInPanel({
	kind,
	url,
	connection,
	onSignedIn,
}: {
	kind: string;
	/** The server's URL as typed; unsaved settings sign in to it. */
	url: string;
	/** Given, the panel signs this saved connection in and out. */
	connection?: Connection;
	/** Unsaved settings: the finished sign-in to save with them, or null. */
	onSignedIn?: (pendingId: string | null) => void;
}) {
	const words = useProblemWords();
	const start = useStartSignIn();
	const signOut = useSignOut();
	const [pendingId, setPendingId] = useState<string | null>(null);
	const [redirectUri, setRedirectUri] = useState<string | null>(null);
	const form = useForm<FieldValues>({
		defaultValues: { client: { id: "", secret: "" } },
	});
	const client = form.watch("client") as { id: string; secret: string };
	const fields: FieldConfig[] = [
		{ name: "id", type: "text", label: "Client ID", colSpan: 2 },
		{ name: "secret", type: "password", label: "Client secret", colSpan: 2 },
	];
	const state = useSignInState(pendingId);
	const status = state.data?.status;

	useEffect(() => {
		onSignedIn?.(status === "signed_in" ? pendingId : null);
	}, [status, pendingId, onSignedIn]);

	const begin = () => {
		const window_ = window.open(
			"about:blank",
			"invana-sign-in",
			"width=520,height=680",
		);
		start.mutate(
			{
				...(connection ? { connectionId: connection.id } : { kind, url }),
				clientId: redirectUri ? client.id : undefined,
				clientSecret: redirectUri ? client.secret : undefined,
			},
			{
				onSuccess: (started) => {
					if (started.needs_client || !started.authorize_url) {
						window_?.close();
						setRedirectUri((now) => now ?? started.redirect_uri);
						return;
					}
					if (window_) window_.location.href = started.authorize_url;
					setPendingId(started.pending_id ?? null);
				},
				onError: () => window_?.close(),
			},
		);
	};

	const saved = status === "waiting" ? null : connection?.sign_in;
	const signedIn =
		saved?.status === "signed_in"
			? saved
			: status === "signed_in"
				? { account: state.data?.account ?? "", scopes: [] as string[] }
				: null;
	const failed =
		status === "failed"
			? (state.data?.error ?? "The sign-in failed.")
			: saved?.status === "sign_in_again"
				? "The server no longer accepts this sign-in."
				: null;

	const signInButton = (label: string) => (
		<Button
			type="button"
			variant={label === "Sign in" ? "default" : "outline"}
			size="sm"
			onClick={begin}
			disabled={start.isPending || !url}
		>
			{start.isPending ? "Opening…" : label}
		</Button>
	);

	return (
		<div className="space-y-2">
			<Label>Sign-in</Label>
			{status === "waiting" ? (
				<CheckResult
					status="checking"
					title="Waiting for the sign-in window…"
					action={signInButton("Open again")}
				/>
			) : signedIn ? (
				<CheckResult
					status="ok"
					title={`Signed in as ${signedIn.account}`}
					details={signedIn.scopes.length ? [signedIn.scopes.join(" ")] : []}
					action={
						connection?.sign_in ? (
							<Button
								type="button"
								variant="outline"
								size="sm"
								onClick={() =>
									signOut.mutate(connection.id, {
										onSuccess: () => setPendingId(null),
									})
								}
								disabled={signOut.isPending}
							>
								Sign out
							</Button>
						) : undefined
					}
				/>
			) : failed ? (
				<CheckResult
					status="failed"
					title="Sign in again"
					error={failed}
					action={signInButton("Sign in again")}
				/>
			) : (
				<div className="flex items-center justify-between gap-2">
					<p className="text-muted-foreground">
						{connection
							? "Not signed in. Invana signs in at the server with OAuth; no token is typed."
							: "Invana signs in at the server with OAuth; no token is typed."}
					</p>
					{signInButton("Sign in")}
				</div>
			)}

			{redirectUri && !signedIn && (
				<div className="space-y-2 rounded-md border border-border p-3">
					<p className="text-muted-foreground">
						This server takes no client registration. Register Invana there with
						the redirect URL <code>{redirectUri}</code>, then give its client ID
						and secret and sign in.
					</p>
					<Form {...form}>
						<FormField.ObjectField
							control={form.control}
							name="client"
							fields={fields}
							labelPosition="top"
							columns={2}
						/>
					</Form>
				</div>
			)}
			{signOut.data && !signOut.data.revoked && (
				<p className="text-muted-foreground">
					Signed out. The server has no way to revoke tokens, so they were only
					deleted here.
				</p>
			)}
			{(start.error || signOut.error) && (
				<p role="alert" className="text-destructive">
					{words(start.error ?? signOut.error)}
				</p>
			)}
		</div>
	);
}
