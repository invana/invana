/**
 * Settings › Connections › Add a connection: every installed connector, read
 * from its manifest, under a heading per category, a card each: its mark,
 * title, summary, publisher and when it last changed. A card opens its form;
 * a connector that is Coming soon is drawn disabled and opens nothing. Opened
 * from New Graph it lists graph databases only, under a removable chip, until
 * **Show every connector**.
 */

import {
	AppliedFilters,
	BrandMark,
	CatalogCard,
	RecordHeader,
	SearchInput,
	SectionHeader,
} from "@invana/ui";
import { connectorIcon } from "@invana-studio/connector-icons";
import { useState } from "react";
import { ErrorAlert, Loading } from "@/app/states";
import { CATEGORIES, CATEGORY_ORDER, day } from "./categories";
import { useConnectors } from "./queries";

export function ConnectorCatalog({
	onPick,
	onBack,
	onlyGraphDatabases = false,
	onShowEvery,
}: {
	onPick: (kind: string) => void;
	onBack: () => void;
	/** List graph databases only, the way New Graph needs them. */
	onlyGraphDatabases?: boolean;
	onShowEvery?: () => void;
}) {
	const connectors = useConnectors();
	const [search, setSearch] = useState("");

	const needle = search.trim().toLowerCase();
	const shown = (connectors.data ?? [])
		.filter((c) => !onlyGraphDatabases || c.category === "graph-database")
		.filter((c) =>
			[c.title, c.summary, c.protocol].some((text) =>
				text.toLowerCase().includes(needle),
			),
		);
	const groups = CATEGORY_ORDER.map((category) => ({
		category,
		cards: shown.filter((c) => c.category === category),
	})).filter((g) => g.cards.length > 0);

	return (
		<div className="flex flex-col gap-4">
			<RecordHeader
				variant="page"
				crumbs={[{ label: "Connections", onClick: onBack }, "Add a connection"]}
			/>
			<div className="w-72">
				<SearchInput
					aria-label="Search connectors"
					placeholder="Search connectors"
					value={search}
					onChange={setSearch}
				/>
			</div>

			{onlyGraphDatabases && (
				<div className="flex flex-col gap-2">
					<AppliedFilters
						filters={[
							{
								field: "category",
								title: "Category",
								value: "graph-database",
								label: "Graph databases",
							},
						]}
						onRemove={onShowEvery}
					/>
					<p className="text-muted-foreground text-sm">
						A Graph is held by a graph database. SQL and files are added later,
						as sources of a model.{" "}
						<button
							type="button"
							className="underline underline-offset-2"
							onClick={onShowEvery}
						>
							Show every connector
						</button>
					</p>
				</div>
			)}

			{connectors.isError ? (
				<ErrorAlert
					error={connectors.error}
					onRetry={() => void connectors.refetch()}
				/>
			) : connectors.isPending ? (
				<Loading />
			) : (
				<>
					{groups.map(({ category, cards }) => (
						<section key={category} className="flex flex-col gap-2">
							<SectionHeader
								title={CATEGORIES[category]}
								count={cards.length}
								bare
								className="uppercase"
							/>
							<div className="grid grid-cols-2 gap-2 lg:grid-cols-3">
								{cards.map((c) => (
									<CatalogCard
										key={c.kind}
										media={
											<BrandMark
												name={c.title}
												src={connectorIcon(c.kind, c.icon)}
												size="lg"
											/>
										}
										title={c.title}
										description={c.summary}
										meta={
											c.coming_soon || !c.released
												? ["Coming soon"]
												: [`By ${c.publisher}`, `Updated ${day(c.released)}`]
										}
										disabled={c.coming_soon}
										onClick={() => onPick(c.kind)}
									/>
								))}
							</div>
						</section>
					))}
					{shown.length === 0 && (
						<p className="p-4 text-muted-foreground">
							No connector matches “{search}”.
						</p>
					)}
				</>
			)}
		</div>
	);
}
