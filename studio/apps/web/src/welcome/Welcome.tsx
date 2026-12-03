/**
 * Welcome: what a person whose password was set for them meets before the app, five features then the password.
 *
 * | Where | Shows |
 * |---|---|
 * | Header | the wordmark; the six steps (Govern, Connect, Model, Ask, Trace, Password), each a link back once reached; **Skip to password** on steps 1–5 |
 * | Left half | the feature's headline, what it is, three numbered pointers, **Back** and **Next** |
 * | Right half | the example: real kit components over invented data, each part numbered like its pointer |
 * | Step 6 | the change-password form, with no skip, and a preview of Home's Setup card |
 *
 * It reads nothing from the engine: the engine refuses every route but `/api/auth/*` until the password is changed.
 * The step is this page's own state, so a reload starts again at step 1.
 */
import { Badge, Button } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { ArrowRight, Check, ChevronLeft } from "lucide-react";
import { useState } from "react";
import { InvanaMark } from "@/app/InvanaMark";
import { Password } from "@/settings/ProfileSection";
import { FEATURES, STEP_LABELS } from "./steps";

const PASSWORD = FEATURES.length;
const SETUP = [
	"Connect a database",
	"Draft a model",
	"Publish it",
	"Ask a question",
];

function Stepper({
	step,
	reached,
	onGo,
}: {
	step: number;
	reached: number;
	onGo: (to: number) => void;
}) {
	return (
		<nav aria-label="Welcome steps">
			<ol className="flex items-center gap-3">
				{STEP_LABELS.map((label, i) => {
					const done = i < step;
					const on = i === step;
					return (
						<li key={label} className="flex items-center gap-3">
							<button
								type="button"
								aria-current={on ? "step" : undefined}
								disabled={i > reached}
								onClick={() => onGo(i)}
								className={`flex items-center gap-2 font-medium disabled:cursor-default ${on ? "text-foreground" : done ? "text-primary" : "text-muted-foreground"}`}
							>
								<span
									aria-hidden="true"
									className={`flex size-5.5 items-center justify-center rounded-full border-2 font-semibold text-xs ${done ? "border-primary bg-primary text-primary-foreground" : on ? "border-primary" : "border-border"}`}
								>
									{done ? <Check className="size-3" /> : i + 1}
								</span>
								<span className={on ? "font-semibold" : ""}>{label}</span>
							</button>
							{i < STEP_LABELS.length - 1 && (
								<span aria-hidden="true" className="h-px w-7 bg-border" />
							)}
						</li>
					);
				})}
			</ol>
		</nav>
	);
}

function FeatureStep({
	index,
	onBack,
	onNext,
}: {
	index: number;
	onBack: () => void;
	onNext: () => void;
}) {
	const { user } = useAuth();
	const feature = FEATURES[index];
	const { Example } = feature;
	const last = index === FEATURES.length - 1;
	return (
		<>
			<main className="flex flex-col gap-2 px-8 py-12 lg:px-24 [&>:first-child]:mt-auto [&>:last-child]:mb-auto">
				{index === 0 && (
					<div className="mb-8 flex flex-col gap-2">
						<h1 className="font-semibold text-xl">
							Welcome to Invana, {user?.display_name}
						</h1>
						<p className="text-muted-foreground">
							Five things you can do. Each takes a minute to learn. Your
							password comes last.
						</p>
					</div>
				)}
				<span className="font-semibold text-muted-foreground text-xs uppercase tracking-wider">
					Feature {index + 1} of {FEATURES.length} · {feature.where}
				</span>
				<h2 className="font-semibold text-3xl">{feature.title}</h2>
				<p className="mb-4 text-muted-foreground text-base">{feature.what}</p>
				<span className="font-medium text-muted-foreground text-sm">
					How you do it · the numbers match the example
				</span>
				<ol className="m-0 flex list-none flex-col border-border border-t p-0">
					{feature.pointers.map((p, i) => (
						<li
							key={p.name}
							className="flex gap-3.5 border-border border-b py-3.5"
						>
							<span
								aria-hidden="true"
								className="flex size-5.5 shrink-0 items-center justify-center rounded-full bg-primary font-semibold text-primary-foreground text-xs"
							>
								{i + 1}
							</span>
							<span>
								<b className="font-semibold">{p.name}</b>{" "}
								<span className="text-muted-foreground">{p.text}</span>
							</span>
						</li>
					))}
				</ol>
				<p className="mt-2 text-muted-foreground text-sm">
					These become your Get started list once your password is set.
				</p>
				<div className="mt-6 flex items-center justify-between">
					{index > 0 ? (
						<Button variant="ghost" onClick={onBack}>
							<ChevronLeft />
							Back
						</Button>
					) : (
						<span />
					)}
					<Button onClick={onNext}>
						{last ? "Set my password" : "Next"}
						<ArrowRight />
					</Button>
				</div>
			</main>
			<aside className="flex flex-col gap-3.5 [&>:first-child]:mt-auto [&>:last-child]:mb-auto border-border border-t bg-card px-8 py-12 lg:border-t-0 lg:border-l lg:px-18">
				<div className="flex items-center gap-2 text-muted-foreground text-sm">
					<span className="grow font-medium">How it looks in Invana</span>
					<span>{feature.where}</span>
					<Badge variant="outline" size="sm">
						Example
					</Badge>
				</div>
				<Example />
			</aside>
		</>
	);
}

function PasswordStep({ onBack }: { onBack: () => void }) {
	return (
		<>
			<main className="flex flex-col gap-2 px-8 py-12 lg:px-24 [&>:first-child]:mt-auto [&>:last-child]:mb-auto">
				<span className="font-semibold text-muted-foreground text-xs uppercase tracking-wider">
					Last step
				</span>
				<h2 className="font-semibold text-3xl">Choose your own password</h2>
				<p className="mb-4 text-muted-foreground text-base">
					The password you signed in with was set for you, so someone else knows
					it. Choose one only you know. There is no skip here.
				</p>
				<Password columns={1} />
				<div className="mt-6">
					<Button variant="ghost" onClick={onBack}>
						<ChevronLeft />
						Back
					</Button>
				</div>
			</main>
			<aside className="flex flex-col gap-3.5 [&>:first-child]:mt-auto [&>:last-child]:mb-auto border-border border-t bg-card px-8 py-12 lg:border-t-0 lg:border-l lg:px-18">
				<span className="font-medium text-muted-foreground text-sm">
					What happens next
				</span>
				<div className="flex flex-col gap-4 rounded-control border border-border bg-card p-5">
					<div className="flex flex-col gap-2.5 rounded-control border border-border bg-background p-3.5">
						<div className="flex items-center">
							<span className="grow font-semibold">Get started</span>
							<span className="text-muted-foreground text-sm">
								0 of {SETUP.length}
							</span>
						</div>
						<ol className="m-0 flex list-none flex-col gap-2.5 p-0">
							{SETUP.map((s, i) => (
								<li key={s} className="flex items-center gap-2.5">
									<span
										aria-hidden="true"
										className={`flex size-5 items-center justify-center rounded-full border-2 font-semibold text-muted-foreground text-xs ${i === 0 ? "border-primary" : "border-border"}`}
									>
										{i + 1}
									</span>
									{s}
								</li>
							))}
						</ol>
					</div>
					<span className="text-muted-foreground text-sm">
						You land on Home with this list, read from what the engine holds.
					</span>
				</div>
			</aside>
		</>
	);
}

export function Welcome() {
	const [step, setStep] = useState(0);
	const [reached, setReached] = useState(0);
	const go = (to: number) => {
		setStep(to);
		setReached((r) => Math.max(r, to));
	};
	return (
		<div className="flex h-screen flex-col bg-background text-foreground">
			<header className="grid h-14 shrink-0 grid-cols-[1fr_auto_1fr] items-center border-border border-b bg-card px-8">
				<span className="flex items-center gap-2 font-semibold">
					<InvanaMark className="size-5" />
					Invana
				</span>
				<Stepper step={step} reached={reached} onGo={go} />
				<span className="flex justify-end">
					{step < PASSWORD ? (
						<Button variant="outline" size="sm" onClick={() => go(PASSWORD)}>
							Skip to password
						</Button>
					) : (
						<span className="text-muted-foreground text-sm">Last step</span>
					)}
				</span>
			</header>
			<div className="grid min-h-0 flex-1 overflow-y-auto lg:grid-cols-2">
				{step < PASSWORD ? (
					<FeatureStep
						index={step}
						onBack={() => go(step - 1)}
						onNext={() => go(step + 1)}
					/>
				) : (
					<PasswordStep onBack={() => go(PASSWORD - 1)} />
				)}
			</div>
		</div>
	);
}
