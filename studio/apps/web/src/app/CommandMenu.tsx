/**
 * ⌘K (Ctrl+K): open anything by name. The header's search field opens it too.
 *
 * | Group | Holds |
 * |---|---|
 * | Views | the open Graph's Model views |
 * | Models · Types | the open Graph's models, then their node types (the version the board draws) |
 * | Graphs | every Graph, to switch to |
 * | Settings | its sections |
 *
 * It opens things only; doing and asking come with the assistant.
 */
import {
	Button,
	CommandDialog,
	CommandEmpty,
	CommandGroup,
	CommandInput,
	CommandItem,
	CommandList,
	Kbd,
} from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { drawnVersion } from "@/model/board";
import { modelPaths } from "@/model/paths";
import { useGlobalModel, useGraphs } from "@/model/queries";
import { useSettingsRoute } from "@/settings/route";

interface Entry {
	key: string;
	label: string;
	hint?: string;
	go: () => void;
}

/** The open Graph's views, models and types, every Graph, and Settings. */
function useEntries(): [string, Entry[]][] {
	const { graph = "" } = useParams();
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const { isAdmin } = useRole();
	const graphs = useGraphs().data ?? [];
	const global = useGlobalModel(graph);
	const models = graph ? (global.data?.models ?? []) : [];
	const to = (path: string) => () => navigate(path);

	const views: Entry[] = graph
		? [
				["Global model", modelPaths.global(graph)],
				["Records", modelPaths.records(graph)],
				["Loads", modelPaths.loads(graph)],
				["Worlds", modelPaths.world(graph, "default")],
				["Guardrails", modelPaths.guardrails(graph)],
				["Database", modelPaths.database(graph)],
			].map(([label, path]) => ({ key: `view:${label}`, label, go: to(path) }))
		: [];
	const types: Entry[] = models.flatMap((m) =>
		(drawnVersion(m)?.node_types ?? []).map((t) => ({
			key: `type:${m.name}:${t.key}`,
			label: t.name,
			hint: m.name,
			go: to(modelPaths.type(graph, m.name, t.key)),
		})),
	);
	const sections: [string, string][] = [
		["appearance", "Appearance"],
		["connections", "Connections"],
		["storage", "Storage"],
		...(isAdmin ? ([["access", "Access record"]] as [string, string][]) : []),
	];
	return [
		["Views", views],
		[
			"Models",
			models.map((m) => ({
				key: `model:${m.name}`,
				label: m.name,
				go: to(modelPaths.model(graph, m.name)),
			})),
		],
		["Types", types],
		[
			"Graphs",
			graphs.map((g) => ({
				key: `graph:${g.name}`,
				label: g.name,
				hint: g.connection_kind,
				go: to(modelPaths.global(g.name)),
			})),
		],
		[
			"Settings",
			sections.map(([key, label]) => ({
				key: `settings:${key}`,
				label,
				go: () => settings.go(key),
			})),
		],
	];
}

export function CommandMenu() {
	const [open, setOpen] = useState(false);
	const entries = useEntries();

	useEffect(() => {
		const onKey = (e: KeyboardEvent) => {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
				e.preventDefault();
				setOpen((now) => !now);
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, []);

	return (
		<>
			<Button
				variant="outline"
				size="sm"
				className="w-60 justify-start text-muted-foreground"
				onClick={() => setOpen(true)}
			>
				<Search />
				<span className="flex-1 text-left">Open anything</span>
				<Kbd className="border border-border bg-transparent">⌘K</Kbd>
			</Button>
			<CommandDialog open={open} onOpenChange={setOpen}>
				<CommandInput placeholder="Open a view, a model, a type, a Graph or Settings" />
				<CommandList>
					<CommandEmpty>Nothing by that name.</CommandEmpty>
					{entries.map(([heading, items]) =>
						items.length ? (
							<CommandGroup key={heading} heading={heading}>
								{items.map((e) => (
									<CommandItem
										key={e.key}
										value={`${heading} ${e.label} ${e.hint ?? ""}`}
										onSelect={() => {
											setOpen(false);
											e.go();
										}}
									>
										<span className="flex-1">{e.label}</span>
										{e.hint && (
											<span className="text-muted-foreground">{e.hint}</span>
										)}
									</CommandItem>
								))}
							</CommandGroup>
						) : null,
					)}
				</CommandList>
			</CommandDialog>
		</>
	);
}
