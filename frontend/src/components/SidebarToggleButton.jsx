import { PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useSidebarControls } from "../context/sidebarControls";

export default function SidebarToggleButton() {
  const sidebar = useSidebarControls();
  if (!sidebar) return null;

  const { collapsed, toggleSidebar } = sidebar;
  const label = collapsed ? "Expand Sidebar" : "Collapse Sidebar";
  const Icon = collapsed ? PanelLeftOpen : PanelLeftClose;

  return (
    <button
      type="button"
      onClick={toggleSidebar}
      aria-label={label}
      aria-expanded={!collapsed}
      aria-controls="main-navigation-sidebar"
      title={label}
      className="hidden h-10 items-center justify-center gap-2 rounded-lg border border-[#E5E9F0] bg-white px-3 text-xs font-semibold text-stone-700 shadow-xs transition hover:bg-stone-50 dark:border-[#1E293B] dark:bg-[#101722] dark:text-[#CBD5E1] dark:hover:bg-[#151D29] cursor-pointer lg:inline-flex"
    >
      <Icon size={15} />
      <span>{label}</span>
    </button>
  );
}
