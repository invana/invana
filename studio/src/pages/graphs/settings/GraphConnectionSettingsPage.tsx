import { ArrowLeft } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";
import { ConnectionSection } from "../../../components/settings/sections/ConnectionSection";

// Full-page route reachable as the "maximize" target from the docked Settings
// panel and via direct URL. Renders the same ConnectionSection used inside the
// panel, just inside page chrome with a Back-to-overview link.

export function GraphConnectionSettingsPage() {
	const { username, graphSlug } = useParams<{
		username: string;
		graphSlug: string;
	}>();
	const navigate = useNavigate();
	const backToOverview = () => navigate(`/u/${username}/${graphSlug}`);

	if (!username || !graphSlug) return null;

	return (
		<div className="h-full overflow-auto">
			<div className="max-w-2xl mx-auto px-10 py-12">
				<button
					type="button"
					onClick={backToOverview}
					className="flex items-center gap-1.5 text-muted-foreground hover:text-foreground transition-colors mb-8"
				>
					<ArrowLeft className="w-4 h-4" />
					<span>Back to overview</span>
				</button>

				<div className="mb-8">
					<p className="text-muted-foreground font-mono">
						/u/{username}/{graphSlug} · settings
					</p>
					<h1 className="text-2xl font-bold mt-1">Connection</h1>
				</div>

				<ConnectionSection
					username={username}
					graphSlug={graphSlug}
					onSaved={backToOverview}
				/>
			</div>
		</div>
	);
}
