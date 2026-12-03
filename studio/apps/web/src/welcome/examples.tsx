/**
 * The five examples on the Welcome wizard's right half: real design-kit components over fixed, invented data.
 *
 * | Rule | Detail |
 * |---|---|
 * | Inert | nothing in an example reads the engine or can be used; `Example` makes it `inert` |
 * | Numbered | a `Marker` carries the number of the pointer on the left that names that part |
 * | Invented | every figure and name is an example; none is read from anywhere |
 */
import { Checkbox, Input, Textarea } from "@invana/forms";
import {
	Badge,
	Button,
	MetricGrid,
	MetricTile,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Send } from "lucide-react";
import type { ReactNode } from "react";

/** The frame every example sits in: inert, labelled, and tagged as an example. */
export function Example({
	label,
	children,
}: {
	label: string;
	children: ReactNode;
}) {
	return (
		// biome-ignore lint/a11y/useSemanticElements: a disabled fieldset would fade the kit's controls; `inert` leaves them as they look
		<div
			role="group"
			aria-label={`Example of ${label}`}
			inert
			className="flex flex-col gap-4 rounded-control border border-border bg-card p-5"
		>
			{children}
		</div>
	);
}

/** A part of the example, with the number of the pointer that names it. */
function Part({
	n,
	children,
	className = "",
}: {
	n: number;
	children: ReactNode;
	className?: string;
}) {
	return (
		<div
			className={`relative flex flex-col gap-2.5 rounded-control border border-border bg-background p-3.5 ${className}`}
		>
			<span
				aria-hidden="true"
				className="absolute -top-2.5 -right-2.5 flex size-5 items-center justify-center rounded-full bg-primary font-semibold text-primary-foreground text-xs ring-4 ring-card"
			>
				{n}
			</span>
			{children}
		</div>
	);
}

function Heading({ title, side }: { title: string; side?: ReactNode }) {
	return (
		<div className="flex items-center gap-2">
			<span className="grow font-semibold">{title}</span>
			{side}
		</div>
	);
}

function Field({ label, value }: { label: string; value: string }) {
	return (
		<div className="flex flex-col gap-1.5 text-muted-foreground text-sm">
			{label}
			<Input aria-label={label} defaultValue={value} readOnly tabIndex={-1} />
		</div>
	);
}

function Code({ children }: { children: string }) {
	return (
		<pre className="m-0 whitespace-pre-wrap rounded-control border border-border bg-muted p-2.5 font-mono text-sm">
			{children}
		</pre>
	);
}

function Choice({
	title,
	body,
	on,
}: {
	title: string;
	body: string;
	on?: boolean;
}) {
	return (
		<span
			className={`flex flex-col gap-1 rounded-control border p-2.5 ${on ? "border-primary bg-secondary" : "border-border bg-card"}`}
		>
			<span className="flex items-center gap-1.5 font-semibold">
				<span
					aria-hidden="true"
					className={`size-3.5 rounded-full border ${on ? "border-primary bg-primary" : "border-border"}`}
				/>
				{title}
			</span>
			<span className="text-muted-foreground text-sm">{body}</span>
		</span>
	);
}

export function GovernExample() {
	return (
		<Example label="governed access">
			<Part n={1}>
				<Heading
					title="New World"
					side={
						<Badge variant="outline" size="sm">
							Draft
						</Badge>
					}
				/>
				<div className="grid grid-cols-2 gap-3">
					<Field label="Name" value="EU analysts" />
					<Field label="Time window" value="Last 12 months" />
				</div>
				<div className="flex flex-wrap items-center gap-1.5 text-muted-foreground text-sm">
					Sees
					<Badge variant="outline" size="sm">
						Air travel
					</Badge>
					<Badge variant="outline" size="sm">
						Finance
					</Badge>
					<Badge variant="outline" size="sm">
						Map · Europe
					</Badge>
				</div>
			</Part>
			<Part n={2}>
				<Heading
					title="Guardrails"
					side={
						<Button variant="outline" size="xs">
							Add a Guardrail
						</Button>
					}
				/>
				<div className="rounded-control border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Target</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Rule</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{[
								["salary", "Property", "Mask as •••", "success"],
								["passport_no", "Property", "Never leaves", "warning"],
								["pii", "Tag", "Mask as •••", "success"],
							].map(([target, kind, rule, tone]) => (
								<TableRow key={target}>
									<TableCell className="font-mono">{target}</TableCell>
									<TableCell>{kind}</TableCell>
									<TableCell>
										<Badge
											variant="soft"
											size="sm"
											tone={tone as "success" | "warning"}
										>
											{rule}
										</Badge>
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</Part>
			<Part n={3}>
				<span className="text-muted-foreground text-sm">
					The same rules apply to
				</span>
				<div className="flex flex-wrap gap-1.5">
					{["Queries", "Records", "Loads", "Boards"].map((place) => (
						<Badge key={place} variant="soft" size="sm" tone="info">
							{place}
						</Badge>
					))}
				</div>
			</Part>
		</Example>
	);
}

export function ConnectExample() {
	return (
		<Example label="connecting a graph database">
			<Part n={1}>
				<Heading title="Add a connection" />
				<div className="grid grid-cols-5 gap-2">
					<Choice title="Neo4j" body="Cypher" on />
					<Choice title="Memgraph" body="Cypher" />
					<Choice title="ArcadeDB" body="Gremlin" />
					<Choice title="JanusGraph" body="Gremlin" />
					<Choice title="TinkerGraph" body="Gremlin" />
				</div>
			</Part>
			<Part n={2}>
				<div className="grid grid-cols-2 gap-3">
					<Field label="Name" value="airways" />
					<Field label="Address" value="bolt://localhost:7687" />
				</div>
			</Part>
			<Part n={3}>
				<div className="flex items-center gap-2.5">
					<Button size="sm">Test connection</Button>
					<StatusDot tone="success" size="xs" />
					<span className="text-muted-foreground">Connected, healthy</span>
				</div>
			</Part>
		</Example>
	);
}

export function ModelExample() {
	return (
		<Example label="drafting a model">
			<Part n={1}>
				<Heading
					title="New model in airways"
					side={
						<Badge variant="soft" size="sm" tone="info">
							Opens as a draft
						</Badge>
					}
				/>
				<div className="grid grid-cols-2 gap-3">
					<Field label="Name" value="Fleet" />
					<Field label="Description" value="Aircraft and the routes they fly" />
				</div>
				<span className="text-muted-foreground text-sm">Start from</span>
				<div className="grid grid-cols-4 gap-2">
					<Choice title="Blank" body="An empty draft." />
					<Choice title="A file" body="LinkML, OWL or RDFS." />
					<Choice title="A starter" body="Copy a bundled model." />
					<Choice
						title="From the data"
						body="Draft types from the database."
						on
					/>
				</div>
			</Part>
			<Part n={2}>
				<Heading
					title="Labels to read from airways"
					side={
						<span className="text-muted-foreground text-sm">3 of 4 picked</span>
					}
				/>
				<div className="grid grid-cols-2 gap-x-4 gap-y-1.5">
					{[
						["Aircraft", "1,204 nodes", true],
						["Operator", "311 nodes", true],
						["Engine", "2,980 nodes", true],
						["Tmp_Import", "18 nodes", false],
					].map(([name, count, on]) => (
						<span key={String(name)} className="flex items-center gap-2">
							<Checkbox defaultChecked={Boolean(on)} tabIndex={-1} />
							<span className="grow font-mono">{name}</span>
							<span className="text-muted-foreground text-sm">{count}</span>
						</span>
					))}
				</div>
			</Part>
			<Part n={3}>
				<div className="flex items-center gap-2">
					<span className="grow text-muted-foreground text-sm">
						Nothing is live until you publish.
					</span>
					<Button variant="outline" size="sm">
						Cancel
					</Button>
					<Button size="sm">Draft from the data</Button>
				</div>
			</Part>
		</Example>
	);
}

export function AskExample() {
	return (
		<Example label="asking the assistant">
			<Part n={1}>
				<Heading title="Ask airways" />
				<Textarea
					rows={2}
					defaultValue="Which airports have the most routes?"
					readOnly
					tabIndex={-1}
				/>
				<div className="flex justify-end">
					<Button size="sm">
						<Send />
						Ask
					</Button>
				</div>
			</Part>
			<Part n={2}>
				<Heading
					title="Busiest airports"
					side={
						<Badge variant="outline" size="sm">
							Live · read in 1.2 s
						</Badge>
					}
				/>
				<MetricGrid>
					<MetricTile label="Airports" value="3,504" caption="in the Graph" />
					<MetricTile label="Routes" value="50,637" caption="read live" />
					<MetricTile label="Busiest" value="ATL" caption="232 routes" />
				</MetricGrid>
				<div className="rounded-control border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Code</TableHead>
								<TableHead>Airport</TableHead>
								<TableHead>Routes</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{[
								["ATL", "Atlanta", "232"],
								["ORD", "Chicago", "198"],
								["DFW", "Dallas–Fort Worth", "184"],
							].map(([code, name, routes]) => (
								<TableRow key={code}>
									<TableCell className="font-mono font-semibold">
										{code}
									</TableCell>
									<TableCell>{name}</TableCell>
									<TableCell>{routes}</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</Part>
			<Part n={3}>
				<div className="flex flex-wrap items-center gap-2">
					Atlanta leads with
					<Badge variant="soft" size="sm" tone="info">
						232 · panel 1
					</Badge>
					routes, ahead of Chicago.
				</div>
			</Part>
		</Example>
	);
}

export function TraceExample() {
	return (
		<Example label="a conversation's trace">
			<Part n={1}>
				<Heading
					title="Which airports have the most routes?"
					side={
						<Badge variant="soft" size="sm" tone="success">
							Completed
						</Badge>
					}
				/>
				<Badge variant="soft" size="sm" tone="warning" className="self-start">
					Example only · needs Access activity, not built yet
				</Badge>
				<span className="text-muted-foreground text-sm">
					Conversation · 4 steps · asked by you · 4,120 tokens in, 612 out
				</span>
			</Part>
			<Part n={2}>
				<Heading
					title="Steps"
					side={
						<span className="text-muted-foreground text-sm">
							click a step to see what it was sent
						</span>
					}
				/>
				<div className="rounded-control border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>#</TableHead>
								<TableHead>Step</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Tokens in / out</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{[
								["1", "Plan the question", "LLM call", "1,840 / 210"],
								["▸ 2", "run_query", "Tool call", "–"],
								["3", "read_model", "Tool call", "–"],
								["4", "Write the narrative", "LLM call", "2,280 / 402"],
							].map(([n, step, kind, tokens]) => (
								<TableRow key={n}>
									<TableCell
										className={n.startsWith("▸") ? "font-semibold" : ""}
									>
										{n}
									</TableCell>
									<TableCell
										className={kind === "Tool call" ? "font-mono" : ""}
									>
										{step}
									</TableCell>
									<TableCell>
										<Badge variant="outline" size="sm">
											{kind}
										</Badge>
									</TableCell>
									<TableCell>{tokens}</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</Part>
			<Part n={3}>
				<Heading
					title="Step 2 · Tool call · run_query"
					side={
						<Badge variant="soft" size="sm" tone="warning">
							1 field masked by a Guardrail
						</Badge>
					}
				/>
				<span className="text-muted-foreground text-sm">Sent to the tool</span>
				<Code>
					{
						"graph: airways\nquery: MATCH (a:Airport)-[r:ROUTE]->()\n       RETURN a.code, count(r) AS routes, a.contact\n       ORDER BY routes DESC LIMIT 3"
					}
				</Code>
				<span className="text-muted-foreground text-sm">Came back</span>
				<Code>{"ATL  232  •••\nORD  198  •••\nDFW  184  •••"}</Code>
				<div className="flex flex-wrap items-center gap-1.5 text-muted-foreground text-sm">
					Then sent on to the LLM in step 4:
					<Badge variant="outline" size="sm">
						3 rows · 2 fields
					</Badge>
					<Badge variant="soft" size="sm" tone="success">
						contact never left
					</Badge>
				</div>
			</Part>
		</Example>
	);
}
