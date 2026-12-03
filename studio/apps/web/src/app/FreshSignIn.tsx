/**
 * A fresh sign-in: an act that widens what an LLM sees, or reveals what was sent, needs the person to have
 * signed in within the last few minutes (the engine's 401 `auth.reauth_required`). This asks for their
 * password in a modal, signs them in again, and repeats the act.
 *
 *     const fresh = useFreshSignIn();
 *     await fresh.run(() => readStepEvent(id));   // asks only when the engine does; undefined if cancelled
 *     return <>{…}{fresh.dialog}</>;
 *
 * A person who signs in through SSO has no password here; the dialog says to sign out and in again.
 */

import {
	Field,
	FieldDescription,
	FieldGroup,
	FieldLabel,
	PasswordInput,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { type ReactNode, useCallback, useRef, useState } from "react";

const REAUTH = "auth.reauth_required";

function needsFresh(error: unknown): boolean {
	const code =
		typeof error === "object" && error !== null && "code" in error
			? (error as { code: unknown }).code
			: undefined;
	return code === REAUTH;
}

export function useFreshSignIn(): {
	/** Run `act`; when the engine asks for a fresh sign-in, ask the person, then run it again. Undefined when they cancel; rejects with the act's own error. */
	run: <T>(act: () => Promise<T>) => Promise<T | undefined>;
	dialog: ReactNode;
} {
	const { user, signIn } = useAuth();
	const [open, setOpen] = useState(false);
	const [password, setPassword] = useState("");
	const [message, setMessage] = useState<string | null>(null);
	const [busy, setBusy] = useState(false);
	const pending = useRef<(() => Promise<unknown>) | null>(null);
	const settle = useRef<{
		resolve: (value: unknown) => void;
		reject: (error: unknown) => void;
	} | null>(null);

	const close = useCallback(() => {
		setOpen(false);
		setPassword("");
		setMessage(null);
		settle.current?.resolve(undefined);
		pending.current = settle.current = null;
	}, []);

	const run = useCallback(<T,>(act: () => Promise<T>) => {
		return act().catch((error: unknown) => {
			if (!needsFresh(error)) throw error;
			pending.current = act;
			setOpen(true);
			return new Promise<T | undefined>((resolve, reject) => {
				settle.current = {
					resolve: resolve as (value: unknown) => void,
					reject,
				};
			});
		});
	}, []);

	const submit = async (e: React.FormEvent) => {
		e.preventDefault();
		if (!user || !pending.current) return;
		setBusy(true);
		const failed = await signIn(user.username, password);
		if (failed) {
			setBusy(false);
			setMessage(failed);
			return;
		}
		const act = pending.current;
		const done = settle.current;
		pending.current = settle.current = null;
		setBusy(false);
		setOpen(false);
		setPassword("");
		setMessage(null);
		act().then(done?.resolve, done?.reject);
	};

	const dialog = (
		<Dialog open={open} onOpenChange={(next) => !next && close()}>
			<DialogContent className="sm:max-w-md">
				<form onSubmit={submit}>
					<FieldGroup>
						<DialogHeader>
							<DialogTitle>Sign in again to continue</DialogTitle>
							<DialogDescription>
								This changes what an LLM may see, so it needs a sign-in from the
								last five minutes.
							</DialogDescription>
						</DialogHeader>
						<Field>
							<FieldLabel htmlFor="fresh-password">
								Password for {user?.username}
							</FieldLabel>
							<PasswordInput
								id="fresh-password"
								autoFocus
								autoComplete="current-password"
								value={password}
								onChange={(e) => setPassword(e.target.value)}
							/>
							<FieldDescription>
								Signed in with SSO? Sign out and in again, then repeat it.
							</FieldDescription>
						</Field>
						{message && (
							<p role="alert" className="text-sm text-destructive">
								{message}
							</p>
						)}
						<DialogFooter>
							<Button type="button" variant="outline" onClick={close}>
								Cancel
							</Button>
							<Button type="submit" disabled={!password || busy}>
								Sign in and continue
							</Button>
						</DialogFooter>
					</FieldGroup>
				</form>
			</DialogContent>
		</Dialog>
	);

	return { run, dialog };
}
