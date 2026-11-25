/**
 * The assistant in the shell's right region: a header (the conversation's
 * title, History, a new conversation, the LLM picker, the Read only mark) over
 * the kit's `ChatSession`, whose spec Studio builds from the engine's turns.
 *
 *     rightSection={assistant.open ? { content: <AssistantPanel /> } : undefined}
 *
 * Nothing the panel does changes the Graph: it asks, and a proposal waits for
 * the person to accept it.
 */
import { ChatSession, type ChatSessionIcons } from "@invana/assistant";
import {
	Select,
	SelectContent,
	SelectGroup,
	SelectItem,
	SelectLabel,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Badge,
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
	EmptyState,
} from "@invana/ui";
import {
	ArrowUp,
	Copy,
	History,
	ListTree,
	Plus,
	Sparkles,
	Square,
	X,
} from "lucide-react";
import { useMemo } from "react";
import { when } from "@/graphdata/format";
import { useSettingsRoute } from "@/settings/route";
import { type LlmPick, nextLlm, useAssistant } from "./AssistantProvider";
import {
	fromSaved,
	OPEN_SETTINGS,
	type PanelTurn,
	toSpec,
} from "./conversation";
import {
	type AssistantLlm,
	type SessionDetail,
	useAssistantLlms,
	useAssistantSession,
	useAssistantSessions,
} from "./queries";

const PLACEHOLDER = "Ask, or say what to change; I propose, you accept";

const ICONS: Partial<ChatSessionIcons> = {
	send: <ArrowUp />,
	stop: <Square />,
	copy: <Copy />,
	steps: <ListTree />,
	close: <X />,
};

const pickKey = (p: { connection_id: string; llm: string }) =>
	`${p.connection_id}|${p.llm}`;

/** The LLMs by provider, with the session's own when it is no longer offered. */
function LlmPicker({
	llms,
	loading,
	value,
	onPick,
}: {
	llms: AssistantLlm[];
	loading: boolean;
	value: LlmPick | undefined;
	onPick: (pick: LlmPick) => void;
}) {
	const groups = new Map<string, AssistantLlm[]>();
	for (const l of llms)
		groups.set(l.connection, [...(groups.get(l.connection) ?? []), l]);
	const listed = value && llms.some((l) => pickKey(l) === pickKey(value));
	return (
		<Select
			value={value ? pickKey(value) : undefined}
			onValueChange={(key) => {
				const [connection_id, ...rest] = key.split("|");
				onPick({ connection_id, llm: rest.join("|") });
			}}
		>
			<SelectTrigger
				aria-label="LLM"
				className="h-control-sm min-w-0 flex-1 font-mono"
			>
				<SelectValue placeholder={loading ? "" : "No LLM in use"} />
			</SelectTrigger>
			<SelectContent>
				<SelectGroup>
					<SelectLabel className="max-w-72 whitespace-normal font-normal text-muted-foreground">
						LLMs in use that your role may use. One that takes no tools cannot
						run the assistant.
					</SelectLabel>
					{value && !listed ? (
						<SelectItem value={pickKey(value)} className="font-mono">
							{value.llm}
						</SelectItem>
					) : null}
				</SelectGroup>
				{[...groups].map(([provider, items]) => (
					<SelectGroup key={provider}>
						<SelectLabel>{provider}</SelectLabel>
						{items.map((l) => (
							<SelectItem
								key={pickKey(l)}
								value={pickKey(l)}
								disabled={!l.tools}
								className="font-mono"
							>
								{l.llm}
								<span className="ml-2 font-sans text-muted-foreground">
									{[l.default && "the default", l.tools ? "tools" : "no tools"]
										.filter(Boolean)
										.join(" · ")}
								</span>
							</SelectItem>
						))}
					</SelectGroup>
				))}
			</SelectContent>
		</Select>
	);
}

/** The person's conversations in this Graph; picking one opens it. */
function HistoryMenu({ graph }: { graph: string }) {
	const assistant = useAssistant();
	const sessions = useAssistantSessions(graph);
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="History"
					title="History"
				>
					<History />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end" className="w-72">
				<DropdownMenuLabel>Your conversations in {graph}</DropdownMenuLabel>
				{sessions.data?.length ? (
					sessions.data.map((s) => (
						<DropdownMenuItem
							key={s.id}
							onSelect={() => assistant.openSession(s.id)}
							className="flex flex-col items-start gap-0"
						>
							<span className="w-full truncate">{s.title || "Untitled"}</span>
							<span className="text-sm text-muted-foreground">
								{when(s.updated_at)} · {s.llm}
							</span>
						</DropdownMenuItem>
					))
				) : (
					<DropdownMenuItem disabled>No conversations yet</DropdownMenuItem>
				)}
				<DropdownMenuSeparator />
				<DropdownMenuLabel className="font-normal text-muted-foreground">
					Only you see your conversations.
				</DropdownMenuLabel>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

function Header({
	graph,
	title,
	llms,
	loading,
	session,
}: {
	graph: string;
	title: string;
	llms: AssistantLlm[];
	loading: boolean;
	session: SessionDetail | undefined;
}) {
	const assistant = useAssistant();
	const value: LlmPick | undefined = session?.connection_id
		? { connection_id: session.connection_id, llm: session.llm }
		: nextLlm(llms, assistant.pick);
	return (
		<div className="flex flex-col gap-1.5 border-b border-border px-3 py-2">
			<div className="flex items-center gap-1">
				<span className="min-w-0 flex-1 truncate font-semibold" title={title}>
					{title}
				</span>
				<HistoryMenu graph={graph} />
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="New conversation"
					title="New conversation"
					onClick={() => assistant.openSession(null)}
				>
					<Plus />
				</Button>
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="Close the assistant"
					title="Close ⌘J"
					onClick={() => assistant.setOpen(false)}
				>
					<X />
				</Button>
			</div>
			<div className="flex items-center gap-2">
				<LlmPicker
					llms={llms}
					loading={loading}
					value={value}
					onPick={(pick) => assistant.choose(pick, session)}
				/>
				<Badge
					variant="outline"
					tone="muted"
					title="Nothing changes until you accept a step"
				>
					Read only
				</Badge>
			</div>
		</div>
	);
}

export function AssistantPanel() {
	const assistant = useAssistant();
	const settings = useSettingsRoute();
	const graph = assistant.graph ?? "";
	const llms = useAssistantLlms(graph, !!assistant.graph);
	const session = useAssistantSession(graph, assistant.sessionId);
	const live = assistant.live;

	const saved = useMemo<PanelTurn[]>(
		() =>
			(session.data?.turns ?? []).filter((t) => t.n !== live?.n).map(fromSaved),
		[session.data, live?.n],
	);
	const turns = useMemo(() => (live ? [...saved, live] : saved), [saved, live]);
	const title = session.data?.title || live?.question || "New conversation";
	const using = nextLlm(llms.data, assistant.pick);
	const spec = useMemo(
		() =>
			toSpec(
				assistant.sessionId ?? "new",
				title,
				turns,
				assistant.chips,
				session.data?.llm ?? using?.llm,
				PLACEHOLDER,
			),
		[
			assistant.sessionId,
			title,
			turns,
			assistant.chips,
			session.data?.llm,
			using?.llm,
		],
	);
	const noLlm = llms.isSuccess && llms.data.length === 0;

	return (
		<ChatSession
			spec={spec}
			variant="web"
			icons={ICONS}
			actions={["copy", "steps"]}
			header={
				<Header
					graph={graph}
					title={title}
					llms={llms.data ?? []}
					loading={llms.isPending}
					session={session.data}
				/>
			}
			emptyState={
				noLlm ? (
					<EmptyState
						icon={<Sparkles className="size-6" />}
						title="No LLM can answer yet"
						description="No LLM is in use on any LLM provider. An admin switches one on in Settings › Connections › an LLM provider › LLMs, and picks it as the assistant's default."
						actions={
							<Button variant="link" onClick={() => settings.go("connections")}>
								Open Settings › Connections
							</Button>
						}
					/>
				) : (
					<EmptyState
						icon={<Sparkles className="size-6" />}
						title={`Ask about ${graph}`}
						description="I read the models and the records as you. I never change anything: I propose, and you accept."
					/>
				)
			}
			onPrompt={(e) =>
				void assistant.ask(
					e.text,
					session.data
						? null
						: using
							? { connection_id: using.connection_id, llm: using.llm }
							: null,
				)
			}
			onStop={assistant.stop}
			onRemoveContext={(e) => assistant.removeChip(e.id)}
			onAction={(e) => {
				if (e.action === OPEN_SETTINGS) settings.go("connections");
			}}
		/>
	);
}
