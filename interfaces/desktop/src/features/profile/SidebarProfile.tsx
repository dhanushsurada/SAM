import { FiLogIn, FiChevronRight } from "react-icons/fi";
import { useProfile } from "./ProfileContext";

export function SidebarProfile() {
  const { profile, isSignedIn, openProfileModal, openSignInModal } = useProfile();

  if (!isSignedIn) {
    return (
      <div className="rounded-xl border border-line/60 bg-surface/50 p-2 backdrop-blur-md">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <div className="relative flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-void border border-line text-[11px] font-bold text-mute">
              GO
            </div>
            <div className="min-w-0">
              <p className="truncate text-xs font-medium text-ink">Guest</p>
              <p className="text-[10px] text-mute">Local session</p>
            </div>
          </div>
          <button
            type="button"
            onClick={openSignInModal}
            className="flex shrink-0 items-center gap-1 rounded-lg border border-line bg-void px-2 py-1 text-[11px] font-medium text-ink hover:border-ember/40 hover:bg-surface transition-all"
            title="Sign in"
          >
            <FiLogIn size={11} className="text-ember" />
            <span>Sign In</span>
          </button>
        </div>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => openProfileModal("overview")}
      className="group flex w-full items-center justify-between gap-2 rounded-xl border border-line/50 bg-surface/40 p-2 text-left backdrop-blur-md hover:border-line hover:bg-surface/70 transition-all cursor-pointer"
      title="Open Profile, Appearance & Account"
    >
      <div className="flex min-w-0 flex-1 items-center gap-2.5">
        <div className="relative flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-void border border-ember/30 text-ink text-xs font-semibold shadow-sm">
          <span>{profile.avatar}</span>
          <span
            className={`absolute -bottom-0.5 -right-0.5 h-2 w-2 rounded-full border border-surface ${
              profile.incognitoMode ? "bg-warn" : "bg-success"
            }`}
          />
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-medium text-ink group-hover:text-ember-text transition-colors">
            {profile.name}
          </p>
          <p className="truncate text-[10px] text-mute">
            {profile.incognitoMode ? "Incognito active" : "Account & theme"}
          </p>
        </div>
      </div>
      <FiChevronRight size={13} className="text-mute group-hover:text-ink shrink-0 transition-colors" />
    </button>
  );
}
