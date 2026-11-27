/**
 * Settings › Profile: what a signed-in user changes about themselves, and their sign-in activity.
 *
 * | Part | Rule |
 * |---|---|
 * | Display name | editable; username, email and role are read-only, an admin changes the email |
 * | Password | the current one, a new one and a confirmation; other sign-ins end, API keys keep working |
 * | API keys | the user's own: create (the key shows once) and revoke |
 * | Sign-in activity | the user's own sign-ins and failed attempts, from the access record, newest first |
 * | Danger zone | Deactivate my account asks in place, for the username; disabled for the last admin, as the engine says |
 */

import {
	Field,
	FieldDescription,
	FieldLabel,
	Input,
	PasswordInput,
} from "@invana/forms";
import {
	Badge,
	Button,
	SectionHeader,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { type FormEvent, useState } from "react";
import { ago } from "@/app/ago";
import { ErrorAlert, Loading } from "@/app/states";
import {
	useApiKeys,
	useChangePassword,
	useCreateApiKey,
	useDeactivate,
	useProfile,
	useRename,
	useRevokeApiKey,
	useSignIns,
} from "./queries";

const MIN_PASSWORD = 12;

function Block({
	title,
	description,
	children,
}: {
	title: string;
	description?: string;
	children: React.ReactNode;
}) {
	return (
		<section className="flex flex-col gap-3">
			<div className="flex flex-col">
				<h3 className="font-semibold">{title}</h3>
				{description && <p className="text-muted-foreground">{description}</p>}
			</div>
			{children}
		</section>
	);
}

function Identity() {
	const { user } = useAuth();
	const rename = useRename();
	const [name, setName] = useState(user?.display_name ?? "");
	if (!user) return null;
	const changed = name.trim() !== user.display_name;
	const save = (event: FormEvent) => {
		event.preventDefault();
		if (changed) rename.mutate(name.trim());
	};
	return (
		<Block title="Identity">
			<div className="flex items-center gap-4 border p-4">
				<span
					aria-hidden
					className="inline-flex size-12 items-center justify-center rounded-full bg-muted font-semibold"
				>
					{user.display_name.trim().slice(0, 2).toUpperCase()}
				</span>
				<div className="flex grow flex-col">
					<strong>{user.display_name}</strong>
					<span className="text-muted-foreground">{user.email}</span>
				</div>
				<Badge variant="soft" tone="info">
					{user.role}
				</Badge>
			</div>
			<form onSubmit={save} className="flex items-end gap-2">
				<Field className="grow">
					<FieldLabel htmlFor="display-name">Display name</FieldLabel>
					<Input
						id="display-name"
						value={name}
						maxLength={80}
						onChange={(e) => setName(e.target.value)}
					/>
					<FieldDescription>
						Shown to others and in the access record.
					</FieldDescription>
				</Field>
				<Button
					type="submit"
					disabled={!changed || !name.trim() || rename.isPending}
				>
					Save
				</Button>
			</form>
			<dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-muted-foreground">
				<dt>Username</dt>
				<dd>{user.username}</dd>
				<dt>Email</dt>
				<dd>{user.email} · ask an admin to change it</dd>
			</dl>
			{rename.error && (
				<ErrorAlert error={rename.error} title="Display name didn't save" />
			)}
		</Block>
	);
}

function Password() {
	const change = useChangePassword();
	const [current, setCurrent] = useState("");
	const [next, setNext] = useState("");
	const [confirm, setConfirm] = useState("");
	const mismatch = confirm !== "" && confirm !== next;
	const ready =
		current !== "" && next.length >= MIN_PASSWORD && next === confirm;
	const submit = (event: FormEvent) => {
		event.preventDefault();
		change.mutate(
			{ current_password: current, new_password: next },
			{
				onSuccess: () => {
					setCurrent("");
					setNext("");
					setConfirm("");
				},
			},
		);
	};
	return (
		<Block
			title="Password"
			description="Changing it signs you out of every other session. Your API keys keep working."
		>
			<form onSubmit={submit} className="flex flex-col gap-3">
				<div className="grid grid-cols-3 gap-3">
					<Field>
						<FieldLabel htmlFor="current-password">Current password</FieldLabel>
						<PasswordInput
							id="current-password"
							autoComplete="current-password"
							value={current}
							onChange={(e) => setCurrent(e.target.value)}
						/>
					</Field>
					<Field>
						<FieldLabel htmlFor="new-password">New password</FieldLabel>
						<PasswordInput
							id="new-password"
							autoComplete="new-password"
							placeholder={`At least ${MIN_PASSWORD} characters`}
							value={next}
							onChange={(e) => setNext(e.target.value)}
						/>
					</Field>
					<Field>
						<FieldLabel htmlFor="confirm-password">Confirm</FieldLabel>
						<PasswordInput
							id="confirm-password"
							autoComplete="new-password"
							value={confirm}
							onChange={(e) => setConfirm(e.target.value)}
						/>
						{mismatch && (
							<FieldDescription>The two don't match.</FieldDescription>
						)}
					</Field>
				</div>
				<div className="flex items-center justify-end gap-3">
					{change.isSuccess && (
						<span role="status" className="text-muted-foreground">
							Password changed.
						</span>
					)}
					<Button
						type="submit"
						variant="outline"
						disabled={!ready || change.isPending}
					>
						Change password
					</Button>
				</div>
				{change.error && (
					<ErrorAlert error={change.error} title="Password didn't change" />
				)}
			</form>
		</Block>
	);
}

function ApiKeys() {
	const keys = useApiKeys();
	const create = useCreateApiKey();
	const revoke = useRevokeApiKey();
	const [name, setName] = useState("");
	const submit = (event: FormEvent) => {
		event.preventDefault();
		create.mutate(name.trim(), { onSuccess: () => setName("") });
	};
	return (
		<Block
			title="API keys"
			description="Your keys call Invana as you, with your role. A key shows once, when you create it."
		>
			<form onSubmit={submit} className="flex items-end gap-2">
				<Field className="grow">
					<FieldLabel htmlFor="key-name">Key name</FieldLabel>
					<Input
						id="key-name"
						value={name}
						maxLength={64}
						placeholder="notebook"
						onChange={(e) => setName(e.target.value)}
					/>
				</Field>
				<Button
					type="submit"
					variant="outline"
					disabled={!name.trim() || create.isPending}
				>
					Create a key
				</Button>
			</form>
			{create.data && (
				<div role="status" className="flex flex-col gap-1 border p-3">
					<span>Copy {create.data.name} now. It won't be shown again.</span>
					<code className="select-all break-all">{create.data.key}</code>
				</div>
			)}
			{keys.isPending && <Loading />}
			{keys.data && keys.data.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Name</TableHead>
							<TableHead>Created</TableHead>
							<TableHead>Last used</TableHead>
							<TableHead />
						</TableRow>
					</TableHeader>
					<TableBody>
						{keys.data.map((k) => (
							<TableRow key={k.id}>
								<TableCell className="font-semibold">{k.name}</TableCell>
								<TableCell className="text-muted-foreground">
									{ago(k.created_at)}
								</TableCell>
								<TableCell className="text-muted-foreground">
									{k.last_used_at ? ago(k.last_used_at) : "Never"}
								</TableCell>
								<TableCell>
									<Button
										variant="ghost"
										size="sm"
										aria-label={`Revoke ${k.name}`}
										onClick={() => revoke.mutate(k.id)}
									>
										Revoke
									</Button>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
			{keys.data?.length === 0 && (
				<p className="text-muted-foreground">You have no API keys.</p>
			)}
			{(keys.error || create.error || revoke.error) && (
				<ErrorAlert
					error={keys.error ?? create.error ?? revoke.error}
					title="API keys didn't update"
				/>
			)}
		</Block>
	);
}

const SIGN_INS_PAGE = 10;

function SignInActivity() {
	const [limit, setLimit] = useState(SIGN_INS_PAGE);
	const found = useSignIns(limit);
	return (
		<Block
			title="Sign-in activity"
			description="Your sign-ins and the failed attempts that used your username. If one isn't you, change your password."
		>
			{found.isPending && <Loading />}
			{found.error && (
				<ErrorAlert error={found.error} title="Sign-ins didn't load" />
			)}
			{found.data && (
				<>
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>When</TableHead>
								<TableHead>Result</TableHead>
								<TableHead>Address</TableHead>
								<TableHead>Client</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{found.data.sign_ins.map((s) => (
								<TableRow key={s.id}>
									<TableCell>{ago(s.occurred_at)}</TableCell>
									<TableCell>
										<Badge
											variant="soft"
											tone={s.outcome === "allowed" ? "success" : "warning"}
										>
											{s.outcome === "allowed" ? "Signed in" : "Failed"}
										</Badge>
									</TableCell>
									<TableCell className="text-muted-foreground">
										{s.ip ?? "–"}
									</TableCell>
									<TableCell
										className="max-w-64 truncate text-muted-foreground"
										title={s.user_agent ?? undefined}
									>
										{s.user_agent ?? "–"}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
					{found.data.total > limit && (
						<Button
							variant="ghost"
							size="sm"
							className="self-start"
							onClick={() => setLimit(limit + SIGN_INS_PAGE)}
						>
							Show more ({found.data.total - limit} older)
						</Button>
					)}
				</>
			)}
		</Block>
	);
}

function DangerZone() {
	const { user, signOut } = useAuth();
	const deactivate = useDeactivate();
	const lastAdmin = useProfile().data?.last_admin ?? false;
	const [asking, setAsking] = useState(false);
	const [typed, setTyped] = useState("");
	if (!user) return null;
	const confirm = () =>
		deactivate.mutate(user.username, { onSuccess: () => void signOut() });

	return (
		<section className="flex flex-col gap-3">
			<h3 className="font-semibold text-destructive">Danger zone</h3>
			<div className="flex flex-col gap-3 border border-destructive p-4">
				{!asking ? (
					<div className="flex items-center gap-4">
						<div className="flex grow flex-col">
							<strong>Deactivate my account</strong>
							<span className="text-muted-foreground">
								You are signed out and your API keys stop working. Your history
								stays in the access record, and an admin can bring you back.
							</span>
							{lastAdmin && (
								<span className="text-destructive">
									You are the last active admin. Make another person an admin
									first.
								</span>
							)}
						</div>
						<Button
							variant="outline"
							className="text-destructive"
							disabled={lastAdmin}
							onClick={() => setAsking(true)}
						>
							Deactivate my account
						</Button>
					</div>
				) : (
					<>
						<strong>Deactivate my account?</strong>
						<ul className="list-disc pl-5 text-muted-foreground">
							<li>You are signed out everywhere, right now.</li>
							<li>Your API keys are revoked and do not come back.</li>
							<li>
								Your history and the access record keep your name; nothing is
								erased.
							</li>
							<li>Only an admin can reactivate you.</li>
						</ul>
						<Field>
							<FieldLabel htmlFor="confirm-username">
								Type {user.username} to confirm
							</FieldLabel>
							<Input
								id="confirm-username"
								value={typed}
								autoComplete="off"
								onChange={(e) => setTyped(e.target.value)}
							/>
						</Field>
						{deactivate.error && (
							<ErrorAlert
								error={deactivate.error}
								title="Your account wasn't deactivated"
							/>
						)}
						<div className="flex justify-end gap-2">
							<Button
								variant="ghost"
								onClick={() => {
									setAsking(false);
									setTyped("");
									deactivate.reset();
								}}
							>
								Cancel
							</Button>
							<Button
								variant="outline"
								className="border-destructive text-destructive"
								disabled={typed !== user.username || deactivate.isPending}
								onClick={confirm}
							>
								Deactivate account
							</Button>
						</div>
					</>
				)}
			</div>
		</section>
	);
}

export function ProfileSection() {
	return (
		<div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
			<SectionHeader title="Profile" />
			<p className="text-muted-foreground">
				How you appear in Invana. Your email and role are set by an admin.
			</p>
			<Identity />
			<Password />
			<ApiKeys />
			<SignInActivity />
			<DangerZone />
		</div>
	);
}
