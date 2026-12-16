// Local links: build Studio against sibling design-kit and canvas checkouts instead of the published packages.
//
//   pnpm link:local       every @invana/* package found in a sibling checkout is linked; the lockfile is not written
//   pnpm link:published   back to the committed lockfile
//
// Off unless STUDIO_LOCAL_LINKS=1, so CI, Docker and a plain `pnpm install` never see it. The checkouts default to
// ../../design-kit and ../../canvas (beside this repo); STUDIO_DESIGN_KIT_DIR and STUDIO_CANVAS_DIR point elsewhere,
// and an empty value leaves that kit published.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

/** Maps each package name in `<checkout>/packages/*` to its absolute folder. */
function packagesIn(checkout) {
	const found = new Map();
	if (!checkout) return found;
	const root = resolve(here, checkout, "packages");
	if (!existsSync(root))
		throw new Error(`STUDIO_LOCAL_LINKS: no packages folder at ${root}`);
	for (const dir of readdirSync(root)) {
		const manifest = join(root, dir, "package.json");
		if (!existsSync(manifest)) continue;
		const { name } = JSON.parse(readFileSync(manifest, "utf8"));
		if (name?.startsWith("@invana/")) found.set(name, join(root, dir));
	}
	return found;
}

// Read by pnpm at install time, never by a turbo task, so turbo.json does not list them.
const { STUDIO_LOCAL_LINKS, STUDIO_DESIGN_KIT_DIR, STUDIO_CANVAS_DIR } =
	process.env;

const links =
	STUDIO_LOCAL_LINKS === "1"
		? new Map([
				...packagesIn(STUDIO_DESIGN_KIT_DIR ?? "../../design-kit"),
				...packagesIn(STUDIO_CANVAS_DIR ?? "../../canvas"),
			])
		: new Map();

const FIELDS = ["dependencies", "devDependencies", "optionalDependencies"];

export const hooks = {
	/** Rewrites every linked @invana/* dependency to `link:<absolute path>`; leaves everything else as published. */
	readPackage(pkg) {
		if (links.size === 0) return pkg;
		for (const field of FIELDS) {
			const deps = pkg[field];
			if (!deps) continue;
			for (const name of Object.keys(deps)) {
				const path = links.get(name);
				if (path) deps[name] = `link:${path}`;
			}
		}
		return pkg;
	},
};
