/**
 * The sign-in page: what Invana is on the left, the form on the right.
 *
 * A signed-in visitor is sent on to where they were going, or `/`. The left
 * panel hides on narrow screens so the form always fits.
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { ThemeSelector } from "@invana/themes";
import { Button, Eyebrow } from "@invana/ui";
import { connectorIcon } from "@invana-studio/connector-icons";
import {
	Activity,
	MessagesSquare,
	Monitor,
	Moon,
	Shapes,
	ShieldCheck,
	Sun,
} from "lucide-react";
import { useState } from "react";
import { type Location, Navigate, useLocation } from "react-router";
import { useAuth } from "./AuthProvider";
import { returnTo } from "./returnTo";
import { type HelpTopic, SignInHelp } from "./SignInHelp";

const FIELDS: FieldConfig[] = [
	{
		name: "username",
		type: "text",
		label: "Username",
		placeholder: "your-username",
		autoComplete: "username",
		autoFocus: true,
		rules: { required: "Enter your username." },
	},
	{
		name: "password",
		type: "password",
		label: "Password",
		placeholder: "••••••••••••",
		autoComplete: "current-password",
		rules: { required: "Enter your password." },
	},
];

const FEATURES = [
	{
		icon: ShieldCheck,
		title: "Governed AI access",
		blurb:
			"A policy decides what each agent sees and where it may send it, and every call is checked and recorded.",
	},
	{
		icon: Shapes,
		title: "Ontology editor",
		blurb:
			"Drafts, versions and diffs, LinkML · OWL · SHACL · RDF, and conformance that repairs drift.",
	},
	{
		icon: MessagesSquare,
		title: "Assistant and live boards",
		blurb:
			"Ask in plain words; get a live board of graphs, tables, maps and charts you can trace.",
	},
	{
		icon: Activity,
		title: "LLM observability",
		blurb:
			"Every LLM call, tool call and query traced, with usage per person, connection and model.",
	},
];

/** Every connector Invana ships, as its `kind` and name. */
const CONNECTORS = [
	{ name: "Neo4j", kind: "neo4j" },
	{ name: "Memgraph", kind: "memgraph" },
	{ name: "ArcadeDB", kind: "arcadedb" },
	{ name: "JanusGraph", kind: "janusgraph" },
	{ name: "TinkerGraph", kind: "tinkergraph" },
	{ name: "PostgreSQL", kind: "postgres" },
	{ name: "TimescaleDB", kind: "timescaledb" },
	{ name: "S3", kind: "s3" },
	{ name: "MCP", kind: "mcp-server" },
	{ name: "Tavily", kind: "tavily" },
	{ name: "Webhook", kind: "webhook" },
	{ name: "Email", kind: "email" },
	{ name: "Anthropic", kind: "anthropic" },
	{ name: "Ollama", kind: "ollama" },
	{ name: "LM Studio", kind: "lmstudio" },
];

/** A faint grid that fades toward the edges, and a glow behind the form. */
function Backdrop() {
	return (
		<>
			<div
				aria-hidden
				className="pointer-events-none absolute inset-0"
				style={{
					backgroundImage:
						"linear-gradient(to right, color-mix(in srgb, var(--color-border) 55%, transparent) 1px, transparent 1px), linear-gradient(to bottom, color-mix(in srgb, var(--color-border) 55%, transparent) 1px, transparent 1px)",
					backgroundSize: "44px 44px",
					maskImage:
						"radial-gradient(ellipse 40% 65% at 80% 50%, black 15%, transparent 80%)",
				}}
			/>
			<div
				aria-hidden
				className="pointer-events-none absolute top-1/2 left-[78%] size-[520px] -translate-x-1/2 -translate-y-1/2 rounded-full blur-[70px]"
				style={{
					background:
						"radial-gradient(circle, color-mix(in srgb, var(--color-primary) 12%, transparent) 0%, transparent 70%)",
				}}
			/>
		</>
	);
}

function Brand() {
	return (
		<section className="hidden w-full max-w-4xl flex-1 lg:block">
			<h1 className="text-5xl font-bold tracking-tight">Invana Studio</h1>
			<p className="mt-3 text-2xl font-medium text-primary">
				The ontology-governed operating system for humans and AI agents
			</p>

			<ul className="mt-12 grid grid-cols-2 gap-x-10 gap-y-8">
				{FEATURES.map(({ icon: Icon, title, blurb }) => (
					<li key={title}>
						<div className="flex items-center gap-3">
							<Icon
								aria-hidden
								className="size-6 shrink-0 text-primary"
								strokeWidth={1.75}
							/>
							<p className="text-xl font-semibold">{title}</p>
						</div>
						<p className="mt-2 text-lg text-muted-foreground">{blurb}</p>
					</li>
				))}
			</ul>

			<div className="mt-12 border-t border-foreground/10 pt-8">
				<Eyebrow>Connects to</Eyebrow>
				<ul className="mt-4 flex flex-wrap gap-3">
					{CONNECTORS.map(({ name, kind }) => (
						<li key={kind}>
							<img
								src={connectorIcon(kind)}
								alt={name}
								title={name}
								className="size-12 rounded-lg bg-white/90 p-2 object-contain"
							/>
						</li>
					))}
				</ul>
				<p className="mt-4 text-base text-muted-foreground">
					Graph databases, SQL, files, tools and LLMs, read where they live.
					Yours not listed? A connector is a small package.
				</p>
			</div>
		</section>
	);
}

export function SignInPage() {
	const { status, signIn } = useAuth();
	const from = (useLocation().state as { from?: Location } | null)?.from;
	const [error, setError] = useState<string | null>(null);
	const [pending, setPending] = useState(false);
	const [help, setHelp] = useState<HelpTopic | null>(null);
	const form = useForm<FieldValues>({
		defaultValues: { login: { username: "", password: "" } },
	});

	if (status === "signed-in") {
		return <Navigate to={returnTo(from)} replace />;
	}

	const submit = form.handleSubmit(async ({ login }: FieldValues) => {
		setPending(true);
		setError(await signIn(login.username, login.password));
		setPending(false);
	});

	return (
		<div className="relative min-h-screen overflow-hidden bg-background text-foreground">
			<Backdrop />
			<div className="absolute top-6 right-6 z-10">
				<ThemeSelector
					showTheme={false}
					showAccent={false}
					modeIcons={{ light: Sun, dark: Moon, system: Monitor }}
				/>
			</div>

			<div className="relative mx-auto flex min-h-screen max-w-[96rem] items-center gap-16 px-6 py-12 lg:px-14">
				<Brand />

				<main className="w-full max-w-md mx-auto lg:mx-0">
					<div className="rounded-lg border border-foreground/10 bg-card/60 p-8 shadow-2xl backdrop-blur-xl">
						<h2 className="text-2xl font-semibold">Sign in</h2>
						<p className="mt-1 text-muted-foreground">
							Welcome back. Enter your username and password.
						</p>

						<Form {...form}>
							<form className="mt-7" onSubmit={submit}>
								<FieldGroup>
									<FormField.ObjectField
										control={form.control}
										name="login"
										fields={FIELDS}
										labelPosition="top"
										columns={1}
									/>
									{error && (
										<p role="alert" className="text-destructive">
											{error}
										</p>
									)}
									<Button type="submit" className="w-full" disabled={pending}>
										{pending ? "Signing in…" : "Sign in"}
									</Button>
								</FieldGroup>
							</form>
						</Form>

						<div className="mt-6 flex items-center justify-center gap-3 text-muted-foreground">
							<Button
								variant="link"
								size="sm"
								onClick={() => setHelp("account")}
							>
								Create an account
							</Button>
							<span aria-hidden className="opacity-40">
								·
							</span>
							<Button
								variant="link"
								size="sm"
								onClick={() => setHelp("password")}
							>
								Forgot your password?
							</Button>
						</div>
					</div>
				</main>
			</div>

			<SignInHelp topic={help} onClose={() => setHelp(null)} />
		</div>
	);
}
