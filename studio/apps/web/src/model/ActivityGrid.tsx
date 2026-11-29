/**
 * A year of a Graph's days as the kit's `ActivityCalendar`, under a title and
 * the engine's summary line: Health › Overview draws queries per day, Loads
 * draws records written per day. Each cell's number and mark is the engine's;
 * Studio picks which column a cell shows and words it, nothing more.
 *
 * | Prop | Is |
 * |---|---|
 * | `title` · `summary` | the section's name and its one line of totals, already worded |
 * | `days` | the engine's days, oldest first |
 * | `value` · `marked` | which number a cell shows, and when it is marked refused |
 * | `label` | a cell's title |
 */
import { ActivityCalendar, type ActivityDay } from "@invana/charts";
import type { Activity } from "./queries";

type Day = Activity["days"][number];

const MONTHS = [
	"Jan",
	"Feb",
	"Mar",
	"Apr",
	"May",
	"Jun",
	"Jul",
	"Aug",
	"Sep",
	"Oct",
	"Nov",
	"Dec",
];

/** `12 Nov`, read as UTC like the engine's day. */
export function dayName(iso: string): string {
	const d = new Date(`${iso}T00:00:00Z`);
	return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

export function ActivityGrid({
	title,
	summary,
	days,
	value,
	marked,
	label,
}: {
	title: string;
	summary: string;
	days: Day[];
	value: (day: Day) => number;
	marked: (day: Day) => boolean;
	label: (day: Day) => string;
}) {
	const byDate = new Map(days.map((d) => [d.day, d]));
	const cells: ActivityDay[] = days.map((d) => ({
		date: d.day,
		value: value(d),
		mark: marked(d) ? "refused" : undefined,
	}));
	return (
		<section
			aria-label={title}
			className="flex flex-col gap-2 border bg-card px-4 py-3"
		>
			<div className="flex items-baseline gap-2">
				<h2 className="font-semibold">{title}</h2>
				<span className="text-muted-foreground text-sm">{summary}</span>
			</div>
			<ActivityCalendar
				aria-label={title}
				className="self-start"
				days={cells}
				dayLabel={(cell) => {
					const day = byDate.get(cell.date);
					return day ? label(day) : dayName(cell.date);
				}}
			/>
		</section>
	);
}
