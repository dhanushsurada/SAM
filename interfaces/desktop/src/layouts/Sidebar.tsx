import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { FiChevronDown, FiChevronRight } from "react-icons/fi";
import { GROUP_LABELS, ROUTES, type NavGroup } from "@/app/routes";
import { NavItem } from "@/components/NavItem";
import { useTaskSession } from "@/stores/taskSession";
import { SidebarProfile } from "@/features/profile/SidebarProfile";
import { useTheme } from "@/app/theme";
import type { HealthStatus } from "@/api/types";

type PulseVisual = { dotClass: string; textClass: string; label: string };

function gatewayPulse(health: HealthStatus | null, loading: boolean, error: string | null): PulseVisual {
  if (error) return { dotClass: "bg-danger", textClass: "text-danger", label: "Offline" };
  if (!health) {
    return { dotClass: "bg-unverified", textClass: "text-mute", label: loading ? "Starting…" : "Checking" };
  }
  if (health.worker_alive && health.brain_reachable) {
    return { dotClass: "bg-success", textClass: "text-mute", label: "Online" };
  }
  return { dotClass: "bg-warn", textClass: "text-warn", label: "Degraded" };
}

const PRIMARY_GROUPS: Exclude<NavGroup, "settings">[] = ["assistant", "core", "workspaces"];

export interface SidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function Sidebar({ mobileOpen, onCloseMobile }: SidebarProps) {
  const { theme } = useTheme();
  const location = useLocation();
  const settingsRoute = ROUTES.find((r) => r.group === "settings")!;
  const advancedRoutes = ROUTES.filter((r) => r.advanced);
  const isAdvancedActive = advancedRoutes.some((r) => r.path === location.pathname);
  const [moreOpen, setMoreOpen] = useState(isAdvancedActive);

  const { health, healthLoading, healthError } = useTaskSession();
  const pulse = gatewayPulse(health, healthLoading, healthError);

  const content = (
    <div className="flex h-full flex-col bg-void/60 backdrop-blur-xl">
      {/* Compact Brand Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-line/40">
        <Link to="/" onClick={onCloseMobile} className="flex items-center gap-2.5 group">
          <div className="relative flex h-7 w-7 items-center justify-center rounded-lg overflow-hidden border border-line/60 bg-surface shadow-sm">
            <img
              src={theme === "light" ? "/logo-light.png" : "/logo-dark.png"}
              alt="SAM"
              className="h-full w-full object-cover transition-opacity duration-300"
              onError={(e) => {
                (e.currentTarget as HTMLElement).style.display = "none";
                if (e.currentTarget.parentElement) {
                  e.currentTarget.parentElement.innerHTML = '<span class="font-bold text-xs text-ember">S</span>';
                }
              }}
            />
          </div>
          <span className="text-sm font-semibold tracking-tight text-ink group-hover:text-ember-text transition-colors">
            SAM
          </span>
        </Link>

        <Link
          to="/diagnostics"
          onClick={onCloseMobile}
          className="flex items-center gap-1.5 rounded-full border border-line/50 bg-surface/60 px-2 py-0.5 text-[10px] font-medium hover:border-line transition-colors"
          title={`System status: ${pulse.label}`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${pulse.dotClass}`} />
          <span className={pulse.textClass}>{pulse.label}</span>
        </Link>
      </div>

      {/* Primary Ordered Navigation */}
      <nav className="flex-1 space-y-4 overflow-y-auto px-3 py-3">
        {PRIMARY_GROUPS.map((group) => {
          const items = ROUTES.filter((r) => r.group === group && !r.advanced);
          if (items.length === 0) return null;
          return (
            <div key={group} className="space-y-1">
              <p className="px-2.5 pb-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-mute/60">
                {GROUP_LABELS[group]}
              </p>
              <div className="space-y-0.5">
                {items.map((r) => (
                  <NavItem key={r.path} to={r.path} end={r.path === "/"} label={r.label} icon={r.icon} onNavigate={onCloseMobile} />
                ))}
              </div>
            </div>
          );
        })}

        {/* Collapsible Advanced / System Section */}
        {advancedRoutes.length > 0 && (
          <div className="pt-1 border-t border-line/30">
            <button
              type="button"
              onClick={() => setMoreOpen((v) => !v)}
              className="flex w-full items-center justify-between px-2.5 py-1.5 text-[11px] font-medium text-mute hover:text-ink transition-colors rounded-md"
              aria-expanded={moreOpen}
            >
              <span>More tools</span>
              {moreOpen ? <FiChevronDown size={13} /> : <FiChevronRight size={13} />}
            </button>
            {moreOpen && (
              <div className="mt-1 space-y-0.5 animate-sam-fade-in">
                {advancedRoutes.map((r) => (
                  <NavItem key={r.path} to={r.path} label={r.label} icon={r.icon} onNavigate={onCloseMobile} />
                ))}
              </div>
            )}
          </div>
        )}
      </nav>

      {/* Clean Footer */}
      <div className="border-t border-line/50 p-3 space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex-1 min-w-0">
            <NavItem to={settingsRoute.path} label={settingsRoute.label} icon={settingsRoute.icon} onNavigate={onCloseMobile} />
          </div>
          <Link
            to="/onboarding"
            onClick={onCloseMobile}
            className="shrink-0 rounded-md px-2 py-1 text-[11px] text-mute hover:bg-surface hover:text-ink transition-colors"
            title="Open setup guide"
          >
            Setup
          </Link>
        </div>
        <SidebarProfile />
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden md:flex md:w-56 md:shrink-0 md:flex-col md:border-r md:border-line md:bg-void transition-all duration-300 ease-[cubic-bezier(0.16,1,0.3,1)]">
        {content}
      </aside>

      <div className="md:hidden">
        <div
          onClick={onCloseMobile}
          aria-hidden="true"
          className={`fixed inset-0 z-40 bg-black/60 backdrop-blur-sm transition-opacity duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${
            mobileOpen ? "opacity-100" : "pointer-events-none opacity-0"
          }`}
        />
        <aside
          className={`fixed inset-y-0 left-0 z-50 w-64 border-r border-line bg-void transition-transform duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] shadow-2xl ${
            mobileOpen ? "translate-x-0" : "-translate-x-full"
          }`}
          aria-hidden={!mobileOpen}
        >
          {content}
        </aside>
      </div>
    </>
  );
}
