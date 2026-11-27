/**
 * The Admin page's two modals: **New user** (username, email, display name, a starting password, Make platform
 * admin) and **Set a password** for one person. The person changes a password set here at their next sign-in.
 */
import {
	Checkbox,
	Field,
	FieldDescription,
	FieldLabel,
	Input,
	Label,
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
import { type FormEvent, useState } from "react";
import { ErrorAlert } from "@/app/states";
import { type AdminUser, changeUser, createUser } from "./queries";

const MIN_PASSWORD = 12;

export function NewUserDialog({
	onClose,
	onDone,
}: {
	onClose: () => void;
	onDone: () => void;
}) {
	const [username, setUsername] = useState("");
	const [email, setEmail] = useState("");
	const [displayName, setDisplayName] = useState("");
	const [password, setPassword] = useState("");
	const [admin, setAdmin] = useState(false);
	const [error, setError] = useState<unknown>(null);
	const [saving, setSaving] = useState(false);
	const ready =
		username.trim() !== "" &&
		email.trim() !== "" &&
		password.length >= MIN_PASSWORD;

	const submit = async (event: FormEvent) => {
		event.preventDefault();
		if (!ready) return;
		setSaving(true);
		setError(null);
		try {
			await createUser({
				username: username.trim().toLowerCase(),
				email: email.trim().toLowerCase(),
				...(displayName.trim() && { display_name: displayName.trim() }),
				is_platform_admin: admin,
				password,
			});
			onDone();
			onClose();
		} catch (e) {
			setError(e);
		} finally {
			setSaving(false);
		}
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<form onSubmit={submit} className="grid gap-4">
					<DialogHeader>
						<DialogTitle>New user</DialogTitle>
						<DialogDescription>
							Give them the starting password outside Invana. They choose their
							own at their first sign-in.
						</DialogDescription>
					</DialogHeader>
					<Field>
						<FieldLabel htmlFor="new-username">Username</FieldLabel>
						<Input
							id="new-username"
							value={username}
							autoComplete="off"
							onChange={(e) => setUsername(e.target.value)}
						/>
					</Field>
					<Field>
						<FieldLabel htmlFor="new-email">Email</FieldLabel>
						<Input
							id="new-email"
							type="email"
							value={email}
							autoComplete="off"
							onChange={(e) => setEmail(e.target.value)}
						/>
					</Field>
					<Field>
						<FieldLabel htmlFor="new-display-name">Display name</FieldLabel>
						<Input
							id="new-display-name"
							value={displayName}
							maxLength={80}
							onChange={(e) => setDisplayName(e.target.value)}
						/>
						<FieldDescription>Defaults to the username.</FieldDescription>
					</Field>
					<Field>
						<FieldLabel htmlFor="new-password">Starting password</FieldLabel>
						<PasswordInput
							id="new-password"
							autoComplete="new-password"
							placeholder={`At least ${MIN_PASSWORD} characters`}
							value={password}
							onChange={(e) => setPassword(e.target.value)}
						/>
					</Field>
					<div className="flex items-center gap-2">
						<Checkbox
							id="new-admin"
							checked={admin}
							onCheckedChange={(on) => setAdmin(on === true)}
						/>
						<Label htmlFor="new-admin">Make platform admin</Label>
					</div>
					{error !== null && (
						<ErrorAlert error={error} title="The user wasn't created" />
					)}
					<DialogFooter>
						<Button type="button" variant="ghost" onClick={onClose}>
							Cancel
						</Button>
						<Button type="submit" disabled={!ready || saving}>
							Create user
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

export function PasswordDialog({
	user,
	onClose,
	onDone,
}: {
	user: AdminUser;
	onClose: () => void;
	onDone: () => void;
}) {
	const [password, setPassword] = useState("");
	const [error, setError] = useState<unknown>(null);
	const [saving, setSaving] = useState(false);
	const ready = password.length >= MIN_PASSWORD;

	const submit = async (event: FormEvent) => {
		event.preventDefault();
		if (!ready) return;
		setSaving(true);
		setError(null);
		try {
			await changeUser(user.id, { password });
			onDone();
			onClose();
		} catch (e) {
			setError(e);
		} finally {
			setSaving(false);
		}
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<form onSubmit={submit} className="grid gap-4">
					<DialogHeader>
						<DialogTitle>Set a password for {user.username}</DialogTitle>
						<DialogDescription>
							Their other sessions end, and they must choose their own password
							at their next sign-in. Their API keys keep working.
						</DialogDescription>
					</DialogHeader>
					<Field>
						<FieldLabel htmlFor="set-password">New password</FieldLabel>
						<PasswordInput
							id="set-password"
							autoComplete="new-password"
							placeholder={`At least ${MIN_PASSWORD} characters`}
							value={password}
							onChange={(e) => setPassword(e.target.value)}
						/>
					</Field>
					{error !== null && (
						<ErrorAlert error={error} title="The password wasn't set" />
					)}
					<DialogFooter>
						<Button type="button" variant="ghost" onClick={onClose}>
							Cancel
						</Button>
						<Button type="submit" disabled={!ready || saving}>
							Set password
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
