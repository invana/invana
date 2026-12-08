/**
 * Settings › Profile: what a signed-in user changes about themselves, and their sign-in activity.
 *
 * | Part | Rule |
 * |---|---|
 * | Identity | display name, username and email, all editable; a username or email change asks for the current password, and a new username shows what it keeps (the old name stays reserved and still signs in) before it saves |
 * | Password | the current one, a new one and a confirmation; other sign-ins end, API keys keep working |
 * | API keys | the user's own: create (the key shows once), pick the agent each acts as over MCP (**Acts as**), and revoke; the `/mcp` address to paste into a client |
 * | Sign-in activity | the user's own sign-ins and failed attempts, from the access record, newest first |
 * | Danger zone | Deactivate my account asks in place, for the username; an extension may refuse it, and its reason shows |
 */

import { AlertBlock } from "@invana/blocks";
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	useForm,
} from "@invana/forms";
import {
	Badge,
	Button,
	ConfirmDeleteInline,
	SectionHeader,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { useEffect, useState } from "react";
import { useAgents } from "@/agents/queries";
import { ago } from "@/app/ago";
import { problemAlert } from "@/app/problems";
import { baseUrl } from "@/app/session";
import { ErrorAlert, Loading } from "@/app/states";
import {
	useActAs,
	useApiKeys,
	useChangePassword,
	useCreateApiKey,
	useDeactivate,
	useRevokeApiKey,
	useSignIns,
	useUpdateProfile,
} from "./queries";

const MIN_PASSWORD = 12;
const NO_AGENT = "none";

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
	const [asking, setAsking] = useState(false);
	const form = useForm<FieldValues>({
		defaultValues: {
			identity: {
				displayName: user?.display_name ?? "",
				username: user?.username ?? "",
				email: user?.email ?? "",
				password: "",
			},
		},
	});
	const { displayName, username, email, password } = form.watch(
		"identity",
	) as Record<"displayName" | "username" | "email" | "password", string>;
	// A new username is asked about again: the confirmation belongs to the name it was shown for.
	useEffect(() => {
		if (username !== undefined) setAsking(false);
	}, [username]);
	if (!user) return null;
	const nextUsername = username.trim().toLowerCase();
	const nextEmail = email.trim().toLowerCase();
	const nameChanged = displayName.trim() !== user.display_name;
	const usernameChanged = nextUsername !== user.username;
	const emailChanged = nextEmail !== user.email;
	const needsPassword = usernameChanged || emailChanged;
	const ready =
		displayName.trim() !== "" &&
		nextUsername !== "" &&
		nextEmail !== "" &&
		(nameChanged || needsPassword) &&
		(!needsPassword || password !== "");
	const fields: FieldConfig[] = [
		{
			name: "displayName",
			type: "text",
			label: "Display name",
			description: "Shown to others and in the access record.",
			rules: { maxLength: { value: 80, message: "At most 80 characters." } },
		},
		{
			name: "username",
			type: "text",
			label: "Username",
			description: "You sign in with it. One change every 30 days.",
			autoComplete: "username",
		},
		{
			name: "email",
			type: "text",
			label: "Email",
			description: "Invana sends no mail to it.",
			autoComplete: "email",
		},
		...(needsPassword
			? ([
					{
						name: "password",
						type: "password",
						label: "Current password",
						description: "Needed to change your username or email.",
						autoComplete: "current-password",
					},
				] satisfies FieldConfig[])
			: []),
	];
	const send = () =>
		update.mutate(
			{
				...(nameChanged && { display_name: displayName.trim() }),
				...(usernameChanged && { username: nextUsername }),
				...(emailChanged && { email: nextEmail }),
				...(needsPassword && { current_password: password }),
			},
			{
				onSuccess: () => form.setValue("identity.password", ""),
				onSettled: () => setAsking(false),
			},
		);
	const save = form.handleSubmit(() => {
		if (!ready) return;
		if (usernameChanged && !asking) setAsking(true);
		else send();
	});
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
			<Form {...form}>
				<form onSubmit={save}>
					<FieldGroup>
						<FormField.ObjectField
							control={form.control}
							name="identity"
							fields={fields}
							labelPosition="top"
							columns={3}
						/>
						{asking && (
							<div role="status" className="flex flex-col gap-1 border p-3">
								<strong>Change your username to {nextUsername}?</strong>
								<span className="text-muted-foreground">
									{user.username} stays reserved for you: nobody else can take
									it, and it still signs you in. Past entries in the access
									record keep the name they were written with. You can change it
									again after 30 days.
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
							<ErrorAlert
								error={update.error}
								title="Your profile didn't save"
							/>
						)}
					</FieldGroup>
				</form>
			</Form>
		</Block>
	);
}

export function Password({ columns = 3 }: { columns?: number }) {
	const change = useChangePassword();
	const form = useForm<FieldValues>({
		mode: "onChange",
		defaultValues: { password: { current: "", next: "", confirm: "" } },
	});
	const { current, next, confirm } = form.watch("password") as Record<
		"current" | "next" | "confirm",
		string
	>;
	const ready =
		current !== "" && next.length >= MIN_PASSWORD && next === confirm;
	const fields: FieldConfig[] = [
		{
			name: "current",
			type: "password",
			label: "Current password",
			autoComplete: "current-password",
		},
		{
			name: "next",
			type: "password",
			label: "New password",
			placeholder: `At least ${MIN_PASSWORD} characters`,
			autoComplete: "new-password",
		},
		{
			name: "confirm",
			type: "password",
			label: "Confirm",
			autoComplete: "new-password",
			rules: { validate: (v) => v === next || "The two don't match." },
		},
	];
	const submit = form.handleSubmit(() =>
		change.mutate(
			{ current_password: current, new_password: next },
			{ onSuccess: () => form.reset() },
		),
	);
	return (
		<Block
			title="Password"
			description="Changing it signs you out of every other session. Your API keys keep working."
		>
			<Form {...form}>
				<form onSubmit={submit}>
					<FieldGroup>
						<FormField.ObjectField
							control={form.control}
							name="password"
							fields={fields}
							labelPosition="top"
							columns={columns}
						/>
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
					</FieldGroup>
				</form>
			</Form>
		</Block>
	);
}

function ApiKeys() {
	const keys = useApiKeys();
	const create = useCreateApiKey();
	const revoke = useRevokeApiKey();
	const actAs = useActAs();
	const agents = useAgents();
	const [revoking, setRevoking] = useState<{ id: string; name: string } | null>(
		null,
	);
	const form = useForm<FieldValues>({
		defaultValues: { key: { name: "" } },
	});
	const name = (form.watch("key.name") as string) ?? "";
	const submit = form.handleSubmit(() =>
		create.mutate(name.trim(), { onSuccess: () => form.reset() }),
	);
	return (
		<Block
			title="API keys"
			description="Your keys call Invana as you. A key shows once, when you create it. An MCP client signs in with a key that acts as one of your agents, under its job."
		>
			<p className="text-muted-foreground">
				MCP address: <code className="select-all">{`${baseUrl}/mcp`}</code>
			</p>
			<Form {...form}>
				<form onSubmit={submit}>
					<FieldGroup>
						<FormField.ObjectField
							control={form.control}
							name="key"
							fields={[
								{
									name: "name",
									type: "text",
									label: "Key name",
									placeholder: "notebook",
									rules: {
										maxLength: { value: 64, message: "At most 64 characters." },
									},
								},
							]}
							labelPosition="top"
							columns={1}
						/>
						<Button
							type="submit"
							variant="outline"
							disabled={!name.trim() || create.isPending}
						>
							Create a key
						</Button>
					</FieldGroup>
				</form>
			</Form>
			{create.data && (
				<div role="status" className="flex flex-col gap-1 border p-3">
					<span>Copy {create.data.name} now. It won't be shown again.</span>
					<code className="select-all break-all">{create.data.key}</code>
				</div>
			)}
			{keys.isPending && <Loading />}
			{(keys.data ?? [])
				.filter((k) => !k.agent_id)
				.map((k) => (
					<AlertBlock
						key={k.id}
						// A key for the API alone needs no agent, so this is a warning here; an MCP client with it is refused.
						spec={{
							...problemAlert({
								code: "mcp.no_agent",
								detail: `${k.name} acts as no agent, so an MCP client signing in with it is refused.`,
							}),
							tone: "warning",
						}}
						onAction={() => document.getElementById(`acts-as-${k.id}`)?.focus()}
					/>
				))}
			{keys.data && keys.data.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Name</TableHead>
							<TableHead>Acts as</TableHead>
							<TableHead>Created</TableHead>
							<TableHead>Last used</TableHead>
							<TableHead />
						</TableRow>
					</TableHeader>
					<TableBody>
						{keys.data.map((k) => (
							<TableRow key={k.id}>
								<TableCell className="font-semibold">{k.name}</TableCell>
								<TableCell>
									<Select
										value={k.agent_id ?? NO_AGENT}
										disabled={!agents.data || actAs.isPending}
										onValueChange={(v) =>
											actAs.mutate({
												id: k.id,
												agentId: v === NO_AGENT ? null : v,
											})
										}
									>
										<SelectTrigger
											id={`acts-as-${k.id}`}
											aria-label={`${k.name} acts as`}
											className="h-7 w-auto gap-1.5"
										>
											<SelectValue placeholder="No agent" />
										</SelectTrigger>
										<SelectContent>
											<SelectItem value={NO_AGENT}>No agent</SelectItem>
											{agents.data?.map((a) => (
												<SelectItem key={a.id} value={a.id}>
													{a.name}
												</SelectItem>
											))}
										</SelectContent>
									</Select>
								</TableCell>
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
										onClick={() => {
											revoke.reset();
											setRevoking(k);
										}}
									>
										Revoke
									</Button>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
			{revoking && (
				<ConfirmDeleteInline
					title={`Revoke ${revoking.name}?`}
					description="Anything that signs in with this key stops working at once."
					label="Revoke"
					pending={revoke.isPending}
					onCancel={() => setRevoking(null)}
					onConfirm={() =>
						revoke.mutate(revoking.id, {
							onSuccess: () => setRevoking(null),
						})
					}
				/>
			)}
			{keys.data?.length === 0 && (
				<p className="text-muted-foreground">You have no API keys.</p>
			)}
			{(keys.error || create.error || revoke.error || actAs.error) && (
				<ErrorAlert
					error={keys.error ?? create.error ?? revoke.error ?? actAs.error}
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
	const [asking, setAsking] = useState(false);
	const form = useForm<FieldValues>({
		defaultValues: { deactivate: { confirm: "" } },
	});
	const typed = (form.watch("deactivate.confirm") as string) ?? "";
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
								stays in the access record, and whoever runs this install can
								bring you back.
							</span>
						</div>
						<Button
							variant="outline"
							className="text-destructive"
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
							<li>Only whoever runs this install can reactivate you.</li>
						</ul>
						<Form {...form}>
							<FormField.ObjectField
								control={form.control}
								name="deactivate"
								fields={[
									{
										name: "confirm",
										type: "text",
										label: `Type ${user.username} to confirm`,
										autoComplete: "off",
									},
								]}
								labelPosition="top"
								columns={1}
							/>
						</Form>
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
									form.reset();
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
