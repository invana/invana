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
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { FolderOpen, Info, Plus, X } from "lucide-react";
import { useState } from "react";
import { Note } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { type Connection, useConnections } from "@/connections/queries";
import { ChoiceDialog, ChoiceList, RemovableChip, StepPanel } from "./parts";
import type { FileAccess, PolicyIn } from "./queries";

interface Props {
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
	layout: "tab" | "steps";
}

export function FilesEditor({ value, onChange, layout }: Props) {
	const connections = useConnections();
	const [added, setAdded] = useState<string[]>([]);
	const [adding, setAdding] = useState(false);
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
						<Button size="sm" variant="ghost" onClick={() => setAdding(true)}>
							<Plus />
							Add a file store
						</Button>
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
					/>
				))}
			</div>
			<Note icon={<Info />}>
				Read sends a file as it is: every name inside goes too. To mask names in
				files, model them (a Document type) and set fields on Models.
			</Note>
			{adding && (
				<ChoiceDialog
					title="Add a file store"
					note="A store added starts at None for every path."
					onClose={() => setAdding(false)}
				>
					{choices}
				</ChoiceDialog>
			)}
		</div>
	);
}

function StoreSection({
	store,
	value,
	onChange,
	bare,
}: {
	store: Connection;
	value: PolicyIn;
	onChange?: (next: PolicyIn) => void;
	/** New policy's step: the store's name over a bordered table, not a panel. */
	bare?: boolean;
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
									{p.access === "none" && (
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
			{onChange && (
				<form
					className="flex gap-2 p-3"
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
						<Plus />
						Add a path
					</Button>
				</form>
			)}
			{writable.length > 0 && (
				<div
					role="status"
					className="m-3 border border-warning border-dashed bg-warning/8 px-3.5 py-2.5"
				>
					<b>Read and write on {writable.map((p) => p.path).join(", ")}:</b> its
					agents could create, change and delete files there. Each write keeps
					what it replaced, so it can be undone from Activity.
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
				<span className="text-muted-foreground text-sm">
					Paths not listed are None
				</span>
			}
		>
			<div className="border">{body}</div>
		</StepPanel>
	);
}
