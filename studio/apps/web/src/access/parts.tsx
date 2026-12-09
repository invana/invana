/**
 * The pieces every Access policy page shares, each a composition of kit parts.
 *
 * | Piece | Shows |
 * |---|---|
 * | `KIND` | a destination's or sees-nothing item's kind in words |
 * | `DestinationChip` | an LLM provider or MCP server: its name, kind, and Private or Cloud |
 * | `AgentChip` | an agent, by name |
 * | `PlaceTag` | where a destination is: Private or Cloud |
 * | `SeesNothingTag` | the dashed warning tag of something nothing reaches |
 * | `Named` | a thing named inline: icon, mono name, muted kind, a tag |
 * | `Suggested` | the **suggested** mark on a drafted row, with the words it came from |
 * | `ChoiceList` | a checkbox card per thing a policy may cover: a model, a file store, an MCP server |
 * | `StepPanel` | one bordered part of an Access page: its eyebrow (`1 · Which models`), a hint, its body |
 * | `RemovableChip` | a thing a policy covers, with × to drop it: `Sees case-files › CaseFiles ×` |
 * | `ChoiceDialog` | a `ChoiceList` in a modal, for picking one thing (a destination's cap) |
 * | `ChoicePopover` | a `ChoiceList` in a popover under its **+ Add** button: each toggle applies at once |
 * | `LevelMenu` | a level as a coloured chip that opens the ladder: `Fields not listed are [Metadata only ▾]` |
 * | `AddMenu` | a ghost **+ Add a field** that opens the things it can add |
 * | `SWATCH` | a rung's tone as a swatch and as text |
 * | `modelLabel` | `Graph › Model` |
 * | `TOOL_MODES` · `ModeBadge` | a tool's mode, Allow · Ask · Deny: the three-way control's options, and as a badge |
 */

import { Checkbox } from "@invana/forms";
import {
	ACCESS_LADDERS,
	type AccessLadder,
	type AccessTone,
	Badge,
	Button,
	cn,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuTrigger,
	Eyebrow,
	linkVariants,
	Popover,
	PopoverContent,
	PopoverTrigger,
	type SegmentedOption,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
} from "@invana/ui";
import type { components } from "@invana-studio/api-client";
import { Bot, ChevronDown, Cloud, EyeOff, Plus, Server, X } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** What a job lets one tool do. */
export type ToolMode = components["schemas"]["Mode"];

/** A tool's mode as the three-way control offers it, each in its own tone. */
export const TOOL_MODES: (SegmentedOption & { value: ToolMode })[] = [
	{ value: "allow", label: "Allow", tone: "success" },
	{ value: "ask", label: "Ask", tone: "warning" },
	{ value: "deny", label: "Deny", tone: "destructive" },
];

/** A tool's mode as a badge, in the control's tone: `Ask`. */
export function ModeBadge({ mode }: { mode: ToolMode }) {
	const m = TOOL_MODES.find((o) => o.value === mode);
	return (
		<Badge variant="soft" size="xs" tone={m?.tone}>
			{m?.label ?? mode}
		</Badge>
	);
}

export const KIND: Record<string, string> = {
	agent: "agent",
	llm: "LLM provider",
	mcp: "MCP server",
};

export const modelLabel = (graph: string, model: string) =>
	`${graph} › ${model}`;

/** Where a destination is: Private in green with a server, Cloud in amber with a cloud. */
export function PlaceTag({ isPrivate }: { isPrivate: boolean }) {
	const Icon = isPrivate ? Server : Cloud;
	return (
		<span
			className={cn(
				"inline-flex h-5 items-center gap-1 whitespace-nowrap rounded-control border px-1.5 text-xs",
				isPrivate
					? "border-success text-success"
					: "border-warning text-warning",
			)}
		>
			<Icon className="size-3 shrink-0" aria-hidden />
			{isPrivate ? "Private" : "Cloud"}
		</span>
	);
}

/** Nothing reaches it: no values, no field names, no files, no tools. A dashed warning tag. */
export function SeesNothingTag() {
	return (
		<span className="inline-flex h-6 items-center gap-1.5 whitespace-nowrap rounded-control border border-warning border-dashed px-2 text-sm text-warning">
			<EyeOff className="size-3 shrink-0" aria-hidden />
			Sees nothing
		</span>
	);
}

/** A thing named inline, as a sentence names it: its icon, the name in mono, its kind small and muted, a tag. */
export function Named({
	icon,
	name,
	kind,
	tag,
}: {
	icon: ReactNode;
	name: string;
	kind?: string;
	tag?: ReactNode;
}) {
	return (
		<span className="inline-flex items-center gap-1.5 whitespace-nowrap [&>svg]:size-3 [&>svg]:shrink-0 [&>svg]:text-muted-foreground">
			{icon}
			<span className="font-mono">{name}</span>
			{kind && <span className="text-muted-foreground text-xs">{kind}</span>}
			{tag}
		</span>
	);
}

/** An LLM provider or MCP server: its name, kind, and Private or Cloud. */
export function DestinationChip({
	name,
	kind,
	isPrivate,
}: {
	name: string;
	/** `llm` or `mcp`; unknown when the engine does not say. */
	kind?: string;
	isPrivate?: boolean | null;
}) {
	return (
		<Named
			icon={<Server aria-hidden />}
			name={name}
			kind={kind ? KIND[kind] : undefined}
			tag={isPrivate == null ? undefined : <PlaceTag isPrivate={isPrivate} />}
		/>
	);
}

/** An agent, by name; with `to`, a link to its page. */
export function AgentChip({ name, to }: { name: string; to?: string }) {
	const chip = <Named icon={<Bot aria-hidden />} name={name} kind="agent" />;
	return to ? (
		<Link to={to} className={linkVariants()}>
			{chip}
		</Link>
	) : (
		chip
	);
}

/** A drafted row's mark, with the words in the instructions it came from. */
export function Suggested({ why }: { why: string | undefined }) {
	if (why === undefined) return null;
	return (
		<Tooltip>
			<TooltipTrigger asChild>
				<Badge variant="soft" size="xs" tone="info">
					suggested
				</Badge>
			</TooltipTrigger>
			{why && <TooltipContent>“{why}”</TooltipContent>}
		</Tooltip>
	);
}

export interface Choice {
	id: string;
	label: ReactNode;
	/** One muted fact after the label: `S3`, `4 tools`. */
	hint?: ReactNode;
	/** The words a drafted choice came from; `undefined` when it was not suggested. */
	why?: string;
	/** At the card's right, in place of the suggested mark: a short verdict, `more than it needs`. */
	aside?: ReactNode;
	checked: boolean;
}

export function ChoiceList({
	choices,
	onToggle,
	empty,
}: {
	choices: Choice[];
	/** Left out: read-only. */
	onToggle?: (id: string, on: boolean) => void;
	empty: string;
}) {
	if (choices.length === 0)
		return <p className="text-muted-foreground text-sm">{empty}</p>;
	return (
		<ul className="flex flex-col gap-2">
			{choices.map((c) => {
				const id = `choice-${c.id}`;
				return (
					<li key={c.id}>
						<label
							htmlFor={id}
							className={cn(
								"grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-2.5 rounded-control border px-2.5 py-2",
								c.checked && "border-primary bg-secondary",
								onToggle && "cursor-pointer",
							)}
						>
							<Checkbox
								id={id}
								checked={c.checked}
								disabled={!onToggle}
								onCheckedChange={(on) => onToggle?.(c.id, on === true)}
							/>
							<span className="flex min-w-0 flex-col gap-0.5">
								<span className="truncate font-semibold">{c.label}</span>
								{c.hint && (
									<span className="text-muted-foreground text-sm">
										{c.hint}
									</span>
								)}
							</span>
							{c.aside ?? <Suggested why={c.why} />}
						</label>
					</li>
				);
			})}
		</ul>
	);
}

/** One bordered part of a New policy step, under its eyebrow: `1 · Which models · every Graph`. */
export function StepPanel({
	title,
	hint,
	aside,
	children,
}: {
	title: ReactNode;
	/** One muted line under the title: what is left out. */
	hint?: ReactNode;
	/** At the eyebrow's right: a control that applies to the whole panel. */
	aside?: ReactNode;
	children: ReactNode;
}) {
	return (
		<section className="flex min-w-0 flex-col gap-2 border bg-card px-4 py-3.5">
			<div className="flex flex-wrap items-center gap-2">
				{/* max-w-full lets the kit's truncation work in the wrapping row; the full words stay in the tooltip. */}
				<Eyebrow
					className="min-w-0 max-w-full"
					title={typeof title === "string" ? title : undefined}
				>
					{title}
				</Eyebrow>
				{aside && <span className="ml-auto">{aside}</span>}
			</div>
			{hint && <span className="text-muted-foreground text-sm">{hint}</span>}
			{children}
		</section>
	);
}

/**
 * A tab's **+ Add**: the choices in a modal; each toggle applies at once, Done closes it. With `action`, a
 * pick applies only on that button, so the footer is Cancel and the action instead.
 */
export function ChoiceDialog({
	title,
	note,
	onClose,
	action,
	children,
}: {
	title: string;
	/** What a choice added starts at. */
	note: string;
	onClose: () => void;
	/** The button that applies the pick; none: each choice applies as it is toggled. */
	action?: ReactNode;
	children: ReactNode;
}) {
	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<DialogHeader>
					<DialogTitle>{title}</DialogTitle>
					<DialogDescription>{note}</DialogDescription>
				</DialogHeader>
				{children}
				<DialogFooter>
					{action ? (
						<>
							<Button variant="outline" onClick={onClose}>
								Cancel
							</Button>
							{action}
						</>
					) : (
						<Button onClick={onClose}>Done</Button>
					)}
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}

/** A thing a policy covers, with × to drop it: `case-files › CaseFiles ×`. */
export function RemovableChip({
	icon,
	label,
	hint,
	onRemove,
}: {
	icon?: ReactNode;
	label: ReactNode;
	hint?: ReactNode;
	/** Left out: read-only, no ×. */
	onRemove?: () => void;
}) {
	return (
		<span className="inline-flex h-7 max-w-full items-center gap-1.5 whitespace-nowrap rounded-control border border-primary bg-secondary px-2.5 [&>svg]:size-3.5 [&>svg]:shrink-0 [&>svg]:text-muted-foreground">
			{icon}
			<b
				className="max-w-40 shrink-0 truncate"
				title={typeof label === "string" ? label : undefined}
			>
				{label}
			</b>
			{hint && (
				<span
					className="min-w-0 truncate text-muted-foreground text-sm"
					title={typeof hint === "string" ? hint : undefined}
				>
					{hint}
				</span>
			)}
			{onRemove && (
				<button
					type="button"
					aria-label={`Drop ${typeof label === "string" ? label : "it"}`}
					className="shrink-0 text-muted-foreground hover:text-foreground"
					onClick={onRemove}
				>
					<X className="size-3.5" />
				</button>
			)}
		</span>
	);
}

/** A rung's colour as a swatch and as text: the tone the kit gives it, never chosen here. */
export const SWATCH: Record<AccessTone, { bg: string; text: string }> = {
	foreground: { bg: "bg-foreground", text: "text-foreground" },
	destructive: { bg: "bg-destructive", text: "text-destructive" },
	muted: { bg: "bg-muted-foreground", text: "text-muted-foreground" },
	info: { bg: "bg-info", text: "text-info" },
	warning: { bg: "bg-warning", text: "text-warning" },
};

/** A level as a coloured chip with a chevron; it opens the ladder to pick another. Read-only without `onChange`. */
export function LevelMenu({
	ladder,
	value,
	onChange,
	label,
}: {
	ladder: AccessLadder;
	value: string;
	onChange?: (level: string) => void;
	/** The accessible name: what the level is of. */
	label: string;
}) {
	const rungs = ACCESS_LADDERS[ladder];
	const rung = rungs.find((r) => r.level === value) ?? rungs[0];
	const chip = (
		<b className={rung ? SWATCH[rung.tone].text : undefined}>
			{rung?.label ?? value}
		</b>
	);
	if (!onChange)
		return (
			<span className="inline-flex h-6 items-center rounded-control border px-2 text-sm">
				{chip}
			</span>
		);
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button size="xs" variant="outline" aria-label={label}>
					{chip}
					<ChevronDown className="text-muted-foreground" />
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="start">
				<DropdownMenuRadioGroup value={value} onValueChange={onChange}>
					{rungs.map((r) => (
						<DropdownMenuRadioItem key={r.level} value={r.level}>
							<b className={SWATCH[r.tone].text}>{r.label}</b>
						</DropdownMenuRadioItem>
					))}
				</DropdownMenuRadioGroup>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

/** A ghost **+ Add …** that opens the things it can add; picking one adds it. */
export function AddMenu({
	label,
	items,
	onAdd,
}: {
	label: string;
	items: string[];
	onAdd: (item: string) => void;
}) {
	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button size="xs" variant="ghost">
					<Plus />
					{label}
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="start" className="max-h-72 overflow-auto">
				{items.map((i) => (
					<DropdownMenuItem
						key={i}
						className="font-mono"
						onSelect={() => onAdd(i)}
					>
						{i}
					</DropdownMenuItem>
				))}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

/**
 * A tab's **+ Add**: a button that opens the choices in a popover under it, titled, with a note on what a choice
 * starts at; each toggle applies at once.
 */
export function ChoicePopover({
	trigger,
	title,
	note,
	children,
}: {
	/** The button that opens it. */
	trigger: ReactNode;
	title: ReactNode;
	note?: ReactNode;
	children: ReactNode;
}) {
	return (
		<Popover>
			<PopoverTrigger asChild>{trigger}</PopoverTrigger>
			<PopoverContent align="start" className="flex w-[400px] flex-col gap-3">
				{/* max-w-full lets the kit's truncation work in the wrapping row; the full words stay in the tooltip. */}
				<Eyebrow
					className="min-w-0 max-w-full"
					title={typeof title === "string" ? title : undefined}
				>
					{title}
				</Eyebrow>
				<div className="max-h-[360px] overflow-auto">{children}</div>
				{note && <p className="text-muted-foreground text-sm">{note}</p>}
			</PopoverContent>
		</Popover>
	);
}
