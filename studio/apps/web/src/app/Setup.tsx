/**
 * Setup: the first-time user's guide, the engine's four steps (`GET /api/me/setup`)
 * drawn as a list. Studio counts nothing: which steps are done, when, and how
 * many is the engine's.
 *
 * | Export | Where | Shows |
 * |---|---|---|
 * | `SetupCard` | Home | "Get started · n of 4" and the steps; nothing at 4 of 4 |
 * | `SetupChip` | the header | "Setup n/4", opening the same steps; nothing at 4 of 4 |
 *
 * The first step not done is the next one: lit, with its reason and one button.
 * What the button does depends on the role; someone who may not do the step is
 * told whom to ask.
 */
import {
	Button,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	Popover,
	PopoverContent,
	PopoverTrigger,
} from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { useQueryClient } from "@tanstack/react-query";
import { Check, ListChecks } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { explorePaths } from "@/explore/paths";
import {
	NEW_GRAPH_DISABLED_REASON,
	useNewGraphRoute,
} from "@/model/NewGraphDialog";
import { NewModelDialog } from "@/model/NewModelDialog";
import { modelPaths } from "@/model/paths";
import { useGraphs } from "@/model/queries";
import { ago } from "./ago";
import { homeKeys, type SetupInfo, useSetup } from "./placeQueries";

type Key = SetupInfo["steps"][number]["key"];

const COPY: Record<
	Key,
	{ title: string; reason: string; button: string; ask: string }
> = {
	connect: {
		title: "Connect a database",
		reason:
			"A Graph lives in a graph database. Connect Neo4j, Memgraph, ArcadeDB, JanusGraph or TinkerGraph, and name the Graph.",
		button: "New Graph",
		ask: NEW_GRAPH_DISABLED_REASON,
	},
	model: {
		title: "Draft a model",
		reason:
			"A model names the node and edge types in the data. Draft one from what the database holds, or start blank, from a starter or from a file.",
		button: "Draft from the data",
		ask: "Ask a modeller to draft a model",
	},
	publish: {
		title: "Publish it",
		reason:
			"Publishing makes the model the Graph’s. Explore and the assistant read only published models.",
		button: "Open the model",
		ask: "Ask a modeller to publish it",
	},
	board: {
		title: "Ask a question",
		reason:
			"Ask in plain words. The assistant lays out a board: a map, a table, figures.",
		button: "Open Explore",
		ask: "",
	},
};

/** Setup moves as the user works in other pages, so a visit to any page rereads it. */
function useFreshSetup() {
	const queries = useQueryClient();
	const { pathname } = useLocation();
	// biome-ignore lint/correctness/useExhaustiveDependencies: a new page is the trigger
	useEffect(() => {
		void queries.invalidateQueries({ queryKey: homeKeys.setup });
	}, [pathname, queries]);
	return useSetup();
}

function Steps({ setup, onGo }: { setup: SetupInfo; onGo?: () => void }) {
	const { canModel } = useRole();
	const navigate = useNavigate();
	const newGraph = useNewGraphRoute();
	const [draftFor, setDraftFor] = useState<string | null>(null);
	const next = setup.steps.findIndex((s) => !s.done);
	const graph = setup.graph;

	const act = (key: Key) => {
		onGo?.();
		if (key === "connect") newGraph.go();
		else if (key === "model" && graph) setDraftFor(graph);
		else if (key === "publish" && graph) navigate(modelPaths.global(graph));
		else if (key === "board" && graph) navigate(explorePaths.home(graph));
	};

	return (
		<>
			<ol className="flex flex-col divide-y">
				{setup.steps.map((s, i) => {
					const copy = COPY[s.key];
					const lit = i === next;
					const allowed = s.key === "board" || canModel;
					return (
						<li
							key={s.key}
							aria-current={lit ? "step" : undefined}
							className={`flex items-start gap-2.5 py-2 ${!s.done && !lit ? "text-muted-foreground" : ""}`}
						>
							<span
								aria-hidden="true"
								className={`flex size-5 shrink-0 items-center justify-center rounded-full border-2 font-semibold text-xs ${
									s.done
										? "border-primary bg-primary text-primary-foreground"
										: lit
											? "border-primary text-primary"
											: ""
								}`}
							>
								{s.done ? <Check className="size-3" /> : i + 1}
							</span>
							<span className="flex min-w-0 grow flex-col gap-1">
								<span className="font-semibold text-foreground">
									{copy.title}
									{s.done && s.at && (
										<span className="ml-2 font-normal text-muted-foreground text-sm">
											{ago(s.at)}
										</span>
									)}
								</span>
								{lit && (
									<>
										<span className="text-muted-foreground text-sm">
											{copy.reason}
										</span>
										{allowed ? (
											<Button
												size="sm"
												className="mt-1 self-start"
												onClick={() => act(s.key)}
											>
												{copy.button}
											</Button>
										) : (
											<span className="text-sm">{copy.ask}</span>
										)}
									</>
								)}
							</span>
						</li>
					);
				})}
			</ol>
			{draftFor && (
				<NewModelDialog
					graph={draftFor}
					open
					start="data"
					onOpenChange={(open) => !open && setDraftFor(null)}
				/>
			)}
		</>
	);
}

/** Which Graph the steps read, said only when there is more than one to mistake. */
function useGraphNote(setup: SetupInfo) {
	const graphs = useGraphs().data ?? [];
	return setup.graph && graphs.length > 1 ? `Reading ${setup.graph}` : null;
}

export function SetupCard() {
	const setup = useFreshSetup().data;
	if (!setup || setup.done === setup.total) return null;
	return <CardBody setup={setup} />;
}

function CardBody({ setup }: { setup: SetupInfo }) {
	const note = useGraphNote(setup);
	return (
		<Card className="border-primary">
			<CardHeader>
				<CardTitle>
					Get started · {setup.done} of {setup.total}
				</CardTitle>
				<CardDescription>
					{note ?? "Four steps from an empty install to your first answer."}
				</CardDescription>
			</CardHeader>
			<CardContent>
				<Steps setup={setup} />
			</CardContent>
		</Card>
	);
}

export function SetupChip() {
	const setup = useFreshSetup().data;
	const [open, setOpen] = useState(false);
	if (!setup || setup.done === setup.total) return null;
	return (
		<Popover open={open} onOpenChange={setOpen}>
			<PopoverTrigger asChild>
				<Button
					variant="ghost"
					size="sm"
					aria-label="Setup"
					className="font-medium"
				>
					<ListChecks />
					Setup {setup.done}/{setup.total}
				</Button>
			</PopoverTrigger>
			<PopoverContent align="end" className="w-96">
				<Steps setup={setup} onGo={() => setOpen(false)} />
			</PopoverContent>
		</Popover>
	);
}
