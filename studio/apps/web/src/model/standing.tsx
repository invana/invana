/**
 * Where a type or property stands: its status badge, its tags, and the two
 * header controls that change them in the draft, Status (a menu) and Tags (a
 * popover). `approved` is the default and draws no badge; `deprecated` is
 * warned of, never refused.
 */

import { TagsInput } from "@invana/forms";
import {
	Alert,
	AlertDescription,
	Badge,
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuTrigger,
	Popover,
	PopoverContent,
	PopoverTrigger,
} from "@invana/ui";
import { ChevronDown, Tag } from "lucide-react";
import { type Status, useTags } from "./queries";

const STATUSES: Status[] = ["proposed", "approved", "deprecated"];
const TONE = {
	proposed: "info",
	approved: "success",
	deprecated: "warning",
} as const;

/** A tag, as the engine takes one. */
export const TAG = /^[a-z][a-z0-9_-]{0,31}$/;
export const MAX_TAGS = 16;

/** The status as a badge; `approved` draws one only when `always` is set (a table column). */
export function StatusBadge({
	status,
	always = false,
}: {
	status: Status | undefined;
	always?: boolean;
}) {
	const s = status ?? "approved";
	if (s === "approved" && !always) return null;
	return (
		<Badge variant="soft" tone={TONE[s]}>
			{s}
		</Badge>
	);
}

/** Tags as outline chips. */
export function TagChips({ tags }: { tags: string[] | undefined }) {
	if (!tags?.length) return null;
	return (
		<span className="inline-flex flex-wrap gap-1">
			{tags.map((t) => (
				<Badge key={t} variant="outline" className="gap-1 font-normal">
					<Tag aria-hidden className="size-3 text-muted-foreground" />
					{t}
				</Badge>
			))}
		</span>
	);
}

/** The header's Status menu: picking one saves it to the draft. */
export function StatusMenu({
	status,
	onChange,
}: {
	status: Status | undefined;
	onChange: (status: Status) => void;
}) {
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="ghost" size="sm">
					Status <ChevronDown />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end">
				<DropdownMenuRadioGroup
					value={status ?? "approved"}
					onValueChange={(v) => onChange(v as Status)}
				>
					{STATUSES.map((s) => (
						<DropdownMenuRadioItem key={s} value={s}>
							{s}
						</DropdownMenuRadioItem>
					))}
				</DropdownMenuRadioGroup>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

/** A tags field offering the Graph's tags in use; used in the Tags popover and the property modal. */
export function TagsField({
	graph,
	id,
	value,
	onChange,
}: {
	graph: string;
	id?: string;
	value: string[];
	onChange: (tags: string[]) => void;
}) {
	const inUse = useTags(graph);
	return (
		<TagsInput
			id={id}
			value={value}
			onChange={onChange}
			suggestions={(inUse.data ?? []).map((t) => ({
				tag: t.tag,
				count: t.properties,
			}))}
			pattern={TAG}
			patternHint="Lowercase letters, digits, - and _"
			max={MAX_TAGS}
		/>
	);
}

/** The header's Tags popover: each add or remove saves to the draft. */
export function TagsPopover({
	graph,
	tags,
	onChange,
}: {
	graph: string;
	tags: string[] | undefined;
	onChange: (tags: string[]) => void;
}) {
	return (
		<Popover>
			<PopoverTrigger asChild>
				<Button variant="ghost" size="sm">
					<Tag /> Tags
				</Button>
			</PopoverTrigger>
			<PopoverContent align="end" className="flex w-80 flex-col gap-2">
				<label htmlFor="type-tags" className="font-semibold text-sm">
					Tags
				</label>
				<TagsField
					graph={graph}
					id="type-tags"
					value={tags ?? []}
					onChange={onChange}
				/>
				<p className="text-muted-foreground text-sm">
					A type's tags reach each of its properties, and its subtypes'.
				</p>
			</PopoverContent>
		</Popover>
	);
}

/** The note under a deprecated type's name. */
export function DeprecatedNote() {
	return (
		<Alert tone="warning" role="status">
			<AlertDescription>
				<b>Deprecated.</b> Explore marks panels that read it, the assistant does
				not use it, and a load into it warns. Nothing is refused.
			</AlertDescription>
		</Alert>
	);
}
