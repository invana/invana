/**
 * Settings › Profile: what a signed-in user changes about themselves, and their sign-in activity.
 *
 * | Part | Rule |
 * |---|---|
 * | Identity | display name, username and email, all editable; a username or email change asks for the current password, and a new username shows what it keeps (the old name stays reserved and still signs in) before it saves |
 * | Password | the current one, a new one and a confirmation; other sign-ins end, API keys keep working |
 * | API keys | the user's own: create (the key shows once) and revoke |
 * | Sign-in activity | the user's own sign-ins and failed attempts, from the access record, newest first |
 * | Danger zone | Deactivate my account asks in place, for the username; disabled for the last active platform admin, as the engine says |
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
	useRevokeApiKey,
	useSignIns,
	useUpdateProfile,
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
	const update = useUpdateProfile();
	const [name, setName] = useState(user?.display_name ?? "");
	const [username, setUsername] = useState(user?.username ?? "");
	const [email, setEmail] = useState(user?.email ?? "");
	const [password, setPassword] = useState("");
	const [asking, setAsking] = useState(false);
	if (!user) return null;
	const nextUsername = username.trim().toLowerCase();
	const nextEmail = email.trim().toLowerCase();
	const nameChanged = name.trim() !== user.display_name;
	const usernameChanged = nextUsername !== user.username;
	const emailChanged = nextEmail !== user.email;
	const needsPassword = usernameChanged || emailChanged;
	const ready =
		name.trim() !== "" &&
		nextUsername !== "" &&
		nextEmail !== "" &&
		(nameChanged || needsPassword) &&
		(!needsPassword || password !== "");
	const send = () =>
		update.mutate(
			{
				...(nameChanged && { display_name: name.trim() }),
				...(usernameChanged && { username: nextUsername }),
				...(emailChanged && { email: nextEmail }),
				...(needsPassword && { current_password: password }),
			},
			{
				onSuccess: () => setPassword(""),
				onSettled: () => setAsking(false),
			},
		);
	const save = (event: FormEvent) => {
		event.preventDefault();
		if (!ready) return;
		if (usernameChanged && !asking) setAsking(true);
		else send();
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
					<span className="text-muted-foreground">
						@{user.username} · {user.email}
					</span>
				</div>
			</div>
			<form onSubmit={save} className="flex flex-col gap-3">
				<div className="grid grid-cols-3 gap-3">
					<Field>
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
					<Field>
						<FieldLabel htmlFor="username">Username</FieldLabel>
						<Input
							id="username"
							value={username}
							autoComplete="username"
							onChange={(e) => {
								setUsername(e.target.value);
								setAsking(false);
							}}
						/>
						<FieldDescription>
							You sign in with it. One change every 30 days.
						</FieldDescription>
					</Field>
					<Field>
						<FieldLabel htmlFor="email">Email</FieldLabel>
						<Input
							id="email"
							type="email"
							value={email}
							autoComplete="email"
							onChange={(e) => setEmail(e.target.value)}
						/>
						<FieldDescription>Invana sends no mail to it.</FieldDescription>
					</Field>
				</div>
				{needsPassword && (
					<Field className="max-w-xs">
						<FieldLabel htmlFor="identity-password">
							Current password
						</FieldLabel>
						<PasswordInput
							id="identity-password"
							autoComplete="current-password"
							value={password}
							onChange={(e) => setPassword(e.target.value)}
						/>
						<FieldDescription>
							Needed to change your username or email.
						</FieldDescription>
					</Field>
				)}
				{asking && (
					<div role="status" className="flex flex-col gap-1 border p-3">
						<strong>Change your username to {nextUsername}?</strong>
						<span className="text-muted-foreground">
							{user.username} stays reserved for you: nobody else can take it,
							and it still signs you in. Past entries in the access record keep
							the name they were written with. You can change it again after 30
							days.
						</span>
					</div>
				)}
				<div className="flex items-center justify-end gap-2">
					{asking && (
						<Button
							type="button"
							variant="ghost"
							onClick={() => setAsking(false)}
						>
							Cancel
						</Button>
					)}
					<Button type="submit" disabled={!ready || update.isPending}>
						{asking ? "Change username" : "Save"}
					</Button>
				</div>
				{update.error && (
					<ErrorAlert error={update.error} title="Your profile didn't save" />
				)}
			</form>
		</Block>
	);
}

export function Password() {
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
			description="Your keys call Invana as you. A key shows once, when you create it."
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
								stays in the access record, and a platform admin or whoever runs
								this install can bring you back.
							</span>
							{lastAdmin && (
								<span className="text-destructive">
									You are the last active platform admin. Make another person a
									platform admin first.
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
							<li>
								Only a platform admin or whoever runs this install can
								reactivate you.
							</li>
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
				How you appear in Invana, and how you sign in.
			</p>
			<Identity />
			<Password />
			<ApiKeys />
			<SignInActivity />
			<DangerZone />
		</div>
	);
}
