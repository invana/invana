/**
 * The header's last control: puts the whole page in full screen and back. The
 * person's account is in the views column's foot, so the header does not repeat it.
 */

import { Button } from "@invana/ui";
import { Maximize2, Minimize2 } from "lucide-react";
import { useEffect, useState } from "react";

export function FullscreenToggle() {
	const [full, setFull] = useState(() => document.fullscreenElement !== null);
	useEffect(() => {
		const sync = () => setFull(document.fullscreenElement !== null);
		document.addEventListener("fullscreenchange", sync);
		return () => document.removeEventListener("fullscreenchange", sync);
	}, []);
	if (!document.fullscreenEnabled) return null;

	const label = full ? "Exit full screen" : "Full screen";
	const Icon = full ? Minimize2 : Maximize2;
	return (
		<Button
			variant="ghost"
			size="icon-sm"
			aria-label={label}
			title={label}
			aria-pressed={full}
			onClick={() =>
				void (full
					? document.exitFullscreen()
					: document.documentElement.requestFullscreen())
			}
		>
			<Icon />
		</Button>
	);
}
