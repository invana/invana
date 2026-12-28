/**
 * Raise a cap, in a modal. A cap is shared by every agent that sends where it is attached, so who gains what
 * comes before the save: every destination the cap is on, each agent that can still send there, what it gains
 * or why it gains nothing (`POST /api/policies/{id}/impact`).
 *
 * **Raise** needs that list in view, and saves it (`PUT /api/policies/{id}?seen=`) after a fresh sign-in when
 * the engine says one is due. When who gains has changed meanwhile, nothing is saved: the new list is shown,
 * what is new in it marked, and Raise waits for the person again.
 *
 *     <CheckRaiseDialog cap={policy} change={check.raise} agent={agent} alt={choice} onClose={…} onSendInstead={…} />
 */

import {
	Field,
	FieldDescription,
	FieldLabel,
	PasswordInput,
} from "@invana/forms";
import {
	accessRung,
	Button,
	Dialog,
	DialogBody,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { useQueryClient } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import {
	type ReactNode,
	useCallback,
	useEffect,
	useMemo,
	useState,
} from "react";
import {
	type Agent,
	agentKeys,
	type LlmChoice,
	type Policy,
	ProblemError,
	useAgents,
} from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { Note } from "@/app/pageParts";
import { ErrorAlert } from "@/app/states";
import { useConnections } from "@/connections/queries";
import { useSaveCap } from "./checkQueries";
import { AgentChip, DestinationChip } from "./parts";
import { type Gain, useImpact } from "./queries";
import {
	blockedWords,
	type Change,
	changesSince,
	gainsNothing,
	gainWords,
	heldWords,
	isFresh,
	list,
	marks,
	notGained,
	places,
	raisedCap,
	reachWords,
	shortField,
	warning,
} from "./raising";

/** One row of the change, as the editor's own row reads: `cases/** None → Read`. */
function Changed({
	target,
	children,
}: {
	target: string;
	children: ReactNode;
}) {
	return (
		<div className="flex min-h-8 flex-wrap items-center gap-x-2 rounded-control border border-input bg-background px-2.5 py-1 text-foreground">
			<span className="break-all font-mono">{target}</span>
			<span>{children}</span>
		</div>
	);
}

function Part({ title, children }: { title: string; children: ReactNode }) {
	return (
		<div className="flex flex-col gap-1.5 text-muted-foreground text-sm">
			<span>{title}</span>
			{children}
		</div>
	);
}

/** How many of the fields held where they are get named; the rest are counted. */
const KEPT_SHOWN = 6;

export function CheckRaiseDialog({
	cap,
	change,
	agent,
	alt,
	onClose,
	onSendInstead,
}: {
	/** The policy raised. */
	cap: Policy;
	/** What is raised in it, and its None paths that stay. */
	change: Change;
	/** The agent it is raised for: what it gains is what it needs; another's at a Cloud destination is the warning. */
	agent: Agent;
	/** Where the agent could be sent instead, when there is such a place. */
	alt: LlmChoice | undefined;
	onClose: () => void;
	onSendInstead: () => void;
}) {
	const {
		fields = [],
		paths = [],
		closed = [],
		kept = [],
		blocked = [],
	} = change;
	const body = useMemo(() => raisedCap(cap, change), [cap, change]);
	// The check says which version of the cap its refusals were read against; no list is asked for until they agree.
	const agree = change.version === cap.version;
	const impact = useImpact(cap.id, body, {
		version: cap.version,
		enabled: agree,
	});
	const save = useSaveCap(cap.id);
	const fresh = useFreshSignIn();
	const queries = useQueryClient();
	const agents = useAgents();
	const stores = useConnections();
	const { user, signIn } = useAuth();
	const [password, setPassword] = useState("");
	const [signInFailed, setSignInFailed] = useState<string | null>(null);
	const [error, setError] = useState<unknown>(null);
	/** The list Raise was pressed on, once who gains turned out to have changed. */
	const [older, setOlder] = useState<Gain[] | null>(null);
	const [raising, setRaising] = useState(false);

	/** The cap moved on since this page loaded it: the engine refused the version, or the two reads disagree. */
	const stale =
		!agree ||
		(impact.error instanceof ProblemError &&
			impact.error.code === "policy.gains_changed");
	const versions = `${cap.version} ${change.version}`;
	/** The versions already read again for, so each is read again once. */
	const [tried, setTried] = useState<string | null>(null);
	const [rereading, setRereading] = useState(false);
	const reread = useCallback(async () => {
		setRereading(true);
		// Not the list itself: asked again with the old version it is refused again, without end.
		await Promise.all([
			queries.invalidateQueries({
				queryKey: ["policies"],
				predicate: (q) => q.queryKey[1] !== "impact",
			}),
			queries.invalidateQueries({ queryKey: agentKeys.all }),
		]);
		setRereading(false);
	}, [queries]);
	useEffect(() => {
		if (!stale || tried === versions) return;
		setTried(versions);
		void reread();
	}, [stale, tried, versions, reread]);

	/** Read again, and still not in agreement: said, with a Retry. */
	const stuck = stale && tried === versions && !rereading;
	const failed = stuck || (!stale && impact.isError);
	const loading = !failed && (stale || impact.isFetching);
	const seen = failed || loading ? undefined : impact.data;
	const retry = () => (stale ? reread() : impact.refetch());
	const gains = seen?.gains ?? [];
	const since = older && seen ? changesSince(older, gains) : null;
	const cloud = warning(gains, agent.id);
	const counted = gains.flatMap((g) => g.paths);
	const store = (id: string) =>
		stores.data?.find((c) => c.id === id)?.name ?? "The file store";
	const uncounted = [
		...new Set(
			counted.filter((p) => p.files == null).map((p) => p.connection_id),
		),
	].map(store);
	const partial = [
		...new Set(counted.filter((p) => p.more_files).map((p) => p.connection_id)),
	].map(store);
	const jobs = [
		...new Set(
			cloud?.rows.map(
				(g) =>
					agents.data?.find((a) => a.id === g.agent_id)?.job?.name ?? "its job",
			),
		),
	];
	const nothing = fields.length + paths.length === 0;

	const raise = async () => {
		if (!seen) return;
		setError(null);
		setSignInFailed(null);
		setRaising(true);
		try {
			// The password typed here is the fresh sign-in; without one, the engine's ask opens the sign-in dialog.
			if (password && user) {
				const failed = await signIn(user.username, password);
				if (failed) return setSignInFailed(failed);
				setPassword("");
			}
			const saved = await fresh.run(() =>
				save.mutateAsync({ body, seen: seen.seen }),
			);
			if (saved) onClose();
		} catch (e) {
			if (e instanceof ProblemError && e.code === "policy.gains_changed") {
				setOlder(seen.gains);
				await Promise.all([
					queries.invalidateQueries({ queryKey: ["policies"] }),
					queries.invalidateQueries({ queryKey: agentKeys.all }),
				]);
			} else setError(e);
		} finally {
			setRaising(false);
		}
	};

	return (
		<Dialog open onOpenChange={(next) => !next && onClose()}>
			<DialogContent className="sm:max-w-[820px]">
				<DialogHeader>
					<DialogTitle>Raise {cap.name}?</DialogTitle>
					<DialogDescription>{reachWords(cap)}</DialogDescription>
				</DialogHeader>
				<DialogBody className="flex flex-col gap-3.5">
					{tried && !stale && !since && (
						<div role="status">
							<Note
								icon={<TriangleAlert className="text-warning" aria-hidden />}
							>
								{cap.name} had changed since this page loaded it. This is it as
								it stands now.
							</Note>
						</div>
					)}
					{since && (
						<div role="alert">
							<Note
								icon={<TriangleAlert className="text-warning" aria-hidden />}
							>
								<span className="text-foreground">
									Who gains has changed since you looked, so nothing was raised.
								</span>{" "}
								{since.words.join(" ")} Raise {cap.name} again to confirm this
								list.
							</Note>
						</div>
					)}
					{fields.length > 0 && (
						<Part title={`Change in ${cap.name} › Models`}>
							{fields.map((f) => (
								<Changed
									key={`${f.graph} ${f.target}`}
									target={shortField(f.target)}
								>
									{accessRung(f.was)?.label} → {accessRung(f.level)?.label}
								</Changed>
							))}
						</Part>
					)}
					{kept.length + blocked.length > 0 && (
						<Part title={`Stays as it is in ${cap.name} › Models`}>
							{kept.slice(0, KEPT_SHOWN).map((k) => (
								<Changed
									key={`${k.graph} ${k.target}`}
									target={shortField(k.target)}
								>
									{accessRung(k.level)?.label}
								</Changed>
							))}
							{kept.length > 0 && (
								<span>
									{kept.length > KEPT_SHOWN &&
										`And ${kept.length - KEPT_SHOWN} more. `}
									Rules in {cap.name} would move{" "}
									{kept.length > 1 ? "these" : "this"} too, so{" "}
									{kept.length > 1 ? "they are" : "it is"} held where{" "}
									{kept.length > 1 ? "they are" : "it is"}.
								</span>
							)}
							{blocked.map((b) => (
								<span key={`${b.graph} ${b.target}`}>{blockedWords(b)}</span>
							))}
						</Part>
					)}
					{paths.length > 0 && (
						<Part title={`Change in ${cap.name} › Files`}>
							{paths.map((p) => (
								<Changed key={`${p.connection_id} ${p.path}`} target={p.path}>
									None → Read
								</Changed>
							))}
						</Part>
					)}
					{closed.length > 0 && (
						<Part title={`Stays closed in ${cap.name} › Files`}>
							{closed.map((p) => (
								<Changed key={`${p.connection_id} ${p.path}`} target={p.path}>
									None
								</Changed>
							))}
							<span>
								None always wins, so raising does not open{" "}
								{closed.length > 1 ? "them" : "it"}.
							</span>
						</Part>
					)}
					{nothing && (
						<Note icon={<TriangleAlert className="text-warning" aria-hidden />}>
							There is nothing left to raise in {cap.name}.
						</Note>
					)}
					<div className="flex flex-col gap-2">
						<div className="flex items-center gap-2">
							<h3 className="font-semibold text-base">Who gains what</h3>
							<span className="text-muted-foreground text-sm">
								a cap is shared
							</span>
						</div>
						{loading ? (
							<div role="status">
								<Note icon={<Spinner />}>Loading who gains what…</Note>
							</div>
						) : failed ? (
							<div role="alert">
								<Note
									icon={
										<TriangleAlert className="text-destructive" aria-hidden />
									}
								>
									Who gains what could not be loaded, so {cap.name} can't be
									raised. Nothing has changed.
								</Note>
							</div>
						) : (
							<Gains
								cap={cap}
								gains={gains}
								checked={agent.id}
								fresh={since?.fresh}
								movedTo={(id) =>
									agents.data?.find((a) => a.id === id)?.connection
								}
							/>
						)}
					</div>
					{(uncounted.length > 0 || partial.length > 0 || cloud) && (
						<Note icon={<TriangleAlert className="text-warning" aria-hidden />}>
							{uncounted.length > 0 && (
								<span className="text-foreground">
									{list(uncounted)} could not be listed, so the files each agent
									gains could not be counted.{" "}
								</span>
							)}
							{partial.length > 0 && (
								<span className="text-foreground">
									{list(partial)} {partial.length > 1 ? "hold" : "holds"} more
									files than were listed, so there may be more than these.{" "}
								</span>
							)}
							{(uncounted.length > 0 || partial.length > 0) &&
								`You can still raise ${cap.name}. `}
							{cloud &&
								`${cloud.words} To stop that, take ${cloud.rows.every((g) => !g.fields.length) ? "these files" : "this"} out of ${jobs.length > 1 ? "their jobs" : jobs[0]} first${alt ? `, or send ${agent.name} to ${alt.connection} instead` : ""}.`}
						</Note>
					)}
					{seen &&
						(seen.fresh ? (
							<Field>
								<FieldLabel htmlFor="raise-password">Your password</FieldLabel>
								<PasswordInput
									id="raise-password"
									autoComplete="current-password"
									value={password}
									onChange={(e) => setPassword(e.target.value)}
								/>
								<FieldDescription>
									Raising a cap asks you to sign in again when your last sign-in
									was over 5 minutes ago
								</FieldDescription>
							</Field>
						) : (
							<p className="text-muted-foreground text-sm">
								You signed in within the last 5 minutes, so no fresh sign-in.
							</p>
						))}
					{signInFailed && (
						<p role="alert" className="text-destructive text-sm">
							{signInFailed}
						</p>
					)}
					{error != null && (
						<ErrorAlert error={error} title={`${cap.name} didn't change`} />
					)}
				</DialogBody>
				<DialogFooter className="sm:justify-start">
					{alt && !failed && (
						<Button variant="ghost" onClick={onSendInstead}>
							Send it to {alt.connection} instead
						</Button>
					)}
					<span className="flex-1" />
					<Button variant="ghost" onClick={onClose}>
						Cancel
					</Button>
					{failed ? (
						<Button variant="outline" onClick={retry}>
							Retry
						</Button>
					) : (
						<Button
							variant="destructive"
							disabled={!seen || raising || nothing}
							onClick={raise}
						>
							Raise {cap.name}
						</Button>
					)}
				</DialogFooter>
				{fresh.dialog}
			</DialogContent>
		</Dialog>
	);
}

/** Every destination the cap is on, each agent that can still send there, and what it gains or why it gains nothing. */
function Gains({
	cap,
	gains,
	checked,
	fresh,
	movedTo,
}: {
	cap: Policy;
	gains: Gain[];
	checked: string;
	/** The rows that are new since the person looked. */
	fresh?: Set<string>;
	/** The LLM provider an agent sends to by now. */
	movedTo: (agent: string) => string | null | undefined;
}) {
	return (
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
				{places(cap, gains, checked).map((at) => {
					const chip = (
						<DestinationChip
							name={at.name}
							kind={at.kind}
							isPrivate={at.isPrivate}
						/>
					);
					if (!at.rows.length)
						return (
							<TableRow key={at.id}>
								<TableCell>{chip}</TableCell>
								<TableCell className="text-muted-foreground text-sm">
									no agent sends there
								</TableCell>
								<TableCell className="text-muted-foreground text-sm">
									nothing until one does
								</TableCell>
							</TableRow>
						);
					return at.rows.map((g, i) => {
						const none = gainsNothing(g);
						const under = [
							...marks(g, cap.name, movedTo(g.agent_id)),
							...(fresh && isFresh(fresh, g) ? ["new since you looked"] : []),
						];
						return (
							<TableRow key={`${at.id} ${g.agent_id}`}>
								<TableCell>
									{i === 0 ? chip : <span className="sr-only">{at.name}</span>}
								</TableCell>
								<TableCell>
									<AgentChip name={g.agent} />
									{under.length > 0 && (
										<span className="block max-w-56 whitespace-normal pl-[18px] text-muted-foreground text-xs">
											{under.join("; ")}
										</span>
									)}
								</TableCell>
								<TableCell className="whitespace-normal">
									<span
										className={
											none
												? "text-muted-foreground text-sm"
												: g.agent_id === checked
													? undefined
													: "text-warning"
										}
									>
										{none
											? `nothing: ${heldWords(g) || "it gets this already"}`
											: gainWords(g, { checked: g.agent_id === checked })}
									</span>
									{notGained(g).map((line) => (
										<span
											key={line}
											className="block text-muted-foreground text-sm"
										>
											{line}
										</span>
									))}
								</TableCell>
							</TableRow>
						);
					});
				})}
			</TableBody>
		</Table>
	);
}
