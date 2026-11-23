/**
 * Settings › Connections › New connection: the installed connectors as cards,
 * read from their manifests. Picking one opens its form. A category switch
 * appears once more than one category is installed.
 */

import {
	BrandMark,
	CatalogCard,
	RecordHeader,
	SearchInput,
	SegmentedControl,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { type Connector, useConnectors } from "./queries";

const CATEGORIES: Record<Connector["category"], string> = {
	"graph-database": "Graph databases",
	tools: "Tools",
};
const PROTOCOLS: Record<Connector["protocol"], string> = {
	cypher: "Cypher",
	gremlin: "Gremlin",
	mcp: "MCP",
	http: "HTTP",
	smtp: "SMTP",
};
const ALL = "all";

export function ConnectorCatalog({
	onPick,
	onBack,
}: {
	onPick: (kind: string) => void;
	onBack: () => void;
}) {
	const connectors = useConnectors();
	const [search, setSearch] = useState("");
	const [category, setCategory] = useState(ALL);

	const categories = [
		...new Set(connectors.data?.map((c) => c.category) ?? []),
	];
	const needle = search.trim().toLowerCase();
	const shown = (connectors.data ?? []).filter(
		(c) =>
			(category === ALL || c.category === category) &&
			[c.title, c.summary, c.protocol].some((text) =>
				text.toLowerCase().includes(needle),
			),
	);

	return (
		<div className="space-y-4">
			<RecordHeader
				variant="page"
				crumbs={[{ label: "Connections", onClick: onBack }, "New connection"]}
			/>
			<div className="flex flex-wrap items-center gap-2">
				<SearchInput
					aria-label="Search connectors"
					placeholder="Search connectors"
					value={search}
					onChange={setSearch}
				/>
				{categories.length > 1 && (
					<SegmentedControl
						className="shrink-0"
						aria-label="Category"
						options={[
							{ value: ALL, label: "All" },
							...categories.map((c) => ({ value: c, label: CATEGORIES[c] })),
						]}
						value={category}
						onValueChange={setCategory}
					/>
				)}
			</div>

			{connectors.isError ? (
				<p role="alert" className="text-destructive">
					{problemMessage(connectors.error)}
				</p>
			) : connectors.isPending ? (
				<div className="flex justify-center p-8">
					<Spinner />
				</div>
			) : (
				<div className="grid gap-1 md:grid-cols-2">
					{shown.map((c) => (
						<CatalogCard
							key={c.kind}
							media={<BrandMark name={c.title} src={c.icon} size="lg" />}
							title={c.title}
							description={c.summary}
							meta={[
								PROTOCOLS[c.protocol],
								`By ${c.publisher}`,
								c.connections > 0 && `${c.connections} connected`,
							]}
							onClick={() => onPick(c.kind)}
						/>
					))}
					{shown.length === 0 && (
						<p className="p-4 text-muted-foreground">
							No connector matches “{search}”.
						</p>
					)}
				</div>
			)}
		</div>
	);
}
