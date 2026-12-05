/**
 * The pieces every Access and Agents page is drawn with, as the boards draw them: compositions of kit parts and tokens.
 *
 * | Piece | Shows |
 * |---|---|
 * | `when` | a time the engine stored: the time alone today, else the date and time |
 * | `PageHeader` | a page's header strip: its icon, name, one muted line, its actions |
 * | `StripTabs` | a page's tabs, underlined, each with a muted count (`Models 1 model`) |
 * | `PolicyName` | a policy inline, shield and bold name: `job 🛡 Summariser`; a link with `to`, a button with `onOpen` |
 * | `TableSection` | a titled table on a page: its title, a muted aside, the bordered table |
 * | `Note` | one bordered line of help or warning, with its icon |
 */

import { linkVariants, Tabs, TabsList, TabsTrigger } from "@invana/ui";
import { Shield } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** A time the engine stored: the time alone today, else the date and time. */
export function when(iso: string) {
	const at = new Date(iso);
	return at.toDateString() === new Date().toDateString()
		? at.toLocaleTimeString(undefined, { timeStyle: "short" })
		: at.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** A page's header strip: its icon, name, one muted line, and its actions at the right. */
export function PageHeader({
	/** Left out: the shield; `null`: none. */
	icon,
	title,
	lead,
	actions,
}: {
	icon?: ReactNode;
	title: ReactNode;
	lead?: ReactNode;
	actions?: ReactNode;
}) {
	return (
		<header className="flex min-h-[52px] shrink-0 flex-wrap items-center gap-2.5 border-b bg-card px-6 py-2.5 [&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-muted-foreground">
			{icon === undefined ? <Shield aria-hidden /> : icon}
			<h1 className="font-semibold text-[22px]">{title}</h1>
			{lead && <span className="text-muted-foreground text-sm">{lead}</span>}
			<span className="flex-1" />
			{actions && <span className="flex items-center gap-2">{actions}</span>}
		</header>
	);
}

export interface StripTab {
	key: string;
	label: ReactNode;
	/** Muted after the label: `1 model`, `3 tools`. */
	count?: ReactNode;
}

/** A page's tabs: the kit's underline strip, each tab with a muted count (`Models 1 model`). */
export function StripTabs({
	tabs,
	value,
	onValueChange,
}: {
	tabs: StripTab[];
	value: string;
	onValueChange: (key: string) => void;
}) {
	return (
		<Tabs variant="underline" value={value} onValueChange={onValueChange}>
			<TabsList>
				{tabs.map((t) => (
					<TabsTrigger key={t.key} value={t.key} count={t.count}>
						{t.label}
					</TabsTrigger>
				))}
			</TabsList>
		</Tabs>
	);
}

/** A policy inline, as a sentence names it: the shield and its name in bold. */
export function PolicyName({
	name,
	to,
	onOpen,
}: {
	name: string;
	/** The policy's page: the name is a link there. */
	to?: string;
	onOpen?: () => void;
}) {
	const body = (
		<>
			<Shield className="size-3 shrink-0 text-muted-foreground" aria-hidden />
			<b>{name}</b>
		</>
	);
	if (to)
		return (
			<Link
				to={to}
				className={`${linkVariants()} inline-flex items-center gap-1.5 whitespace-nowrap`}
			>
				{body}
			</Link>
		);
	return onOpen ? (
		<button
			type="button"
			onClick={onOpen}
			className="inline-flex items-center gap-1.5 whitespace-nowrap hover:underline"
		>
			{body}
		</button>
	) : (
		<span className="inline-flex items-center gap-1.5 whitespace-nowrap">
			{body}
		</span>
	);
}

/** A titled table on a page: `Models`, a muted aside, then the table in its border. */
export function TableSection({
	title,
	aside,
	body = "table",
	children,
}: {
	title: ReactNode;
	aside?: ReactNode;
	/** `table`: in a border, edge to edge · `card`: in a border with padding · `plain`: as it is. */
	body?: "table" | "card" | "plain";
	children: ReactNode;
}) {
	return (
		<section className="flex min-w-0 flex-col gap-2">
			<div className="flex items-center gap-2">
				<h2 className="font-semibold text-base">{title}</h2>
				{aside && (
					<span className="text-muted-foreground text-sm">{aside}</span>
				)}
			</div>
			{body === "plain" ? (
				children
			) : (
				<div
					className={
						body === "card"
							? "flex flex-col gap-3 border bg-card px-3.5 py-3"
							: "overflow-x-auto border"
					}
				>
					{children}
				</div>
			)}
		</section>
	);
}

/** One bordered line of help or warning, with its icon. */
export function Note({
	icon,
	children,
}: {
	icon: ReactNode;
	children: ReactNode;
}) {
	return (
		<div className="flex items-start gap-2 border px-3 py-2 text-muted-foreground text-sm [&>svg]:size-3.5 [&>svg]:shrink-0">
			{icon}
			<span>{children}</span>
		</div>
	);
}
