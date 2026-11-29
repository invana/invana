/**
 * ⌘K (Ctrl+K), or the header's Search or jump to…: search that opens on your recent
 * work and finds the rest by name, drawn with the kit's `SearchDialog`.
 *
 * | Typed | Shows |
 * |---|---|
 * | nothing | Jump back in (the four latest places not open now; 1–4 opens one), Suggested for the open Graph, Pinned, Recent |
 * | a filter, nothing typed | every item of that kind, recent first |
 * | text | a Top hit, then the rest under their headings; each filter shows its count |
 *
 * The engine (`GET /api/me/search`) answers recent work, results and counts;
 * Studio adds the open Graph's pages and Settings' sections, matched by name. A
 * prefix at the start (`b:`) picks a filter; ⌘↵ opens in a new tab; ⌘D pins.
 */
import {
	Button,
	Kbd,
	PropertyList,
	PropertyRow,
	SearchCards,
	SearchDialog,
	SearchDialogInput,
	SearchFilters,
	SearchFooter,
	SearchGroup,
	type SearchHint,
	SearchItem,
	SearchList,
	SearchPreview,
} from "@invana/ui";
import {
	keepPreviousData,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import {
	Circle,
	Compass,
	Database,
	Download,
	FileText,
	Gauge,
	Globe,
	Layers,
	LayoutGrid,
	List,
	Lock,
	Network,
	Search as SearchIcon,
	Send,
	Settings,
	Table2,
	TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { useSettingsRoute } from "@/settings/route";
import { ago } from "./ago";
import {
	byName,
	ENGINE_KINDS,
	type Entry,
	FILTERS,
	type Filter,
	fromItem,
	fromSuggestion,
	grouped,
	jumpBackIn,
	type PreviewInfo,
	readPrefix,
	type SearchOut,
	settingsEntries,
	views,
} from "./searchEntries";
import { api } from "./session";

const TYPED_AFTER_MS = 150;

const KIND_ICONS: Record<string, React.ElementType> = {
	graph: Database,
	model: Layers,
	type: Circle,
	property: List,
	board: LayoutGrid,
	load: Download,
	world: Globe,
	record: FileText,
	settings: Settings,
};

const SECTION_ICONS: Record<string, React.ElementType> = {
	explore: Compass,
	global_model: Network,
	records: Table2,
	type_records: Table2,
	loads: Download,
	world: Globe,
	guardrails: Lock,
	database: Database,
	usage: Gauge,
	performance: Gauge,
	draft: Send,
	load_failed: TriangleAlert,
};

const iconOf = (e: Entry) =>
	(e.section && SECTION_ICONS[e.section]) || KIND_ICONS[e.kind] || Circle;

/** ``value`` once it has stopped changing for ``ms``. */
function useSettled<T>(value: T, ms: number): T {
	const [settled, setSettled] = useState(value);
	useEffect(() => {
		const timer = window.setTimeout(() => setSettled(value), ms);
		return () => window.clearTimeout(timer);
	}, [value, ms]);
	return settled;
}

function useSearch(
	open: boolean,
	q: string,
	filter: Filter,
	graph: string | undefined,
) {
	const kind = ENGINE_KINDS.has(filter) ? filter : undefined;
	return useQuery({
		queryKey: ["me", "search", { q, kind, graph }],
		queryFn: async () => {
			const { data, error } = await api.GET("/api/me/search", {
				params: {
					query: {
						q,
						kind: kind as SearchOut["results"][number]["kind"] | undefined,
						graph,
					},
				},
			});
			if (error !== undefined) throw error;
			return data as SearchOut;
		},
		enabled: open && (filter === "all" || kind !== undefined),
		placeholderData: keepPreviousData,
	});
}

/** The facts of ``entry``, read from the engine while it is highlighted. */
function usePreview(entry: Entry | undefined) {
	const preview = entry?.preview;
	return useQuery({
		queryKey: ["graphs", preview?.graph, "preview", preview?.query],
		queryFn: async () => {
			if (!preview) return null;
			const { data, error } = await api.GET("/api/graphs/{graph}/preview", {
				params: { path: { graph: preview.graph }, query: preview.query },
			});
			if (error !== undefined) throw error;
			return data as PreviewInfo;
		},
		enabled: preview !== undefined,
		staleTime: 30_000,
	});
}

export function Search() {
	const [open, setOpen] = useState(false);
	const [text, setText] = useState("");
	const [filter, setFilter] = useState<Filter>("all");
	const [active, setActive] = useState("");
	const newTab = useRef(false);
	const { graph } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const settings = useSettingsRoute();
	const queries = useQueryClient();
	const q = useSettled(text.trim(), TYPED_AFTER_MS);
	const found = useSearch(open, q, filter, graph);
	const data = found.data;

	const pin = useMutation({
		mutationFn: async (e: Entry) => {
			const item = e.item;
			if (!item?.item) return;
			const { error } = await api.PUT("/api/me/recents/pin", {
				body: { graph: item.graph, item: item.item, pinned: !item.pinned },
			});
			if (error !== undefined) throw error;
		},
		onSettled: () => queries.invalidateQueries({ queryKey: ["me", "search"] }),
	});

	const statics = useMemo(
		() => [...(graph ? views(graph) : []), ...settingsEntries()],
		[graph],
	);
	const recentMode = q === "" && filter === "all";

	const layout = useMemo(() => {
		if (recentMode) {
			const recent = (data?.recent ?? []).map(fromItem);
			const cards = jumpBackIn(recent, pathname);
			const carded = new Set(cards.map((c) => c.value));
			return {
				cards,
				top: null,
				groups: [
					{
						heading: graph ? `Suggested for ${graph}` : "Suggested",
						entries: (data?.suggested ?? []).map(fromSuggestion),
					},
					{ heading: "Pinned", entries: (data?.pinned ?? []).map(fromItem) },
					{
						heading: "Recent",
						entries: recent.filter(
							(e) => !carded.has(e.value) && e.path?.split("?")[0] !== pathname,
						),
					},
				].filter((g) => g.entries.length),
				nothingYet: !data?.recent?.length && !data?.pinned?.length,
			};
		}
		const engine = ENGINE_KINDS.has(filter) || filter === "all";
		const results = engine ? (data?.results ?? []).map(fromItem) : [];
		const own = byName(
			statics.filter((s) => (filter === "all" ? true : s.kind === filter)),
			q,
		);
		const entries = [...results, ...(filter === "all" || !engine ? own : [])];
		if (q === "") {
			const label = FILTERS.find((f) => f.value === filter)?.label ?? "";
			return {
				cards: [],
				top: null,
				groups: [{ heading: `${label} · most recent first`, entries }],
			};
		}
		return { cards: [], ...grouped(entries) };
	}, [recentMode, data, pathname, graph, filter, statics, q]);

	const everything = useMemo(
		() => [
			...layout.cards,
			...(layout.top ? [layout.top] : []),
			...layout.groups.flatMap((g) => g.entries),
		],
		[layout],
	);
	const highlighted =
		everything.find((e) => e.value.toLowerCase() === active.toLowerCase()) ??
		everything[0];

	const filters = FILTERS.map((f) => {
		if (q === "") return f;
		const own = byName(statics, q).filter((s) => s.kind === f.value).length;
		const engine = data?.counts?.[f.value as keyof SearchOut["counts"]] ?? 0;
		const count =
			f.value === "all"
				? Object.values(data?.counts ?? {}).reduce((a, b) => a + (b ?? 0), 0) +
					byName(statics, q).length
				: engine + own;
		return { ...f, count };
	});

	const go = (entry: Entry) => {
		const tab = newTab.current;
		newTab.current = false;
		setOpen(false);
		if (entry.settings) return settings.go(entry.settings);
		if (!entry.path) return;
		if (tab) window.open(entry.path, "_blank");
		else navigate(entry.path);
	};
	const select = (value: string) => {
		const entry = everything.find((e) => e.value === value);
		if (entry) go(entry);
	};

	// ⌘K anywhere; while open, ⌘↵ marks a new tab, ⌘D pins, and 1–4 jump when nothing is typed.
	useEffect(() => {
		const onKey = (e: KeyboardEvent) => {
			const mod = e.metaKey || e.ctrlKey;
			if (mod && e.key.toLowerCase() === "k") {
				e.preventDefault();
				setOpen((now) => !now);
				return;
			}
			if (!open) return;
			if (e.key === "Enter" && mod) newTab.current = true;
			if (mod && e.key.toLowerCase() === "d" && highlighted?.item?.item) {
				e.preventDefault();
				pin.mutate(highlighted);
			}
			const card = Number(e.key) - 1;
			if (!mod && text === "" && card >= 0 && card < layout.cards.length) {
				e.preventDefault();
				go(layout.cards[card]);
			}
		};
		window.addEventListener("keydown", onKey, true);
		return () => window.removeEventListener("keydown", onKey, true);
	});

	const onOpenChange = (next: boolean) => {
		setOpen(next);
		if (!next) {
			setText("");
			setFilter("all");
			setActive("");
		}
	};
	const onText = (value: string) => {
		const prefix = readPrefix(value);
		if (prefix) {
			setFilter(prefix.filter);
			setText(prefix.q);
		} else setText(value);
	};

	const chipOf = FILTERS.find((f) => f.value === filter);
	const hints: SearchHint[] = recentMode
		? [
				{ keys: ["↑", "↓"], label: "Move" },
				{ keys: ["↵"], label: "Open" },
				{ keys: ["1", "4"], label: "Jump" },
				{ keys: ["b:"], label: "Boards only" },
				{ keys: ["⌘D"], label: "Pin" },
			]
		: [
				{ keys: ["↵"], label: "Open" },
				{ keys: ["⌘↵"], label: "New tab" },
				...(filter !== "all"
					? [{ keys: ["⌫"], label: "Remove the filter" }]
					: []),
			];

	return (
		<>
			<Button
				variant="outline"
				size="sm"
				className="w-60 justify-start text-muted-foreground"
				onClick={() => setOpen(true)}
			>
				<SearchIcon />
				<span className="flex-1 text-left">Search or jump to…</span>
				<Kbd className="border border-border bg-transparent">⌘K</Kbd>
			</Button>
			<SearchDialog
				open={open}
				onOpenChange={onOpenChange}
				value={active}
				onValueChange={setActive}
			>
				<SearchDialogInput
					value={text}
					onValueChange={onText}
					placeholder="Search Invana or jump to…"
					chip={
						filter !== "all" && chipOf
							? { label: chipOf.label, icon: KIND_ICONS[filter] ?? Compass }
							: null
					}
					onChipRemove={() => setFilter("all")}
				/>
				<SearchFilters
					items={filters}
					value={filter}
					onValueChange={(v) => setFilter(v as Filter)}
				/>
				<SearchList
					header={
						<SearchCards
							aside="1–4"
							items={layout.cards.map((c, i) => ({
								value: c.value,
								title: c.name,
								icon: iconOf(c),
								detail: c.detail,
								meta: c.item?.opened_at ? ago(c.item.opened_at) : undefined,
								shortcut: String(i + 1),
							}))}
							onSelect={select}
						/>
					}
					empty={found.isFetching ? undefined : "Nothing by that name."}
					preview={
						highlighted ? (
							<Preview entry={highlighted} onOpen={go} onPin={pin.mutate} />
						) : null
					}
				>
					{recentMode &&
						"nothingYet" in layout &&
						layout.nothingYet &&
						!found.isFetching && (
							<SearchGroup heading="Recent">
								<p className="px-4 py-2 text-sm text-muted-foreground">
									Pages you open show here.
								</p>
							</SearchGroup>
						)}
					{layout.top && (
						<SearchGroup heading="Top hit">
							<Row entry={layout.top} q={q} top onSelect={select} />
						</SearchGroup>
					)}
					{layout.groups.map((g) => (
						<SearchGroup key={g.heading} heading={g.heading}>
							{g.entries.map((e) => (
								<Row key={e.value} entry={e} q={q} onSelect={select} />
							))}
						</SearchGroup>
					))}
				</SearchList>
				<SearchFooter
					hints={hints}
					aside={q ? `${everything.length} shown` : undefined}
				/>
			</SearchDialog>
		</>
	);
}

function Row({
	entry,
	q,
	top,
	onSelect,
}: {
	entry: Entry;
	q: string;
	top?: boolean;
	onSelect: (value: string) => void;
}) {
	return (
		<SearchItem
			value={entry.value}
			icon={iconOf(entry)}
			title={entry.name}
			match={q || undefined}
			detail={entry.detail}
			meta={entry.item?.opened_at ? ago(entry.item.opened_at) : undefined}
			top={top}
			onSelect={onSelect}
		/>
	);
}

function Preview({
	entry,
	onOpen,
	onPin,
}: {
	entry: Entry;
	onOpen: (entry: Entry) => void;
	onPin: (entry: Entry) => void;
}) {
	const item = entry.item;
	const read = usePreview(entry);
	const facts = read.data?.facts ?? [];
	const lines = read.data?.lines ?? [];
	return (
		<SearchPreview
			icon={iconOf(entry)}
			title={entry.name}
			detail={entry.detail}
			actions={
				<>
					<Button size="sm" onClick={() => onOpen(entry)}>
						Open
					</Button>
					{item?.item && (
						<Button size="sm" variant="ghost" onClick={() => onPin(entry)}>
							{item.pinned ? "Unpin" : "Pin"}
						</Button>
					)}
				</>
			}
		>
			{(facts.length > 0 || item?.opened_at) && (
				<PropertyList labelWidth="auto">
					{facts.map((f) => (
						<PropertyRow key={f.label} label={f.label}>
							{[f.value, f.at ? ago(f.at) : null].filter(Boolean).join(" · ")}
						</PropertyRow>
					))}
					{item?.opened_at && (
						<PropertyRow label="You opened it">
							{ago(item.opened_at)}
						</PropertyRow>
					)}
				</PropertyList>
			)}
			{lines.length > 0 && (
				<ul
					aria-label="Changes"
					className="flex flex-col gap-1 font-mono text-sm"
				>
					{lines.map((line) => (
						<li key={line}>{line}</li>
					))}
				</ul>
			)}
		</SearchPreview>
	);
}
