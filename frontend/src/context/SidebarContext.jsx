import { SidebarContext } from "./sidebarControls";

export function SidebarProvider({ children, value }) {
  return <SidebarContext.Provider value={value}>{children}</SidebarContext.Provider>;
}
