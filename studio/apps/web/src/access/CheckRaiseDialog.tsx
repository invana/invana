/**
 * Raise a cap (AC-7b), in a modal. A cap is shared by every agent that sends where it is attached, so who
 * gains what comes before the save. The change raises each field, path and tool the cap held back here to
 * what the agent's job gives (a cap limits reading only, so a path goes to Read at most); the engine says
 * who would gain what, with the files a path opens, and who gains nothing and why
 * (`POST /api/policies/{id}/impact`); **Raise** saves it (`PUT /api/policies/{id}`) after a fresh sign-in.
 *
 *     <CheckRaiseDialog cap={policy} check={check} agent={id} alt={choice} onClose={…} />
 */

import {
	Field,
	FieldDescription,
	FieldLabel,
	PasswordInput,
} from "@invana/forms";
import {
	AccessLevelBadge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	ResourceChip,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { Server, TriangleAlert } from "lucide-react";
import { Fragment, type ReactNode, useMemo, useState } from "react";
import type { Check, LlmChoice, Policy } from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { Note } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import {
	type Gain,
	type PolicyIn,
	useImpact,
	useSaveCap,
} from "./checkQueries";
import { ModeBadge } from "./parts";

interface Change {
	tab: "Models" | "Files" | "Tools";
	target: string;
	was: ReactNode;
	will: ReactNode;
}

/** The cap with every row it held back here raised to what the job gives; and those changes, in words. */
function raised(cap: Policy, check: Check) {
	const body: PolicyIn = {
		name: cap.name,
		note: cap.note,
		models: cap.models,
		records: cap.records,
		fields: [...cap.fields],
		paths: [...cap.paths],
		tools: [...cap.tools],
	};
	const changes: Change[] = [];
	for (const f of check.fields.filter((f) => f.limited_by === "cap")) {
		body.fields = [
			...body.fields.filter(
				(x) => !(x.graph === f.graph && x.target === f.target),
			),
			{ graph: f.graph, target: f.target, level: f.job },
		];
		changes.push({
			tab: "Models",
			target: f.target,
			was: <AccessLevelBadge level={f.cap} />,
			will: <AccessLevelBadge level={f.job} />,
		});
	}
	for (const p of check.paths.filter((p) => p.limited_by === "cap")) {
		const access = p.job === "read_write" ? "read" : p.job;
		body.paths = [
			...body.paths.filter(
				(x) => !(x.connection_id === p.connection_id && x.path === p.path),
			),
			{ connection_id: p.connection_id, path: p.path, access },
		];
		changes.push({
			tab: "Files",
			target: p.path,
			was: <AccessLevelBadge level={p.cap} />,
			will: <AccessLevelBadge level={access} />,
		});
	}
	for (const t of check.tools.filter((t) => t.limited_by === "cap")) {
		body.tools = [
			...body.tools.filter(
				(x) => !(x.connection_id === t.connection_id && x.tool === t.tool),
			),
			{ connection_id: t.connection_id, tool: t.tool, mode: "allow" },
		];
		changes.push({
			tab: "Tools",
			target: t.tool,
			was: <ModeBadge mode={t.gets} />,
			will: <ModeBadge mode="allow" />,
		});
	}
	return { body, changes };
}

/** A path gained, in words: its files, and whether it is what the job names or a wider glob gives it; at an MCP
 * server, that its tool calls may follow a read of it. */
function pathWords(p: Gain["paths"][number], kind: Gain["kind"]): string {
	if (kind === "mcp") return `its tool calls may follow a read of ${p.path}`;
	const files =
		p.files == null
			? p.path
			: `${p.files.toLocaleString()}${p.more_files ? "+" : ""} files in ${p.path}`;
	return p.job_path === p.path
		? `${files}: what it needs`
		: `${files}: its job reads ${p.job_path}, so it gains them too`;
}

/** What one agent would gain at one destination, in words; or why it gains nothing. */
function gained(g: Gain, filesOnly: boolean): string {
	if (g.nothing === "job")
		return filesOnly
			? "nothing: its job reads no files"
			: "nothing: its job doesn't reach what this opens";
	const parts = [
		g.fields.length &&
			`${g.fields.join(", ")}${g.more_fields ? ` and ${g.more_fields} more` : ""}`,
		...g.paths.map((p) => pathWords(p, g.kind)),
		g.tools.length && `tools ${g.tools.join(", ")}`,
	].filter(Boolean);
	return parts.join(" · ");
}

export function CheckRaiseDialog({
	cap,
	check,
	agent,
	alt,
	onClose,
	onSendInstead,
}: {
	/** The policy attached as the destination's cap. */
	cap: Policy;
	check: Check;
	/** The agent being checked: another agent that gains at a Cloud destination is the warning. */
	agent: string;
	/** Where the agent could be sent instead, when there is such a place. */
	alt: LlmChoice | undefined;
	onClose: () => void;
	onSendInstead: () => void;
}) {
	const { body, changes } = useMemo(() => raised(cap, check), [cap, check]);
	const filesOnly = changes.every((c) => c.tab === "Files");
	const impact = useImpact(cap.id, body);
	const save = useSaveCap(cap.id);
	const fresh = useFreshSignIn();
	const { user, signIn } = useAuth();
	const [password, setPassword] = useState("");
	const [signInFailed, setSignInFailed] = useState<string | null>(null);
	const [error, setError] = useState<unknown>(null);
	const tabs = [...new Set(changes.map((c) => c.tab))];
	const capped = cap.attached
		.filter((a) => a.kind === "cap")
		.map((a) => a.name);
	// Another agent that would send more to a Cloud destination: the warning names it, what, and where.
	const leaks = (impact.data ?? []).filter(
		(g) => !g.nothing && !g.private && g.agent_id !== agent,
	);

	const raise = async () => {
		setError(null);
		setSignInFailed(null);
		// The password typed here is the fresh sign-in; without one, the engine's ask opens the sign-in dialog.
		if (password && user) {
			const failed = await signIn(user.username, password);
			if (failed) return setSignInFailed(failed);
		}
		try {
			const saved = await fresh.run(() => save.mutateAsync(body));
			if (saved) onClose();
		} catch (e) {
			setError(e);
		}
	};

	return (
		<Dialog open onOpenChange={(next) => !next && onClose()}>
			<DialogContent className="sm:max-w-[820px]">
				<DialogHeader>
					<DialogTitle>Raise {cap.name}?</DialogTitle>
					<DialogDescription>
						{cap.name} caps {capped.join(", ")}.
						{capped.length > 1 &&
							` Raising it raises it for all ${capped.length}.`}
					</DialogDescription>
				</DialogHeader>
				{tabs.map((tab) => (
					<div
						key={tab}
						className="flex flex-col gap-1.5 text-muted-foreground text-sm"
					>
						<span>
							Change in {cap.name} › {tab}
						</span>
						<div className="flex flex-col rounded-control border border-input bg-background text-foreground">
							{changes
								.filter((c) => c.tab === tab)
								.map((c) => (
									<span
										key={c.target}
										className="flex h-8 items-center gap-2 border-b px-2.5 last:border-b-0"
									>
										<span className="font-mono">{c.target}</span>
										<span className="flex-1" />
										{c.was} → {c.will}
									</span>
								))}
						</div>
					</div>
				))}
				<div className="flex flex-col gap-2">
					<div className="flex items-center gap-2">
						<h3 className="font-semibold text-base">Who gains what</h3>
						<span className="text-muted-foreground text-sm">
							a cap is shared
						</span>
					</div>
					{impact.isPending ? (
						<Loading />
					) : impact.isError ? (
						<ErrorAlert error={impact.error} onRetry={() => impact.refetch()} />
					) : (
						<div className="border">
							<Table>
								<TableHeader>
									<TableRow>
										<TableHead>Destination</TableHead>
										<TableHead className="whitespace-nowrap">
											Agents that send there
										</TableHead>
										<TableHead>Gain</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									{impact.data.map((g, i) => (
										<TableRow key={`${g.destination_id}-${g.agent_id}`}>
											<TableCell
												className={
													impact.data[i - 1]?.destination_id ===
													g.destination_id
														? "invisible"
														: undefined
												}
											>
												<ResourceChip
													icon={<Server className="size-3" aria-hidden />}
													name={g.destination}
													kind={
														g.kind === "mcp" ? "MCP server" : "LLM provider"
													}
													tag={{
														label: g.private ? "Private" : "Cloud",
														tone: g.private ? "success" : "warning",
													}}
												/>
											</TableCell>
											<TableCell>
												<span className="whitespace-nowrap font-mono">
													{g.agent}
												</span>
											</TableCell>
											<TableCell
												className={
													g.nothing
														? "text-muted-foreground text-sm"
														: !g.private && g.agent_id !== agent
															? "text-sm text-warning"
															: "text-sm"
												}
											>
												{gained(g, filesOnly)}
											</TableCell>
										</TableRow>
									))}
									{impact.data.length === 0 && (
										<TableRow>
											<TableCell colSpan={3} className="text-muted-foreground">
												Nothing is attached to it yet.
											</TableCell>
										</TableRow>
									)}
								</TableBody>
							</Table>
						</div>
					)}
				</div>
				{leaks.length > 0 && (
					<Note icon={<TriangleAlert className="text-warning" aria-hidden />}>
						{leaks.map((g) => (
							<Fragment key={`${g.agent_id}-${g.destination_id}`}>
								{g.agent} would start sending {gained(g, filesOnly)} to{" "}
								{g.destination}, a Cloud{" "}
								{g.kind === "mcp" ? "MCP server" : "LLM"}.{" "}
							</Fragment>
						))}
						To stop that, take it out of their job first
						{alt ? `, or send this agent to ${alt.connection} instead` : ""}.
					</Note>
				)}
				<Field>
					<FieldLabel htmlFor="raise-password">Your password</FieldLabel>
					<PasswordInput
						id="raise-password"
						autoComplete="current-password"
						value={password}
						onChange={(e) => setPassword(e.target.value)}
					/>
					<FieldDescription>
						Showing a Cloud destination more asks you to sign in again.
					</FieldDescription>
				</Field>
				{signInFailed && (
					<p role="alert" className="text-destructive text-sm">
						{signInFailed}
					</p>
				)}
				{error != null && (
					<ErrorAlert error={error} title={`${cap.name} didn't change`} />
				)}
				<DialogFooter className="sm:justify-start">
					{alt && (
						<Button variant="ghost" onClick={onSendInstead}>
							Send it to {alt.connection} instead
						</Button>
					)}
					<span className="flex-1" />
					<Button variant="outline" onClick={onClose}>
						Cancel
					</Button>
					<Button
						variant="destructive"
						disabled={
							save.isPending || impact.isPending || changes.length === 0
						}
						onClick={raise}
					>
						Raise {cap.name}
					</Button>
				</DialogFooter>
				{fresh.dialog}
			</DialogContent>
		</Dialog>
	);
}
