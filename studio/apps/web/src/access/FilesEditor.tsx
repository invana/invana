/**
 * What a policy lets through of the person's file stores, path by path, on the files ladder (None · Read ·
 * Read and write). The policy's Files tab and the New policy wizard's second step both edit with it.
 *
 *     <FilesEditor value={draft} onChange={setDraft} layout="tab" />    // chips and + Add a file store
 *     <FilesEditor value={draft} onChange={setDraft} layout="steps" />  // the store list inline
 *
 * A store or a path not listed is None, and a matching None always wins. A store just added has no path
 * yet, so it is held here until a path is added. Without `onChange` every control is read-only.
 */

import { Input } from "@invana/forms";
import {
	ACCESS_LADDERS,
	AccessLevelBadge,
	AccessLevelPicker,
	Button,
	Popover,
	PopoverContent,
	PopoverTrigger,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { FolderOpen, Plus, TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { Note } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { type Connection, useConnections } from "@/connections/queries";
import {
	ChoiceList,
	ChoicePopover,
	LevelMenu,
	RemovableChip,
	StepPanel,
} from "./parts";
import { type FileAccess, type PolicyIn, useStoreView } from "./queries";

interface Props {
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
	layout: "tab" | "steps";
	/** The agents the policy is the job of: a Read and write warning names them. */
	agents?: string[];
	/** The saved policy: each store's folders are shown as it sees them. */
	policyId?: string;
}

export function FilesEditor({
	value,
	onChange,
	layout,
	agents = [],
	policyId,
}: Props) {
	const connections = useConnections();
	const [added, setAdded] = useState<string[]>([]);
	if (connections.isPending) return <Loading />;
	if (connections.isError) return <ErrorAlert error={connections.error} />;

	const stores = connections.data.filter((c) => c.category === "files");
	const shown = stores.filter(
		(s) =>
			added.includes(s.id) || value.paths.some((p) => p.connection_id === s.id),
	);
	const toggle = (id: string, on: boolean) => {
		if (on) return setAdded([...added, id]);
		setAdded(added.filter((a) => a !== id));
		onChange?.({
			...value,
			paths: value.paths.filter((p) => p.connection_id !== id),
		});
	};
	const choices = (
		<ChoiceList
			empty="You have no file store connected."
			choices={stores.map((s) => ({
				id: s.id,
				label: s.name,
				hint: s.kind.toUpperCase(),
				checked: shown.includes(s),
			}))}
			onToggle={onChange && toggle}
		/>
	);

	if (layout === "steps")
		return (
			<div className="grid grid-cols-[400px_minmax(0,1fr)] items-start gap-5">
				<StepPanel
					title="1 · Which file stores"
					hint="A store not picked is None."
				>
					{choices}
				</StepPanel>
				<StepPanel title="2 · Paths">
					{shown.map((s) => (
						<StoreSection
							key={s.id}
							store={s}
							value={value}
							onChange={onChange}
							bare
						/>
					))}
					{shown.length === 0 && (
						<div className="border">
							<Table>
								<TableHeader>
									<TableRow>
										<TableHead>Path</TableHead>
										<TableHead>Access</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									<TableRow>
										<TableCell
											colSpan={2}
											className="text-muted-foreground text-sm"
										>
											pick a store first
										</TableCell>
									</TableRow>
								</TableBody>
							</Table>
						</div>
					)}
					<div className="flex flex-wrap gap-3">
						{ACCESS_LADDERS.files.map((rung) => (
							<AccessLevelBadge key={rung.level} level={rung.level} />
						))}
					</div>
				</StepPanel>
			</div>
		);

	return (
		<div className="grid grid-cols-[minmax(0,1fr)_400px] items-start gap-5">
			<div className="flex min-w-0 flex-col gap-4">
				<div className="flex flex-wrap items-center gap-2">
					<span>Reaches</span>
					{shown.map((s) => (
						<RemovableChip
							key={s.id}
							icon={<FolderOpen aria-hidden />}
							label={s.name}
							hint={s.kind.toUpperCase()}
							onRemove={onChange && (() => toggle(s.id, false))}
						/>
					))}
					{onChange && (
						<ChoicePopover
							title="Add a file store"
							note="A store added starts at None for every path."
							trigger={
								<Button size="sm" variant="outline">
									<Plus />
									Add a file store
								</Button>
							}
						>
							{choices}
						</ChoicePopover>
					)}
					<span className="text-muted-foreground">· every other store is</span>
					<AccessLevelBadge level="none" />
				</div>
				{shown.map((s) => (
					<StoreSection
						key={s.id}
						store={s}
						value={value}
						onChange={onChange}
						agents={agents}
					/>
				))}
			</div>
			<div className="flex flex-col gap-4">
				{policyId &&
					shown.map((s) => (
						<StoreSeen key={s.id} policyId={policyId} store={s} />
					))}
				<Note icon={<TriangleAlert className="text-warning" />}>
					Read sends a file as it is: every name inside goes too. To mask names
					in files, model them (a Document type) and set fields on Models.
				</Note>
			</div>
		</div>
	);
}

/** A store's folders as the saved policy sees them: each folder at its access. */
function StoreSeen({
	policyId,
	store,
}: {
	policyId: string;
	store: Connection;
}) {
	const view = useStoreView(policyId, store.id);
	return (
		<StepPanel title={`${store.name}, as this policy sees it`}>
			{view.isPending ? (
				<Loading />
			) : view.isError ? (
				<ErrorAlert error={view.error} />
			) : !view.data.listed ? (
				<span className="text-muted-foreground text-sm">
					{store.name} can't be listed right now.
				</span>
			) : view.data.folders.length === 0 ? (
				<span className="text-muted-foreground text-sm">
					{store.name} holds no folder yet.
				</span>
			) : (
				<ul className="flex max-h-80 flex-col overflow-y-auto">
					{view.data.folders.map((f) => (
						<li
							key={f.folder}
							className="flex items-center gap-2 border-b py-1.5 last:border-b-0"
						>
							<FolderOpen
								className="size-3.5 shrink-0 text-muted-foreground"
								aria-hidden
							/>
							<span className="min-w-0 flex-1 truncate font-mono text-sm">
								{f.folder ? `${f.folder}/` : "/ (the top)"}
							</span>
							<AccessLevelBadge level={f.access} />
						</li>
					))}
					{view.data.more && (
						<li className="pt-1.5 text-muted-foreground text-sm">
							and more: the store holds more than were listed
						</li>
					)}
				</ul>
			)}
		</StepPanel>
	);
}

function StoreSection({
	store,
	value,
	onChange,
	bare,
	agents = [],
}: {
	store: Connection;
	value: PolicyIn;
	onChange?: (next: PolicyIn) => void;
	/** New policy's step: the store's name over a bordered table, not a panel. */
	bare?: boolean;
	agents?: string[];
}) {
	const [path, setPath] = useState("");
	const rows = value.paths.filter((p) => p.connection_id === store.id);
	const writable = rows.filter((p) => p.access === "read_write");
	const set = (at: string, access: FileAccess | null) => {
		const rest = value.paths.filter(
			(p) => !(p.connection_id === store.id && p.path === at),
		);
		onChange?.({
			...value,
			paths:
				access === null
					? rest
					: value.paths.some(
								(p) => p.connection_id === store.id && p.path === at,
							)
						? value.paths.map((p) =>
								p.connection_id === store.id && p.path === at
									? { ...p, access }
									: p,
							)
						: [...value.paths, { connection_id: store.id, path: at, access }],
		});
	};
	const next = path.trim();
	/** A None path inside a wider Read one: the row where "None always wins" says something. */
	const overruled = (at: string) =>
		rows.some(
			(q) =>
				q.access !== "none" &&
				q.path !== at &&
				at.startsWith(q.path.replace(/\*.*$/, "")),
		);
	const addPath = (
		<form
			className="flex gap-2"
			onSubmit={(e) => {
				e.preventDefault();
				if (!next || rows.some((p) => p.path === next)) return;
				set(next, "read");
				setPath("");
			}}
		>
			<Input
				aria-label={`A path in ${store.name}`}
				placeholder="cases/**"
				className="w-64 font-mono"
				value={path}
				onChange={(e) => setPath(e.target.value)}
			/>
			<Button type="submit" size="sm" variant="outline" disabled={!next}>
				Add a path
			</Button>
		</form>
	);
	const body = (
		<>
			<Table>
				<TableHeader>
					<TableRow>
						<TableHead>Path</TableHead>
						<TableHead>Access</TableHead>
						<TableHead className="w-40" />
					</TableRow>
				</TableHeader>
				<TableBody>
					{rows.map((p) => (
						<TableRow key={p.path}>
							<TableCell className="font-mono">{p.path}</TableCell>
							<TableCell>
								<AccessLevelPicker
									ladder="files"
									size="xs"
									value={p.access}
									readOnly={!onChange}
									aria-label={`Access to ${p.path}`}
									onValueChange={(a) => set(p.path, a as FileAccess)}
								/>
							</TableCell>
							<TableCell className="text-right">
								<span className="flex items-center justify-end gap-2">
									{p.access === "none" && overruled(p.path) && (
										<span className="text-muted-foreground text-sm">
											None always wins
										</span>
									)}
									{onChange && (
										<Button
											size="icon-xs"
											variant="ghost"
											aria-label={`Drop ${p.path}`}
											onClick={() => set(p.path, null)}
										>
											<X />
										</Button>
									)}
								</span>
							</TableCell>
						</TableRow>
					))}
					{rows.length === 0 && (
						<TableRow>
							<TableCell colSpan={3} className="text-muted-foreground">
								No path yet: nothing in {store.name} is listed or opened.
							</TableCell>
						</TableRow>
					)}
				</TableBody>
			</Table>
			{onChange && bare && <div className="p-3">{addPath}</div>}
			{writable.length > 0 && (
				<div
					role="status"
					className="m-3 border border-warning border-dashed bg-warning/8 px-3.5 py-2.5"
				>
					<b>Read and write on {writable.map((p) => p.path).join(", ")}:</b>{" "}
					{agents.length ? agents.join(", ") : "its agents"} could create,
					change and delete files in {store.name}. Each write keeps what it
					replaced, so it can be undone from Activity. Saving asks you to sign
					in again.
				</div>
			)}
		</>
	);
	if (bare)
		return (
			<div className="flex flex-col gap-1.5">
				<span className="text-sm">
					<b>{store.name}</b>
					<span className="text-muted-foreground">
						{" "}
						· paths not listed are None
					</span>
				</span>
				<div className="border">{body}</div>
			</div>
		);
	return (
		<StepPanel
			title={`${store.name} · ${store.kind}`}
			aside={
				<span className="flex items-center gap-2 text-sm">
					<span className="text-muted-foreground">Paths not listed are</span>
					<LevelMenu ladder="files" value="none" label="Paths not listed" />
					{onChange && (
						<Popover>
							<PopoverTrigger asChild>
								<Button size="xs" variant="ghost">
									<Plus />
									Add a path
								</Button>
							</PopoverTrigger>
							<PopoverContent align="end" className="w-auto">
								{addPath}
							</PopoverContent>
						</Popover>
					)}
				</span>
			}
		>
			<div className="border">{body}</div>
		</StepPanel>
	);
}
