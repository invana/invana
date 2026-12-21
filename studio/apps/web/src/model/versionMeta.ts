import type { ModelInfo } from "./queries";

/** A model row's meta: its active version, then `v2 draft` in amber while a draft is open; "not published" with neither. */
export function versionMeta(m: Pick<ModelInfo, "active" | "draft">) {
	const active = m.active ? `v${m.active}` : null;
	if (m.draft === null || m.draft === undefined)
		return { meta: active ?? "not published" };
	return {
		meta: [active, `v${m.draft} draft`].filter(Boolean).join(" · "),
		metaTone: "warning" as const,
	};
}
