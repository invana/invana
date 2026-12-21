/**
 * Settings › Conversations: the person's own conversations with the assistant,
 * in every Graph, as the engine counts them. A row opens into its trace (the
 * kit's Gantt, on the conversation's clock); a tool call opens in the right
 * sheet. Only the person reads them.
 *
 * **Open failures**, **Open all** and **Collapse all** act on every open row; a
 * Turn folds from its own chevron.
 */

import {
	Badge,
	Button,
	ConfirmDeleteInline,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	EmptyState,
	type ExpandedKeys,
	Gantt,
	Legend,
	LegendItem,
	MultiFilterChip,
	SearchInput,
	SectionHeader,
	SegmentedControl,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import {
	ChevronDown,
	ChevronRight,
	MessageSquare,
	MoreHorizontal,
	Trash2,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { ago } from "@/app/ago";
import { useProblemWords } from "@/app/Disconnected";
import { ErrorAlert, Loading } from "@/app/states";
import { keptLine, useAssistantPreferences } from "@/assistant/preferences";
import { stopRun, useAssistantSession } from "@/assistant/queries";
import { modelPaths } from "@/model/paths";
import { useSettingsRoute } from "@/settings/route";
import { CallSheet } from "./CallSheet";
import { count, tokens, took } from "./format";
import {
	type ConversationFilters,
	PAGE_SIZE,
	useConversations,
	useDeleteConversation,
} from "./queries";
import { TRACE_PALETTE, traceOf } from "./trace";

type Summary = NonNullable<
	ReturnType<typeof useConversations>["data"]
>["sessions"][number];
type Mode = "all" | "failures" | "none";

const STATES = [
	{ value: "", label: "Any" },
	{ value: "answered", label: "Answered" },
	{ value: "stopped", label: "Stopped" },
	{ value: "running", label: "Running" },
];

/** `header`: off when Settings › Activity draws the one header above its switch. */
export function ConversationsSection({ header = true }: { header?: boolean }) {
	const words = useProblemWords();
	const [filters, setFilters] = useState<ConversationFilters>({
		q: "",
		graph: "",
		llm: "",
		state: "",
		failed: false,
		page: 0,
	});
	const settings = useSettingsRoute();
	// `?settings=conversations/<id>/t<turn>.<step>`: a call opened from Tool calls.
	const [run, call] = settings.path;
	const [open, setOpen] = useState<Record<string, boolean>>(
		run ? { [run]: true } : {},
	);
	const [mode, setMode] = useState<Mode>("all");
	const [folds, setFolds] = useState<Record<string, ExpandedKeys>>({});
	const [picked, setPicked] = useState<{ id: string; key: string } | null>(
		run && call ? { id: run, key: call } : null,
	);
	const [confirming, setConfirming] = useState<string | null>(null);
	const list = useConversations(filters);
	const prefs = useAssistantPreferences();
	const remove = useDeleteConversation();
	const set = (patch: Partial<ConversationFilters>) =>
		setFilters((f) => ({ ...f, page: 0, ...patch }));
	const rows = list.data?.sessions ?? [];
	const total = list.data?.total ?? 0;
	const filtered =
		filters.q !== "" ||
		filters.graph !== "" ||
		filters.llm !== "" ||
		filters.state !== "" ||
		filters.failed;
	const clear = () =>
		set({ q: "", graph: "", llm: "", state: "", failed: false });

	const openWith = (next: Mode, pick: (s: Summary) => boolean) => {
		setMode(next);
		setFolds({});
		setOpen(Object.fromEntries(rows.filter(pick).map((s) => [s.id, true])));
	};

	return (
		<div className="space-y-4">
			{header && <SectionHeader title="Conversations" />}
			<p className="text-muted-foreground">
				Your conversations with the assistant, in every Graph. Open one to see
				its tool calls on a timeline. Only you can read them.
				{prefs.data && (
					<>
						{" "}
						{keptLine(prefs.data.keep_days.value)}{" "}
						<Button
							variant="link"
							size="xs"
							onClick={() => settings.go("assistant")}
						>
							Change in Settings › Assistant
						</Button>
					</>
				)}
			</p>

			<div className="flex flex-wrap items-center gap-2">
				<SearchInput
					className="w-60"
					inputSize="sm"
					aria-label="Find a conversation"
					placeholder="Find a conversation"
					value={filters.q}
					onChange={(q) => set({ q })}
				/>
				<MultiFilterChip
					label="Graph"
					multiple={false}
					options={list.data?.graphs ?? []}
					value={filters.graph ? [filters.graph] : []}
					onChange={([graph]) => set({ graph: graph ?? "" })}
				/>
				<MultiFilterChip
					label="LLM"
					multiple={false}
					options={list.data?.llms ?? []}
					value={filters.llm ? [filters.llm] : []}
					onChange={([llm]) => set({ llm: llm ?? "" })}
				/>
				<SegmentedControl
					size="sm"
					aria-label="State"
					options={STATES}
					value={filters.state}
					onValueChange={(state) =>
						set({ state: state as ConversationFilters["state"] })
					}
				/>
				<Button
					size="sm"
					variant={filters.failed ? "secondary" : "outline"}
					aria-pressed={filters.failed}
					onClick={() => set({ failed: !filters.failed })}
				>
					Has failures
				</Button>
				{filtered && (
					<Button size="sm" variant="ghost" onClick={clear}>
						Clear filters
					</Button>
				)}
				<span className="flex-1" />
				<Button
					size="sm"
					variant="outline"
					onClick={() => openWith("failures", (s) => s.failed > 0)}
				>
					Open failures
				</Button>
				<Button
					size="sm"
					variant="outline"
					onClick={() => openWith("all", (s) => s.calls > 0)}
				>
					Open all
				</Button>
				<Button
					size="sm"
					variant="outline"
					onClick={() => openWith("none", () => false)}
				>
					Collapse all
				</Button>
			</div>

			{list.isError ? (
				<ErrorAlert error={list.error} onRetry={() => void list.refetch()} />
			) : list.isPending ? (
				<Loading label="Loading conversations…" />
			) : rows.length === 0 ? (
				<EmptyState
					icon={<MessageSquare className="size-6" />}
					title={filtered ? "No conversation matches" : "No conversations yet"}
					description={
						filtered
							? "Nothing fits these filters."
							: "Ask the assistant a question in Model or Explore and it appears here, with every tool it called and how long each took. Only you can read them."
					}
					actions={
						filtered ? (
							<Button size="sm" variant="outline" onClick={clear}>
								Clear filters
							</Button>
						) : undefined
					}
				/>
			) : (
				<>
					<div className="overflow-auto">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead className="w-8" />
									<TableHead>Conversation</TableHead>
									<TableHead>Graph</TableHead>
									<TableHead className="text-right">Turns</TableHead>
									<TableHead className="text-right">Calls</TableHead>
									<TableHead className="text-right">Failed</TableHead>
									<TableHead className="text-right">Tokens</TableHead>
									<TableHead className="text-right">Took</TableHead>
									<TableHead>Last turn</TableHead>
									<TableHead className="w-10" />
								</TableRow>
							</TableHeader>
							<TableBody>
								{rows.map((s) => (
									<Row
										key={s.id}
										s={s}
										isOpen={!!open[s.id] && s.calls > 0}
										toggle={() => setOpen((o) => ({ ...o, [s.id]: !o[s.id] }))}
										mode={mode}
										fold={folds[s.id]}
										setFold={(next) =>
											setFolds((f) => ({ ...f, [s.id]: next }))
										}
										picked={picked?.id === s.id ? picked.key : null}
										pick={(key) => setPicked(key ? { id: s.id, key } : null)}
										confirming={confirming === s.id}
										ask={(yes) => {
											remove.reset();
											setConfirming(yes ? s.id : null);
										}}
										onDelete={() =>
											remove.mutate(s.id, {
												onSuccess: () => setConfirming(null),
											})
										}
										deleting={remove.isPending && confirming === s.id}
										error={
											remove.error && confirming === s.id
												? words(remove.error)
												: undefined
										}
									/>
								))}
							</TableBody>
						</Table>
					</div>
					<div className="flex items-center gap-2">
						<span className="flex-1" />
						<span className="text-muted-foreground">
							{filters.page * PAGE_SIZE + 1}–
							{Math.min(total, (filters.page + 1) * PAGE_SIZE)} of {total}
						</span>
						<Button
							size="sm"
							variant="outline"
							disabled={filters.page === 0}
							onClick={() => setFilters((f) => ({ ...f, page: f.page - 1 }))}
						>
							Previous
						</Button>
						<Button
							size="sm"
							variant="outline"
							disabled={(filters.page + 1) * PAGE_SIZE >= total}
							onClick={() => setFilters((f) => ({ ...f, page: f.page + 1 }))}
						>
							Next
						</Button>
					</div>
				</>
			)}
		</div>
	);
}

function Row(props: {
	s: Summary;
	isOpen: boolean;
	toggle: () => void;
	mode: Mode;
	fold: ExpandedKeys | undefined;
	setFold: (next: ExpandedKeys) => void;
	picked: string | null;
	pick: (key: string | null) => void;
	confirming: boolean;
	ask: (yes: boolean) => void;
	onDelete: () => void;
	deleting: boolean;
	error?: string;
}) {
	const { s, isOpen } = props;
	return (
		<>
			<TableRow data-state={isOpen ? "selected" : undefined}>
				<TableCell>
					<Button
						variant="ghost"
						size="icon-sm"
						disabled={s.calls === 0}
						aria-expanded={isOpen}
						aria-label={`${isOpen ? "Close" : "Open"} ${s.title}`}
						onClick={props.toggle}
					>
						{isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
					</Button>
				</TableCell>
				<TableCell>
					<div className="flex min-w-0 flex-col">
						<span className="truncate font-semibold">{s.title}</span>
						<span className="flex items-center gap-2 text-muted-foreground">
							<span className="font-mono">{s.llm}</span>
							{s.state !== "answered" && (
								<Badge
									variant="soft"
									tone={s.state === "running" ? "success" : "warning"}
								>
									{s.state}
								</Badge>
							)}
						</span>
					</div>
				</TableCell>
				<TableCell>{s.graph}</TableCell>
				<TableCell className="text-right">{s.turns}</TableCell>
				<TableCell className="text-right">{s.calls}</TableCell>
				<TableCell
					className={
						s.failed
							? "text-right font-semibold text-destructive"
							: "text-right text-muted-foreground"
					}
				>
					{s.failed || "—"}
				</TableCell>
				<TableCell className="text-right text-muted-foreground">
					{tokens(s.tokens_in, s.tokens_out)}
				</TableCell>
				<TableCell className="text-right">{took(s.took_ms)}</TableCell>
				<TableCell className="text-muted-foreground">
					{s.last_turn_at ? ago(s.last_turn_at) : "—"}
				</TableCell>
				<TableCell>
					<DropdownMenu>
						<DropdownMenuTrigger asChild>
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label={`Actions for ${s.title}`}
							>
								<MoreHorizontal size={14} />
							</Button>
						</DropdownMenuTrigger>
						<DropdownMenuContent align="end">
							<DropdownMenuItem
								className="text-destructive focus:text-destructive"
								onSelect={() => props.ask(true)}
							>
								<Trash2 /> Delete
							</DropdownMenuItem>
						</DropdownMenuContent>
					</DropdownMenu>
				</TableCell>
			</TableRow>
			{props.confirming && (
				<TableRow>
					<TableCell colSpan={10}>
						<ConfirmDeleteInline
							title={`Delete “${s.title}”?`}
							description="Its turns and tool calls go with it. Steps you accepted stay in the access record."
							label="Delete conversation"
							pending={props.deleting}
							error={props.error}
							onCancel={() => props.ask(false)}
							onConfirm={props.onDelete}
						/>
					</TableCell>
				</TableRow>
			)}
			{isOpen && (
				<TableRow>
					<TableCell colSpan={10} className="p-0">
						<TracePanel {...props} />
					</TableCell>
				</TableRow>
			)}
		</>
	);
}

function TracePanel({
	s,
	mode,
	fold,
	setFold,
	picked,
	pick,
}: Parameters<typeof Row>[0]) {
	const navigate = useNavigate();
	const goOn = () =>
		s.graph && navigate(`${modelPaths.global(s.graph)}?assistant=${s.id}`);
	const detail = useAssistantSession(
		s.id,
		s.state === "running" ? 2000 : false,
	);
	const trace = useMemo(
		() => (detail.data ? traceOf(detail.data) : null),
		[detail.data],
	);
	if (detail.isError)
		return (
			<div className="p-3">
				<ErrorAlert
					error={detail.error}
					title="The trace did not load"
					onRetry={() => void detail.refetch()}
				/>
			</div>
		);
	if (!trace) return <Loading label="Loading the trace…" />;
	const expanded: ExpandedKeys =
		fold ??
		(mode === "none"
			? {}
			: mode === "failures"
				? Object.fromEntries(trace.failing.map((k) => [k, true]))
				: true);
	return (
		<div className="ml-8 border-l border-border">
			{s.state === "running" && (
				<div className="flex items-center gap-2 border-b border-border px-3 py-2">
					<Badge variant="soft" tone="success">
						Live
					</Badge>
					<span className="flex-1 text-muted-foreground">
						Rows appear as the assistant thinks and its calls return.
					</span>
					<Button
						size="sm"
						variant="outline"
						onClick={() => {
							const last = detail.data?.turns.at(-1);
							if (last)
								void stopRun(s.id)
									.catch(() => undefined)
									.then(() => detail.refetch());
						}}
					>
						Stop
					</Button>
				</div>
			)}
			<div className="flex items-start gap-2">
				<Legend className="flex-1 px-3 py-2">
					<LegendItem
						kind="box"
						color="var(--color-info)"
						label="Thinking: the LLM working out what to do"
					/>
					<LegendItem
						kind="box"
						color="var(--color-success)"
						label="Tool call: a tool running"
					/>
					<LegendItem
						kind="box"
						color="var(--color-destructive)"
						label="Failed or refused"
					/>
					<LegendItem
						kind="outline"
						color="color-mix(in srgb, var(--color-foreground) 40%, transparent)"
						label="Approval: you deciding on a step"
					/>
					<LegendItem
						kind="box"
						color="color-mix(in srgb, var(--color-muted-foreground) 30%, transparent)"
						label="Idle: nothing happening"
					/>
				</Legend>
				<Button size="sm" variant="outline" className="m-2" onClick={goOn}>
					Continue in assistant
				</Button>
			</div>
			<Gantt
				rows={trace.rows}
				spanMs={Math.max(trace.spanMs, 1)}
				ticks={7}
				palette={TRACE_PALETTE}
				labelWidth={260}
				openEnded={s.state === "running"}
				expanded={expanded}
				onExpandedChange={setFold}
				selectedKey={picked}
				onSelectRow={(key) => trace.calls.has(key) && pick(key)}
			/>
			<span className="block px-3 py-2 text-muted-foreground">
				{count(s.calls)} tool calls. Click one to open it.
			</span>
			<CallSheet
				trace={trace}
				where={{ graph: s.graph ?? "", llm: s.llm, connection: s.connection }}
				selected={picked}
				title={s.title}
				onSelect={pick}
				onClose={() => pick(null)}
				onContinue={goOn}
			/>
		</div>
	);
}
