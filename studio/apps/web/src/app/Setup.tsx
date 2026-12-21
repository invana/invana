/**
 * Setup: the first-time user's guide, the engine's four steps (`GET /api/me/setup`)
 * drawn as a list. Studio counts nothing: which steps are done, when, and how
 * many is the engine's.
 *
 * | Export | Where | Shows |
 * |---|---|---|
 * | `SetupCard` | Home | "Get started · n of 4" and the steps; nothing at 4 of 4 |
 * | `SetupChip` | the header | a progress ring and "Setup n/4", opening the same steps with a heading, a bar and a footer note; nothing at 4 of 4 |
 *
 * The first step not done is the next one: lit, with its reason and one button.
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
	Progress,
	ProgressRing,
} from "@invana/ui";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Home, Info } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { explorePaths } from "@/explore/paths";
import { useNewGraphRoute } from "@/model/NewGraphDialog";
import { NewModelDialog } from "@/model/NewModelDialog";
import { modelPaths } from "@/model/paths";
import { useGraphs } from "@/model/queries";
import { ago } from "./ago";
import { homeKeys, type SetupInfo, useSetup } from "./placeQueries";

type Key = SetupInfo["steps"][number]["key"];

const COPY: Record<Key, { title: string; reason: string; button: string }> = {
	connect: {
		title: "Connect a database",
		reason:
			"A Graph lives in a graph database. Connect Neo4j, Memgraph, ArcadeDB, JanusGraph or TinkerGraph.",
		button: "Connect a database",
	},
	model: {
		title: "Draft a model",
		reason:
			"A model names the node and edge types in the data. Draft one from what the database holds.",
		button: "Draft a model",
	},
	publish: {
		title: "Publish it",
		reason:
			"Publishing makes the model the Graph’s. Explore and the assistant read only published models.",
		button: "Review and publish",
	},
	board: {
		title: "Ask a question",
		reason:
			"Ask in plain words. The assistant lays out a board: a map, a table, figures.",
		button: "Open Explore",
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

function Steps({
	setup,
	onGo,
	ruled,
}: {
	setup: SetupInfo;
	onGo?: () => void;
	/** A rule between steps: Home's card has them, the header popover does not. */
	ruled?: boolean;
}) {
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
			<ol className={`flex flex-col ${ruled ? "divide-y" : ""}`}>
				{setup.steps.map((s, i) => {
					const copy = COPY[s.key];
					const lit = i === next;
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
								</span>
								{/* A done step says the engine's `detail` ("Connection airways-demo · 3,746 nodes read"); without one, when it was done. */}
								{s.done && (s.detail ?? s.at) && (
									<span className="text-primary text-sm">
										{s.detail ?? (s.at ? ago(s.at) : null)}
									</span>
								)}
								{!s.done && (
									<span className="text-muted-foreground text-sm">
										{copy.reason}
									</span>
								)}
							</span>
							{lit && (
								<Button
									size="sm"
									className="shrink-0"
									onClick={() => act(s.key)}
								>
									<ArrowRight />
									{copy.button}
								</Button>
							)}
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
				<Steps setup={setup} ruled />
			</CardContent>
		</Card>
	);
}

export function SetupChip() {
	const setup = useFreshSetup().data;
	const navigate = useNavigate();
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
					<ProgressRing
						value={(setup.done / setup.total) * 100}
						aria-hidden="true"
					/>
					Setup {setup.done}/{setup.total}
				</Button>
			</PopoverTrigger>
			<PopoverContent align="end" className="flex w-[520px] flex-col gap-3">
				<div className="flex items-baseline justify-between gap-3">
					<h2 className="font-semibold">Setup</h2>
					<span className="text-muted-foreground text-xs">
						{setup.done} of {setup.total} · driven by what the engine holds
					</span>
				</div>
				<Progress
					size="sm"
					value={(setup.done / setup.total) * 100}
					aria-label="Setup progress"
				/>
				<Steps setup={setup} onGo={() => setOpen(false)} />
				<div className="flex items-center justify-between gap-3 border-t pt-3">
					<span className="flex items-start gap-2 text-muted-foreground text-xs">
						<Info className="mt-0.5 size-3.5 shrink-0" />
						Leave any time. This stays in the header, and shows what the engine
						already holds.
					</span>
					<Button
						variant="ghost"
						size="sm"
						className="shrink-0"
						onClick={() => {
							setOpen(false);
							navigate("/");
						}}
					>
						<Home />
						Open on Home
					</Button>
				</div>
			</PopoverContent>
		</Popover>
	);
}
