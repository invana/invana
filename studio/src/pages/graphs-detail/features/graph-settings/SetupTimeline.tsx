import { useSetupSectionMutation } from "@/hooks/queries/useGraphs";
import { formatRelativeTime } from "@/lib/time";
import {
	type SettingsSection,
	useSettingsPanel,
} from "@/pages/graphs-detail/shell/useSettingsPanel";
import {
	type Graph,
	SETUP_REQUIRED,
	SETUP_SKIPPABLE,
	type SetupSection,
	type SetupSectionState,
	setupSectionStatus,
} from "@/types/graphs";
import {
	Button,
	SectionHeader,
	StatusDot,
	TimelineEntry,
	TimelineList,
} from "@invana/ui";
import { ArrowRight } from "lucide-react";
import { toast } from "sonner";

interface SectionMeta {
	key: SetupSection;
	label: string;
	/** What the step asks for — one line, in the second person. */
	description: string;
	/**
	 * The docked panel this step opens. We switch in place via
	 * `useSettingsPanel().setSection` rather than `<Link>`-ing to a URL: the
	 * timeline lives inside the panel, so switching sections is not navigation,
	 * and doing it in place keeps the rest of the page mounted.
	 */
	settingsSection: SettingsSection;
	/** The tab inside that panel, where it has more than one — a step sends
	 *  someone to the field it is asking for, not to the panel and a second
	 *  click. */
	settingsTab?: string;
}

const SECTIONS: SectionMeta[] = [
	{
		key: "graph_info",
		label: "Connect a database",
		description: "One Graph binds to one graph database.",
		settingsSection: "settings",
		settingsTab: "graph",
	},
	{
		key: "instructions",
		label: "Write the instructions",
		description: "What this graph is for, and how its agents behave.",
		settingsSection: "settings",
		settingsTab: "agents",
	},
	{
		key: "skills",
		label: "Define skills",
		description: "What the graph's agents can do.",
		settingsSection: "skills",
	},
	{
		// The step keeps the `datasets` key — it is a persisted `setup_state`
		// field — but it opens the Imports journal, which is where a load shows up
		// (inspect-what-landed.md IW7).
		key: "datasets",
		label: "Bring data in",
		description: "Import records into the knowledge graph.",
		settingsSection: "imports",
	},
];

interface Props {
	graph: Graph;
}

/**
 * Setup, as the sequence it actually is (graph-detail-page.md G21).
 *
 * It draws what the engine **derived** — a step is done when the thing it asks
 * for exists (connect-and-model/spec.md CM8), so importing data ticks "Bring
 * data in" without anyone telling the wizard. That is the whole reason this
 * replaced a checklist: the old one could be honestly finished and still read
 * as untouched.
 *
 * A rail rather than a two-column log, because the panel is 420px and a step's
 * title wraps; `when` carries the moment the fact came into being where the
 * schema records one, and the step's standing where it does not.
 *
 * The card is not rendered at all once the required steps are done — see
 * `GraphInfoPanel`. A finished checklist is the one kind worth removing.
 */
export function SetupTimeline({ graph }: Props) {
	const setupMutation = useSetupSectionMutation();
	const { setSection } = useSettingsPanel();

	const done = SECTIONS.filter(
		(s) => setupSectionStatus(graph.setup_state?.[s.key]) !== "todo",
	).length;

	// The first step still to do is the one the user is being asked for now;
	// everything after it waits its turn. Only one step is ever "next".
	const nextKey = SECTIONS.find(
		(s) => setupSectionStatus(graph.setup_state?.[s.key]) === "todo",
	)?.key;

	const act = (section: SetupSection, action: "skip" | "reset") => {
		setupMutation.mutate(
			{
				username: graph.owner_username,
				graphSlug: graph.slug,
				section,
				action,
			},
			{ onError: (err) => toast.error(err.message) },
		);
	};

	return (
		<section className="rounded-control border border-border">
			<SectionHeader
				title="Setup"
				count={`${done} / ${SECTIONS.length}`}
				className="px-3"
			/>
			<p className="px-3 pt-2.5 text-muted-foreground">
				{`${SETUP_REQUIRED.length} required steps unlock the Model, the Explorer and Query. The rest are optional.`}
			</p>
			<TimelineList variant="rail" className="px-3 py-3">
				{SECTIONS.map((meta) => (
					<SetupStep
						key={meta.key}
						meta={meta}
						state={graph.setup_state?.[meta.key]}
						isNext={meta.key === nextKey}
						onOpen={() => setSection(meta.settingsSection, meta.settingsTab)}
						onSkip={() => act(meta.key, "skip")}
						onUndoSkip={() => act(meta.key, "reset")}
					/>
				))}
			</TimelineList>
		</section>
	);
}

function SetupStep({
	meta,
	state,
	isNext,
	onOpen,
	onSkip,
	onUndoSkip,
}: {
	meta: SectionMeta;
	state: SetupSectionState | undefined;
	isNext: boolean;
	onOpen: () => void;
	onSkip: () => void;
	onUndoSkip: () => void;
}) {
	const status = setupSectionStatus(state);
	const optional = SETUP_SKIPPABLE.includes(meta.key);

	// `when` is the step's place in time where the engine knows it, and its
	// standing where it does not — a step that has not happened has no moment to
	// name, and "—" would say less than "next".
	const when =
		status === "done"
			? state?.completed_at
				? formatRelativeTime(new Date(state.completed_at))
				: "done"
			: status === "skipped"
				? "skipped"
				: isNext
					? "next"
					: optional
						? "optional"
						: "required";

	const tone =
		status === "done"
			? "success"
			: status === "skipped"
				? "muted"
				: isNext
					? "info"
					: "queued";

	return (
		<TimelineEntry
			when={when}
			marker={
				<StatusDot tone={tone} size="md" label={`${meta.label} — ${when}`} />
			}
			title={
				<span
					className={status === "todo" ? undefined : "text-muted-foreground"}
				>
					{meta.label}
				</span>
			}
		>
			{status === "todo" && (
				<p className="text-muted-foreground">{meta.description}</p>
			)}
			<div className="flex items-center gap-1 pt-0.5">
				{status !== "done" && (
					<Button
						variant="link"
						size="sm"
						className="h-auto p-0"
						onClick={onOpen}
					>
						{status === "skipped" ? "Set it up anyway" : "Set up"}
						<ArrowRight className="size-3.5" />
					</Button>
				)}
				{status === "todo" && optional && (
					<Button
						variant="link"
						size="sm"
						className="h-auto p-0 text-muted-foreground"
						onClick={onSkip}
					>
						Skip
					</Button>
				)}
				{status === "skipped" && (
					<Button
						variant="link"
						size="sm"
						className="h-auto p-0 text-muted-foreground"
						onClick={onUndoSkip}
					>
						Undo skip
					</Button>
				)}
				{status === "done" && (
					<Button
						variant="link"
						size="sm"
						className="h-auto p-0 text-muted-foreground"
						onClick={onOpen}
					>
						Review
						<ArrowRight className="size-3.5" />
					</Button>
				)}
			</div>
		</TimelineEntry>
	);
}
