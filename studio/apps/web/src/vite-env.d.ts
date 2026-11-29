/// <reference types="vite/client" />

interface ImportMetaEnv {
	/** The engine's origin; default `http://localhost:8200`. */
	readonly VITE_API_BASE_URL?: string;
}

/** Studio's own version, from `apps/web/package.json` at build time. */
declare const __STUDIO_VERSION__: string;
