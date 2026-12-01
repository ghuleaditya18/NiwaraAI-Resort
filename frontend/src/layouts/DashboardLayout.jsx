import { useRef, useState } from "react";
import { Outlet } from "react-router-dom";
import Sidebar from "../components/Sidebar";
import Header from "../components/Header";
import { SidebarProvider } from "../context/SidebarContext";

function DashboardLayout() {
  const MIN_SIDEBAR_WIDTH = 180;
  const MAX_SIDEBAR_WIDTH = 360;
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem("dineflow_sidebar_width"));
      return Number.isFinite(saved) && saved > 0
        ? Math.min(MAX_SIDEBAR_WIDTH, Math.max(MIN_SIDEBAR_WIDTH, saved))
        : 240;
    } catch {
      return 240;
    }
  });
  const [isResizingSidebar, setIsResizingSidebar] = useState(false);
  const sidebarResizeRef = useRef({ startX: 0, startWidth: 240, pointerId: null });
  const [collapsed, setCollapsed] = useState(() => {
    try {
      const saved = localStorage.getItem("dineflow_sidebar_collapsed");
      return saved === "true";
    } catch {
      return false;
    }
  });

  const handleToggleCollapse = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("dineflow_sidebar_collapsed", String(next));
      } catch {
        // Ignore localStorage errors
      }
      return next;
    });
  };

  const saveSidebarWidth = (width) => {
    const nextWidth = Math.min(MAX_SIDEBAR_WIDTH, Math.max(MIN_SIDEBAR_WIDTH, width));
    setSidebarWidth(nextWidth);
    try {
      localStorage.setItem("dineflow_sidebar_width", String(nextWidth));
    } catch {
      // Ignore localStorage errors
    }
  };

  const handleSidebarResizeStart = (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    sidebarResizeRef.current = {
      startX: event.clientX,
      startWidth: sidebarWidth,
      pointerId: event.pointerId,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setIsResizingSidebar(true);
  };

  const handleSidebarResizeMove = (event) => {
    if (sidebarResizeRef.current.pointerId !== event.pointerId) return;
    saveSidebarWidth(sidebarResizeRef.current.startWidth + event.clientX - sidebarResizeRef.current.startX);
  };

  const handleSidebarResizeEnd = (event) => {
    if (sidebarResizeRef.current.pointerId !== event.pointerId) return;
    sidebarResizeRef.current.pointerId = null;
    setIsResizingSidebar(false);
  };

  const handleSidebarResizeKeyDown = (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    saveSidebarWidth(sidebarWidth + (event.key === "ArrowRight" ? 10 : -10));
  };

  return (
    <SidebarProvider value={{ collapsed, toggleSidebar: handleToggleCollapse }}>
      <div className="flex min-h-screen bg-[var(--bg-page)] text-[var(--text-main)] transition-colors duration-200">
        <Sidebar
          mobileOpen={mobileMenuOpen}
          onClose={() => setMobileMenuOpen(false)}
          collapsed={collapsed}
          onToggleCollapse={handleToggleCollapse}
          sidebarWidth={sidebarWidth}
          isResizing={isResizingSidebar}
          onResizeStart={handleSidebarResizeStart}
          onResizeMove={handleSidebarResizeMove}
          onResizeEnd={handleSidebarResizeEnd}
          onResizeKeyDown={handleSidebarResizeKeyDown}
        />

        <div className="min-w-0 flex-1 flex flex-col transition-all duration-300 ease-in-out">
          <Header onOpenMobileMenu={() => setMobileMenuOpen(true)} />

          <main className="mx-auto w-full max-w-[1700px] px-4 py-4 sm:px-5 sm:py-4 lg:px-6 flex-1">
            <Outlet />
          </main>
        </div>
      </div>
    </SidebarProvider>
  );
}

export default DashboardLayout;
